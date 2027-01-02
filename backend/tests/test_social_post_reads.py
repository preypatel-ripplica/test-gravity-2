"""Static generate must not download stored OpenAI image payloads."""


class FakePosts:
    def __init__(self, docs):
        self.docs = [dict(doc) for doc in docs]
        self.find_calls = []
        self.updates = []

    def find(self, query, projection=None):
        self.find_calls.append({"query": query, "projection": projection})
        return [dict(doc) for doc in self.docs if _matches(doc, query)]

    def find_one(self, query, projection=None):
        for doc in self.docs:
            if _matches(doc, query):
                return dict(doc)
        return None

    def update_one(self, filt, update, upsert=False):
        self.updates.append({"filter": filt, "update": update, "upsert": upsert})
        for doc in self.docs:
            if _matches(doc, filt):
                doc.update(update.get("$set") or {})
                for key in update.get("$unset") or {}:
                    doc.pop(key, None)
                return
        if upsert:
            row = dict(filt)
            row.update(update.get("$set") or {})
            row.update((update.get("$setOnInsert") or {}))
            self.docs.append(row)


def _matches(doc, query):
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(doc, clause) for clause in expected):
                return False
            continue
        if doc.get(key) != expected:
            return False
    return True


def test_fetch_posts_for_source_queries_one_topic_and_skips_image_payload(monkeypatch):
    store = FakePosts(
        [
            {
                "id": "keep",
                "project_id": "c1",
                "platform": "instagram",
                "topic_id": "topic-a",
                "created_at": "2026-12-02",
                "image_generation_payload": {"data": [{"b64_json": "huge"}]},
            },
            {
                "id": "other-topic",
                "project_id": "c1",
                "platform": "instagram",
                "topic_id": "topic-b",
                "created_at": "2026-12-03",
            },
        ]
    )
    monkeypatch.setattr("backend.tg.database.social_posts_col", lambda: store)
    from backend.tg.database import fetch_social_posts_for_source

    rows = fetch_social_posts_for_source("c1", topic_id="topic-a")
    assert [row["id"] for row in rows] == ["keep"]
    assert store.find_calls[0]["query"] == {"project_id": "c1", "topic_id": "topic-a"}
    assert store.find_calls[0]["projection"] == {"_id": 0, "image_generation_payload": 0}


def test_save_social_post_drops_image_generation_payload(monkeypatch):
    store = FakePosts(
        [
            {
                "id": "p1",
                "project_id": "c1",
                "image_generation_payload": {"data": [{"b64_json": "huge"}]},
            }
        ]
    )
    monkeypatch.setattr("backend.tg.database.social_posts_col", lambda: store)
    from backend.tg.database import save_social_post

    save_social_post(
        "p1",
        {
            "client_id": "c1",
            "topic_text": "Diabetes",
            "image_generation_payload": {"data": [{"b64_json": "huge"}]},
        },
    )
    update = store.updates[0]["update"]
    assert "image_generation_payload" not in update["$set"]
    assert update["$unset"] == {"image_generation_payload": ""}
    assert "image_generation_payload" not in store.docs[0]


def test_mark_selected_only_reads_posts_for_the_same_source(monkeypatch):
    store = FakePosts(
        [
            {
                "id": "p1",
                "project_id": "c1",
                "platform": "instagram",
                "source_type": "manual_pick",
                "topic_id": "topic-a",
            },
            {
                "id": "p2",
                "project_id": "c1",
                "platform": "instagram",
                "source_type": "manual_pick",
                "topic_id": "topic-b",
            },
        ]
    )
    monkeypatch.setattr("backend.tg.database.social_posts_col", lambda: store)
    from backend.tg.database import mark_social_post_selected

    mark_social_post_selected("p1")
    source_reads = [
        call for call in store.find_calls if call["query"].get("topic_id") == "topic-a"
    ]
    assert source_reads
    assert all(call["query"] != {"project_id": "c1"} for call in store.find_calls)
