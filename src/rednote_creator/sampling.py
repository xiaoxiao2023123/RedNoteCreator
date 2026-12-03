"""Deterministic, small reading samples based only on list metadata.

Title/tag overlap is a sampling approximation, not semantic understanding.
Filling in a selected note's body never changes which notes are selected.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from copy import deepcopy
from datetime import datetime
from typing import Any

from rednote_creator import activity
from rednote_creator.activity import is_recent, publication_time
from rednote_creator.analysis import compare_peers, profile

RECENT_OWN_LIMIT = 5
MAX_OWN_SAMPLES = 7
MAX_PEER_SAMPLES = 4
_OVERVIEW_GROUP_LIMIT = 12
_TITLE_RULES = (
    (
        "work",
        "工作与职业感受",
        r"职场|上班|下班|求职|面试|加班|绩效|复工|"
        r"(?:算法|程序员|工程师).{0,10}(?:周[一二三四五六日天]|一天|日记|日常)",
    ),
    (
        "technology",
        "技术与方法",
        r"\bai\b|agent\b|算法|模型|代码|编程|论文|提示词|检索|评测|评估|工具|skill\b",
    ),
    ("travel", "旅行与户外", r"旅行|旅游|露营|野营|登山|徒步|海边|出游|风景"),
    ("food", "饮食与烹饪", r"食谱|做饭|烹饪|美食|餐厅|咖啡|烘焙|甜品|厨房"),
    ("pets", "宠物与动物", r"宠物|养猫|养狗|猫咪|小狗|小猫|遛狗"),
    ("fitness", "运动与锻炼", r"运动|健身|跑步|瑜伽|游泳|骑行"),
    ("creative", "兴趣与创作", r"摄影|绘画|画画|手工|陶艺|古琴|吉他|读书|书评|音乐"),
)


def _title_group(post: dict[str, Any]) -> tuple[str, str]:
    title = str(post.get("title") or "")
    for identity, label, pattern in _TITLE_RULES:
        if re.search(pattern, title, re.I):
            return identity, label
    # Literal groups are exact normalized titles, never invented semantic clusters.
    cleaned = re.sub(r"\d{4}[年./-]\d{1,2}[月./-]\d{1,2}日?|\d{6,8}", " ", title.casefold())
    cleaned = re.sub(
        r"\d+|(?:星期|周)[一二三四五六日天]|第[一二三四五六七八九十]+[期篇集]", " ", cleaned
    )
    cleaned = re.sub(
        r"日常|每日|每天|今天|昨日|记录|碎碎念|随手记|随手拍|日记|周记|\bdaily\b|\bvlog\b",
        " ",
        cleaned,
    )
    cleaned = " ".join(re.findall(r"[a-z]{2,}|[\u4e00-\u9fff]+", cleaned))
    if not _tokens(cleaned):
        return f"sparse:{post['note_id']}", "标题线索不足（不判重复）"
    identity = hashlib.sha256(cleaned.encode()).hexdigest()[:16]
    return f"literal:{identity}", f"其他标题：{cleaned[:24]}"


def _ordered_unique(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        posts,
        key=lambda p: (
            _time(p) is None,
            -(_time(p) or 0),
            str(p.get("note_id", "")),
        ),
    )
    unique: dict[str, dict[str, Any]] = {}
    for post in ordered:
        unique.setdefault(str(post["note_id"]), post)
    return list(unique.values())


def select_own_posts(
    own: list[dict[str, Any]],
    strategy: str,
    frozen_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Keep five recent works; optionally cover two other title groups, with visible reasons."""
    if strategy not in {"recent", "representative"}:
        raise ValueError("strategy must be 'recent' or 'representative'")
    ordered = _ordered_unique(own)
    groups = {post["note_id"]: _title_group(post) for post in ordered}
    selected: list[dict[str, Any]] = []

    def add(post: dict[str, Any], reason: str) -> None:
        group_id, group_label = groups[post["note_id"]]
        selected.append(
            {
                **deepcopy(post),
                "sample_reason": reason,
                "title_group": group_label,
                "title_group_id": group_id,
            }
        )

    recent = [post for post in ordered if _time(post) is not None]
    baseline = recent if strategy == "recent" else ordered
    for post in baseline[:RECENT_OWN_LIMIT]:
        add(
            post,
            "真实发布日期最近五篇"
            if _time(post) is not None
            else "已知日期不足五篇：未知日期仅作定位补充，不视为最新",
        )
    if strategy == "recent":
        return selected
    selected_ids = {post["note_id"] for post in selected}
    covered = {post["title_group_id"] for post in selected}
    candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for post in ordered:
        group_id = groups[post["note_id"]][0]
        if (
            post["note_id"] not in selected_ids
            and group_id not in covered
            and not group_id.startswith("sparse:")
        ):
            candidates[group_id].append(post)
    by_id = {post["note_id"]: post for post in ordered}
    frozen = [by_id[note_id] for note_id in (frozen_ids or []) if note_id in by_id]
    counts: dict[str, int] = defaultdict(int)
    for group_id, _ in groups.values():
        counts[group_id] += 1
    remaining = [
        candidates[group_id][0]
        for group_id in sorted(
            candidates,
            key=lambda group_id: (
                -counts[group_id],
                _time(candidates[group_id][0]) is None,
                -(_time(candidates[group_id][0]) or 0),
                group_id,
            ),
        )
    ]
    for post in frozen + remaining:
        group_id = groups[post["note_id"]][0]
        if len(selected) >= MAX_OWN_SAMPLES:
            break
        if group_id not in candidates or group_id in covered:
            continue
        reason = "补充近期未覆盖的标题组代表"
        if _time(post) is None:
            reason += "；发布时间未知，不视为最新"
        add(post, reason)
        covered.add(group_id)
    return selected


def title_overview(own: list[dict[str, Any]], selected: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize all observed titles with bounded examples; never claim body understanding."""
    ordered = _ordered_unique(own)
    selected_ids = {post["note_id"] for post in selected}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    labels = {}
    for post in ordered:
        identity, label = _title_group(post)
        grouped[identity].append(post)
        labels[identity] = label
    identities = sorted(
        grouped,
        key=lambda key: (
            not any(post["note_id"] in selected_ids for post in grouped[key]),
            -len(grouped[key]),
            key,
        ),
    )
    groups = []
    example_count = 0
    shortened = False
    for identity in identities[:_OVERVIEW_GROUP_LIMIT]:
        members = grouped[identity]
        examples = sorted(members, key=lambda post: post["note_id"] not in selected_ids)
        titles = list(
            dict.fromkeys(
                str(p.get("title") or "").strip()
                for p in examples
                if str(p.get("title") or "").strip()
            )
        )[:2]
        shortened |= any(len(title) > 80 for title in titles)
        example_count += len(titles)
        groups.append(
            {
                "id": identity,
                "label": labels[identity],
                "count": len(members),
                "selected_count": sum(p["note_id"] in selected_ids for p in members),
                "representative_titles": [title[:80] for title in titles],
            }
        )
    title_count = sum(bool(str(post.get("title") or "").strip()) for post in ordered)
    omitted = max(0, title_count - example_count)
    return {
        "observed_title_count": title_count,
        "total_post_count": len(ordered),
        "group_count": len(grouped),
        "shown_group_count": len(groups),
        "omitted_group_count": max(0, len(grouped) - len(groups)),
        "omitted_title_count": omitted,
        "truncated": bool(omitted or shortened or len(grouped) > len(groups)),
        "groups": groups,
        "limitations": [
            "按标题关键词和完全一致的去日期标题分组，只是词面线索，不代表语义相同或已读正文。",
            "日期、日常模板和稀疏标题不作为内容重复依据；已采标题不保证覆盖账号全部历史。",
            "摘要最多12组、每组2个标题、每标题80字；省略数量已披露。",
        ],
    }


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


def _select(posts: list[dict[str, Any]], limit: int, strategy: str) -> list[dict[str, Any]]:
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
    chosen: list[int] = []
    remaining = list(range(len(ordered)))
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
    return [post for post in _ordered_unique(posts) if _time(post) is not None][:limit]


def sample_posts(
    owner: dict[str, Any] | None,
    own: list[dict[str, Any]],
    peers: dict[str, list[dict[str, Any]]],
    profiles: dict[str, dict[str, Any]],
    strategy: str = "representative",
) -> list[dict[str, Any]]:
    """Copy five recent own notes, at most two historical groups, and four peer notes.

    Own selection follows select_own_posts; bodies never drive selection.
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

    for post in select_own_posts(own, strategy):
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
        peer
        for peer in compare_peers(profile(own_view), peer_views, profiles)
        if peer["activity"] == "active"
    ]
    now = activity.current_time()
    for peer in active[: MAX_PEER_SAMPLES // 2]:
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
