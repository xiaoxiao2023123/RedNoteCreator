"""Recent publishing evidence, never inferred from collection time or note IDs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

WINDOW_DAYS = 30


def current_time() -> datetime:
    return datetime.now(UTC)


def publication_time(post: dict[str, Any]) -> datetime | None:
    value = post.get("published_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def is_recent(post: dict[str, Any], *, now: datetime | None = None) -> bool:
    now = now or current_time()
    published = publication_time(post)
    return published is not None and now - timedelta(days=WINDOW_DAYS) <= published <= now


def peer_activity(posts: list[dict[str, Any]], *, now: datetime | None = None) -> dict[str, Any]:
    """One recent dated work establishes recent evidence, not a sustained cadence."""
    now = now or current_time()
    dates = [publication_time(post) for post in posts]
    known = [date for date in dates if date is not None and date <= now]
    recent = sum(now - timedelta(days=WINDOW_DAYS) <= date for date in known)
    unresolved = len(dates) - len(known)
    status = (
        "active" if recent else ("unknown" if unresolved or not posts else "no_recent_evidence")
    )
    messages = {
        "active": f"当前样本有 {recent} 篇近30天发布证据；不据此断言持续发稿频率。",
        "unknown": "发布时间待核实；当前样本没有近期发布证据。",
        "no_recent_evidence": "当前样本没有近期发布证据，不代表账号近30天没有发稿。",
    }
    return {
        "activity": status,
        "last_published_at": max(known).isoformat() if known else None,
        "recent_post_count": recent,
        "unknown_publication_count": unresolved,
        "window_days": WINDOW_DAYS,
        "activity_note": messages[status],
    }
