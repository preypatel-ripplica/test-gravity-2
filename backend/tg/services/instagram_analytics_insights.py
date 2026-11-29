"""Generate range-aware AI insights from Instagram analytics payloads."""

from __future__ import annotations

from typing import Any


INSIGHTS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "whats_working": {"type": "array", "items": {"type": "string"}},
        "whats_leaking": {"type": "array", "items": {"type": "string"}},
        "reel_callouts": {"type": "array", "items": {"type": "string"}},
        "next_steps": {"type": "array", "items": {"type": "string"}},
        "opportunities": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "summary",
        "whats_working",
        "whats_leaking",
        "reel_callouts",
        "next_steps",
        "opportunities",
    ],
}


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _compact_payload(
    *,
    since: str,
    until: str,
    metrics: dict[str, Any] | None,
    views_by_follow_type: dict[str, Any] | None,
    views_by_content_type: dict[str, Any] | None,
    interactions_by_content_type: dict[str, Any] | None,
    reel_summary: dict[str, Any] | None,
    reels: list[dict[str, Any]] | None,
    net_follows: int,
) -> dict[str, Any]:
    m = metrics or {}
    reach = _int(m.get("reach"))
    engaged = _int(m.get("accounts_engaged"))
    profile = _int(m.get("profile_views"))
    follow = max(0, _int(net_follows))
    funnel = {
        "reach": reach,
        "engaged": engaged,
        "engaged_pct_of_reach": round((engaged / reach) * 100, 2) if reach else 0,
        "profile": profile,
        "profile_pct_of_reach": round((profile / reach) * 100, 2) if reach else 0,
        "follow": follow,
        "follow_pct_of_reach": round((follow / reach) * 100, 2) if reach else 0,
    }
    top_reels = []
    for reel in (reels or [])[:8]:
        caption = (reel.get("caption") or "").replace("\n", " ").strip()
        if len(caption) > 80:
            caption = caption[:80] + "…"
        top_reels.append(
            {
                "caption": caption or "Untitled reel",
                "views": _int(reel.get("views")),
                "reach": _int(reel.get("reach")),
                "avg_watch_seconds": reel.get("avg_watch_seconds"),
                "skip_rate": reel.get("skip_rate"),
                "likes": _int(reel.get("likes")),
                "comments": _int(reel.get("comments")),
                "shares": _int(reel.get("shares")),
                "saves": _int(reel.get("saved")),
                "engagement_rate": reel.get("engagement_rate"),
            }
        )
    return {
        "since": since,
        "until": until,
        "metrics": {
            "reach": reach,
            "accounts_engaged": engaged,
            "total_interactions": _int(m.get("total_interactions")),
            "views": _int(m.get("views")),
            "likes": _int(m.get("likes")),
            "comments": _int(m.get("comments")),
            "shares": _int(m.get("shares")),
            "saves": _int(m.get("saves")),
            "profile_views": profile,
            "net_follows": follow,
        },
        "funnel": funnel,
        "views_by_follow_type": views_by_follow_type or {},
        "views_by_content_type": views_by_content_type or {},
        "interactions_by_content_type": interactions_by_content_type or {},
        "reel_summary": reel_summary or {},
        "top_reels": top_reels,
    }


def _fallback_insights(payload: dict[str, Any]) -> dict[str, Any]:
    m = payload.get("metrics") or {}
    funnel = payload.get("funnel") or {}
    reel_count = _int((payload.get("reel_summary") or {}).get("count"))
    return {
        "summary": (
            f"From {payload.get('since')} to {payload.get('until')}: "
            f"{m.get('views', 0)} views, reach {m.get('reach', 0)}, "
            f"{m.get('total_interactions', 0)} interactions, {reel_count} reels."
        ),
        "whats_working": [
            f"Reach {m.get('reach', 0)} with {m.get('accounts_engaged', 0)} engaged accounts.",
            f"{m.get('saves', 0)} saves and {m.get('shares', 0)} shares in range.",
        ],
        "whats_leaking": [
            (
                f"Engaged is {funnel.get('engaged_pct_of_reach', 0)}% of reach "
                f"(healthy benchmark ~5%)."
            ),
            (
                f"Follow conversion is {funnel.get('follow_pct_of_reach', 0)}% of reach "
                f"(healthy benchmark ~0.23%)."
            ),
        ],
        "reel_callouts": [
            f"{r.get('caption')}: {r.get('views', 0)} views, skip {r.get('skip_rate')}%"
            for r in (payload.get("top_reels") or [])[:2]
        ],
        "next_steps": [
            "Double down on the reel format with the best watch time and saves.",
            "Tighten the first 3 seconds on reels with the highest skip rate.",
            "Add a clear profile CTA on posts that already drive engagement.",
        ],
        "opportunities": [
            "Turn your top-performing reel hook into a 3-part series this week.",
            "Add one direct follow CTA in every high-retention reel.",
            "Repurpose the best reel into a short YouTube and compare saves vs shares.",
        ],
    }


def generate_instagram_analytics_insights(
    *,
    client: dict | None,
    account_name: str,
    since: str,
    until: str,
    metrics: dict[str, Any] | None,
    views_by_follow_type: dict[str, Any] | None = None,
    views_by_content_type: dict[str, Any] | None = None,
    interactions_by_content_type: dict[str, Any] | None = None,
    reel_summary: dict[str, Any] | None = None,
    reels: list[dict[str, Any]] | None = None,
    net_follows: int = 0,
) -> dict[str, Any]:
    from backend.tg.professions import get_profession
    from backend.tg.services.openai_content_plan import _call_openai

    compact = _compact_payload(
        since=since,
        until=until,
        metrics=metrics,
        views_by_follow_type=views_by_follow_type,
        views_by_content_type=views_by_content_type,
        interactions_by_content_type=interactions_by_content_type,
        reel_summary=reel_summary,
        reels=reels,
        net_follows=net_follows,
    )

    try:
        profession = get_profession(client or {})
        prompt = profession.prompt("instagram_analytics_insights.txt")
        user = (
            f"Account: {account_name or 'Instagram'}\n"
            f"Date range: {since} to {until}\n"
            f"Analytics JSON: {compact}"
        )
        return _call_openai(
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": user},
            ],
            schema=INSIGHTS_SCHEMA,
            schema_name="instagram_analytics_insights",
            effort="medium",
            stage="instagram-analytics-insights",
            timeout=120.0,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[instagram-analytics-insights] LLM failed: {exc}", flush=True)
        return _fallback_insights(compact)
