"""Read a creator's dated, evidence-bound positioning and its model-authored search plan."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from rednote_creator.sampling import RECENT_OWN_LIMIT, latest_own_posts

if TYPE_CHECKING:
    from rednote_creator.service import CreatorService


def _published(value: Any) -> str | None:
    try:
        date = datetime.fromisoformat(value)
        return date.astimezone(UTC).isoformat() if date.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def build_publication(posts: list[dict[str, Any]]) -> dict[str, Any]:
    """Use real publication dates only; observation/generation dates never fill gaps."""
    own = [post for post in posts if post.get("role", "own") == "own"]
    dates = [_published(post.get("published_at")) for post in own]
    known = sorted(date for date in dates if date is not None)
    # Source adapters for legacy reports may have no note ID, and remain unknown.
    identified = [post for post in own if post.get("note_id")]
    return {
        "scope": "已采集自己稿件的真实发布时间",
        "post_count": len(own),
        "known_date_count": len(known),
        "unknown_date_count": len(own) - len(known),
        "earliest_published_at": known[0] if known else None,
        "latest_published_at": known[-1] if known else None,
        "latest_note_ids": [
            post["note_id"] for post in latest_own_posts(identified, RECENT_OWN_LIMIT)
        ],
    }


def build_positioning_sources(sample: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for post in sample:
        if post.get("role", "own") != "own":
            continue
        body = str(post.get("body") or "") if post.get("detail_read") else ""
        result.append(
            {
                "source_id": post.get("source_id", ""),
                "note_id": post["note_id"],
                "title": str(post.get("title") or ""),
                "published_at": _published(post.get("published_at")),
                "body_hash": hashlib.sha256(body.encode()).hexdigest(),
            }
        )
    return result


def _queries(report: dict[str, Any]) -> list[dict[str, str]]:
    plan = report.get("peer_search")
    if not isinstance(plan, list) or not 1 <= len(plan) <= 3:
        return []
    result = []
    seen = set()
    for item in plan:
        if not isinstance(item, dict):
            return []
        keyword, reason = item.get("keyword"), item.get("reason")
        if not isinstance(keyword, str) or not isinstance(reason, str):
            return []
        keyword, reason = " ".join(keyword.split()), reason.strip()
        if not 1 <= len(keyword) <= 40 or not 1 <= len(reason) <= 120:
            return []
        if keyword.casefold() not in seen:
            result.append({"keyword": keyword, "reason": reason})
            seen.add(keyword.casefold())
    return result


def build_core_positioning(service: CreatorService) -> dict[str, Any]:
    # Imported only when called, after service/research module initialization.
    from rednote_creator.research import PROMPT_VERSION

    result: dict[str, Any] = {
        "status": "missing",
        "positioning": None,
        "publication": build_publication([]),
        "sources": [],
        "generated_at": None,
        "model": None,
        "excluded_peer_ids": [],
        "discovery": {
            "status": "waiting_positioning",
            "queries": [],
            "message": "先阅读自己的作品并生成核心定位，再按定位寻找同行。",
        },
    }
    owner = service.owner()
    if (
        not owner
        or not service.db.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_jobs'"
        ).fetchone()
    ):
        return result
    row = service.db.conn.execute(
        "SELECT data_json FROM research_jobs WHERE owner_id=? AND status='complete' "
        "ORDER BY rowid DESC LIMIT 1",
        (owner["creator_id"],),
    ).fetchone()
    if not row:
        return result
    try:
        job = json.loads(row[0])
        report = job.get("report") if isinstance(job, dict) else None
    except (TypeError, ValueError):
        report = None
    if not isinstance(report, dict):
        return result
    saved_sources = report.get("positioning_sources")
    has_sources = isinstance(saved_sources, list) and bool(saved_sources)
    sources: list[dict[str, Any]] = (
        saved_sources
        if isinstance(saved_sources, list)
        else [
            {
                "source_id": item.get("source_id"),
                "note_id": None,
                "title": item.get("title", ""),
                "published_at": None,
                "body_hash": None,
            }
            for item in report.get("sources", [])
            if isinstance(item, dict) and item.get("role") == "own"
        ]
    )
    sources = [deepcopy(item) for item in sources if isinstance(item, dict)]
    publication = report.get("publication")
    result.update(
        status="outdated",
        positioning=deepcopy(report.get("positioning")),
        sources=sources,
        publication=deepcopy(publication)
        if isinstance(publication, dict)
        else build_publication(sources),
        generated_at=report.get("generated_at"),
        model=report.get("model"),
        excluded_peer_ids=[
            peer["creator_id"]
            for peer in report.get("peers", [])
            if isinstance(peer, dict)
            and peer.get("relation") == "not_comparable"
            and isinstance(peer.get("creator_id"), str)
        ],
    )
    message = "定位依据或版本已变化；保留历史结论，重新分析后再寻找同行。"
    own = [
        post for post in service._rows("creator_posts") if post["creator_id"] == owner["creator_id"]
    ]
    current = {item["note_id"]: item for item in build_positioning_sources(own)}
    source_ids = {item["note_id"] for item in sources if isinstance(item.get("note_id"), str)}
    latest_ids = {post["note_id"] for post in latest_own_posts(own, RECENT_OWN_LIMIT)}
    fields = ("note_id", "title", "published_at", "body_hash")
    consistent = bool(has_sources and sources and len(source_ids) == len(sources)) and all(
        isinstance(item.get("note_id"), str)
        and item["note_id"] in current
        and all(item.get(field) == current[item["note_id"]][field] for field in fields)
        for item in sources
    )
    queries = _queries(report)
    positioning = report.get("positioning")
    if (
        report.get("prompt_version") == PROMPT_VERSION
        and consistent
        and latest_ids <= source_ids
        and isinstance(publication, dict)
        and isinstance(positioning, dict)
        and positioning.get("expression_style")
        and queries
    ):
        result["status"] = "ready"
        result["discovery"] = {
            "status": "ready",
            "queries": queries,
            "message": "将按当前核心定位的检索词寻找同行；候选仍需阅读验证。",
        }
    else:
        result["discovery"]["message"] = message
    return result
