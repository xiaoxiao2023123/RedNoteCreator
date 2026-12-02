"""Deterministic, small reading samples based only on list metadata.

Title/tag overlap is a sampling approximation, not semantic understanding.
Filling in a selected note's body never changes which notes are selected.
"""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime
from typing import Any

from rednote_creator import activity
from rednote_creator.activity import is_recent, publication_time
from rednote_creator.analysis import compare_peers, profile


def _time(post: dict[str, Any]) -> float | None:
    value = post.get("published_at")
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _tokens(text: str) -> set[str]:
    text = re.sub(r"\d+", " ", text.casefold())
    text = re.sub(r"(?:星期|周)[一二三四五六日天]|第[一二三四五六七八九十]+[期篇集]", " ", text)
    text = re.sub(
        r"日常|每日|每天|今天|昨日|记录|碎碎念|随手记|随手拍|日记|周记|\bdaily\b|\bvlog\b",
        " ",
        text,
    )
    tokens = set(re.findall(r"[a-z]{2,}", text))
    for segment in re.findall(r"[\u4e00-\u9fff]+", text):
        tokens.update(segment[index : index + 2] for index in range(len(segment) - 1))
    return tokens


def _overlap(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def _select(posts: list[dict[str, Any]], limit: int, strategy: str,
            required_ids: list[str] | None = None) -> list[dict[str, Any]]:
    # Known times precede unknown times; IDs break ties without depending on
    # arrival order or on subsequently collected body/detail fields.
    ordered = sorted(
        posts,
        key=lambda post: (_time(post) is None, -(_time(post) or 0), str(post.get("note_id", ""))),
    )
    titles = [_tokens(str(post.get("title") or "")) for post in ordered]
    features = [
        title | _tokens(" ".join(str(tag) for tag in post.get("tags") or []))
        for post, title in zip(ordered, titles, strict=True)
    ]
    times = [_time(post) for post in ordered]
    known = [time for time in times if time is not None]
    span = max(known) - min(known) if known else 0
    chosen = [index for note_id in (required_ids or [])
              for index, post in enumerate(ordered) if post.get("note_id") == note_id][:limit]
    remaining = [index for index in range(len(ordered)) if index not in chosen]
    while remaining and len(chosen) < limit:
        eligible = []
        for index in remaining:
            note_id = ordered[index].get("note_id")
            same_id = note_id and any(note_id == ordered[other].get("note_id") for other in chosen)
            # Conservative initial duplicate heuristic: at least four title
            # tokens and 0.85 overlap. Common tags never establish duplication;
            # sparse titles remain eligible. These are not semantic confidences.
            repeated = any(
                min(len(titles[index]), len(titles[other])) >= 4
                and _overlap(titles[index], titles[other]) >= 0.85
                for other in chosen
            )
            if not same_id and not repeated:
                eligible.append(index)
        if not eligible:
            break
        if strategy == "recent" or not chosen:
            picked = eligible[0]
        else:

            def diversity(index: int) -> float:
                content = 1 - max(_overlap(features[index], features[other]) for other in chosen)
                selected_times = [times[other] for other in chosen if times[other] is not None]
                current = times[index]
                # Equal-weight content/time novelty is an exploratory sampling
                # rule; unknown time contributes zero, not invented recency.
                temporal = (
                    min(
                        abs(current - previous)
                        for previous in selected_times
                        if previous is not None
                    )
                    / span
                    if current is not None and selected_times and span
                    else 0.0
                )
                return content + temporal

            picked = max(eligible, key=diversity)  # Stable ties use the recent-first order.
        chosen.append(picked)
        remaining.remove(picked)
    return [ordered[index] for index in chosen]


def latest_own_posts(posts: list[dict[str, Any]], limit: int = 2) -> list[dict[str, Any]]:
    """Known publication dates only; near-duplicate titles never remove revision targets."""
    dated = sorted((p for p in posts if _time(p) is not None),
                   key=lambda p: (-(_time(p) or 0), str(p.get("note_id", ""))))
    unique: dict[str, dict[str, Any]] = {}
    for post in dated:
        unique.setdefault(str(post["note_id"]), post)
    return list(unique.values())[:limit]


def sample_posts(
    owner: dict[str, Any] | None,
    own: list[dict[str, Any]],
    peers: dict[str, list[dict[str, Any]]],
    profiles: dict[str, dict[str, Any]],
    strategy: str = "representative",
) -> list[dict[str, Any]]:
    """Copy up to three own notes and two notes from each of two related peers.

    The newest two known own notes are always first, even with similar titles.
    The remaining own slot favors diversity or recency; bodies never drive selection.
    Peers require a known publication in the preceding 30 days. Ranking uses
    body-free views; weak title matches remain explicitly weak candidates.
    """
    if strategy not in {"recent", "representative"}:
        raise ValueError("strategy must be 'recent' or 'representative'")
    result: list[dict[str, Any]] = []

    def append(post: dict[str, Any], role: str, name: str) -> None:
        copied = deepcopy(post)
        copied.update(
            source_id=f"S{len(result) + 1}",
            role=role,
            creator_name=post.get("creator_name") or name or post.get("creator_id", ""),
        )
        result.append(copied)

    required = [post["note_id"] for post in latest_own_posts(own)]
    for post in _select(own, 3, strategy, required):
        append(post, "own", (owner or {}).get("display_name", ""))
    own_ids = {post.get("creator_id") for post in own} | {(owner or {}).get("creator_id")}
    eligible_peers = {
        creator_id: posts for creator_id, posts in peers.items() if creator_id not in own_ids
    }
    # Only list metadata participates in ranking. Return the original records,
    # not these views, so all detail fields remain available to the reader.
    own_view = [{**post, "body": ""} for post in own]
    peer_views = {
        creator_id: [{**post, "body": ""} for post in posts]
        for creator_id, posts in eligible_peers.items()
    }
    active = [
        peer for peer in compare_peers(profile(own_view), peer_views, profiles)
        if peer["activity"] == "active"
    ]
    now = activity.current_time()
    for peer in active[:2]:
        posts = eligible_peers[peer["creator_id"]]
        recent = [post for post in posts if is_recent(post, now=now)]
        # Start with dated recent works; use older/unknown samples only when
        # there are not two distinct recent works available for this account.
        selected = _select(recent, 2, strategy)
        if len(selected) < 2:
            valid = [post for post in posts if (publication_time(post) or now) <= now]
            selected = _select(valid, 2, strategy)
        for post in selected:
            append(post, "peer", peer["display_name"])
    return result
