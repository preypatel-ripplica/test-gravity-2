"""Hot reads must skip unused heavy fields and keep the same returned data."""

import asyncio


class FakeCursor(list):
    def sort(self, *_args, **_kwargs):
        return self


class FakeProjects:
    def __init__(self, docs):
        self.docs = [dict(doc) for doc in docs]
        self.find_calls = []

    def find(self, query, projection=None):
        self.find_calls.append({"query": query, "projection": projection})
        rows = []
        for doc in self.docs:
            if query.get("id", {}).get("$in") and doc.get("id") not in query["id"]["$in"]:
                continue
            if query.get("status") and doc.get("status") == "archived":
                continue
            row = dict(doc)
            if projection and projection.get("content_plan") == 0:
                row.pop("content_plan", None)
            if projection and projection.get("topics") == 0:
                row.pop("topics", None)
            rows.append(row)
        return rows


class FakeAccess:
    def find(self, query, projection=None):
        return [{"project_id": "c1", "user_id": query.get("user_id")}]


class FakeChannels:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, projection=None):
        ids = set((query.get("project_id") or {}).get("$in") or [])
        return [dict(row) for row in self.rows if row.get("project_id") in ids]

    def aggregate(self, pipeline):
        ids = set(pipeline[0]["$match"]["project_id"]["$in"])
        counts = {}
        for row in self.rows:
            if row.get("project_id") in ids:
                counts[row["project_id"]] = counts.get(row["project_id"], 0) + 1
        return [{"_id": project_id, "n": n} for project_id, n in counts.items()]

    def count_documents(self, query):
        return sum(1 for row in self.rows if row.get("project_id") == query.get("project_id"))


def test_list_clients_skips_content_plan_and_keeps_topics(monkeypatch):
    projects = FakeProjects(
        [
            {
                "id": "c1",
                "name": "Clinic",
                "topics": [{"id": "t1", "text": "Diabetes"}],
                "content_plan": {"items": [{"id": "huge"}]},
                "plan": "doctor_organic",
                "status": "active",
            }
        ]
    )
    monkeypatch.setattr("backend.tg.database._user_id_for", lambda _username: "u1")
    monkeypatch.setattr("backend.tg.database.access_col", lambda: FakeAccess())
    monkeypatch.setattr("backend.tg.database.projects_col", lambda: projects)
    monkeypatch.setattr(
        "backend.tg.database.channels_col",
        lambda: FakeChannels([{"id": "ch1", "project_id": "c1"}]),
    )
    from backend.tg.database import list_clients_for_user

    rows = list_clients_for_user("admin@plugai.com")
    assert projects.find_calls[0]["projection"] == {"_id": 0, "content_plan": 0}
    assert rows[0]["id"] == "c1"
    assert rows[0]["name"] == "Clinic"
    assert rows[0]["topics"] == [{"id": "t1", "text": "Diabetes"}]
    assert rows[0]["channel_count"] == 1
    assert "content_plan" not in rows[0]


def test_fetch_all_clients_skips_unused_plan_blobs(monkeypatch):
    projects = FakeProjects(
        [
            {
                "id": "c1",
                "name": "Clinic",
                "status": "active",
                "content_plan": {"items": []},
                "topics": [{"id": "t1"}],
                "plan": "doctor_organic",
            }
        ]
    )
    monkeypatch.setattr("backend.tg.database.projects_col", lambda: projects)
    from backend.tg.database import fetch_all_clients

    rows = fetch_all_clients()
    assert projects.find_calls[0]["projection"] == {"_id": 0, "content_plan": 0, "topics": 0}
    assert rows[0]["id"] == "c1"
    assert rows[0]["name"] == "Clinic"
    assert rows[0]["plan"] == "doctor_organic"
    assert "content_plan" not in rows[0]
    assert "topics" not in rows[0]


def test_channel_counts_match_one_query_per_project(monkeypatch):
    channels = FakeChannels(
        [
            {"id": "ch1", "project_id": "c1"},
            {"id": "ch2", "project_id": "c1"},
            {"id": "ch3", "project_id": "c2"},
        ]
    )
    monkeypatch.setattr("backend.main.db.channels_col", lambda: channels)
    from backend.main.db import channel_counts_by_project

    assert channel_counts_by_project(["c1", "c2", "c3"]) == {"c1": 2, "c2": 1, "c3": 0}
    assert channel_counts_by_project([]) == {}


def test_festivals_get_skips_image_payload(monkeypatch):
    captured = {}

    class Posts:
        def find(self, query, projection=None):
            captured["query"] = query
            captured["projection"] = projection
            return FakeCursor(
                [
                    {
                        "_id": "mongo-1",
                        "id": "social:1",
                        "client_id": "c1",
                        "platform": "instagram",
                        "source_type": "festival",
                        "topic_text": "Diwali",
                        "brief": {
                            "headline": "Diwali",
                            "subheadline": "",
                            "supporting_text": "",
                            "caption": "Happy Diwali",
                            "cta": "",
                        },
                        "image_status": "ready",
                        "image_url": "/social_assets/1.png",
                        "status": "draft",
                        "created_at": "2026-12-23T19:30:45+00:00",
                    }
                ]
            )

    class DB:
        def __getitem__(self, _name):
            return Posts()

    monkeypatch.setattr("backend.tg.database._use_mongo", lambda: True)
    monkeypatch.setattr("backend.tg.database._mdb", lambda: DB())
    monkeypatch.setattr("backend.tg.routes.social._require_client", lambda *_args, **_kwargs: None)

    from backend.tg.routes.social import social_festivals_get
    from backend.tg.schemas import SocialInstagramMediaRequest

    result = asyncio.run(
        social_festivals_get(
            SocialInstagramMediaRequest(client_id="c1"),
            {"username": "admin@plugai.com"},
        )
    )
    assert captured["query"] == {"client_id": "c1", "source_type": "festival"}
    assert captured["projection"] == {"image_generation_payload": 0}
    assert len(result.posts) == 1
    assert result.posts[0].id == "social:1"
    assert result.posts[0].topic_text == "Diwali"
    assert result.posts[0].brief.caption == "Happy Diwali"
    assert result.posts[0].image_url == "/social_assets/1.png"
