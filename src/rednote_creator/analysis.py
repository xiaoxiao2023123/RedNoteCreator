"""Deterministic content evidence, not personality or demographic inference.

The initial vocabulary is an explainable baseline, not a trained classifier.
Topics and styles are literal text matches; similarity measures overlap only.
All display caps below are UI/read-budget limits, not calibrated quality gates.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from rednote_creator.activity import peer_activity

TOPICS = {
    "AI与智能体": (
        "ai",
        "agent",
        "agents",
        "llm",
        "llms",
        "智能体",
        "大模型",
        "人工智能",
        "提示词",
    ),
    "算法与工程": ("算法", "推荐系统", "代码", "编程", "工程", "模型训练", "python"),
    "论文与研究": ("论文", "研究", "arxiv", "实验", "paper"),
    "职场与成长": ("职场", "工作", "上班", "离职", "面试", "求职", "升职", "职业", "同事"),
    "工具与效率": ("工具", "效率", "工作流", "自动化", "软件", "插件"),
    "日常与生活": ("生活", "日常", "记录", "周末", "碎碎念"),
    "旅行与户外": ("旅行", "旅游", "徒步", "露营", "海边", "攻略", "看世界"),
    "宠物": ("宠物", "猫咪", "小猫", "狗狗", "小狗", "养猫", "养狗"),
    "美食与烹饪": ("美食", "做饭", "食谱", "烹饪", "餐厅"),
    "穿搭与美妆": ("穿搭", "美妆", "护肤", "化妆", "口红"),
    "运动与健身": ("健身", "跑步", "瑜伽", "运动", "训练计划"),
    "摄影与创作": ("摄影", "拍摄", "剪辑", "创作", "构图", "视频制作"),
}
STYLES = {
    "步骤教学": ("教程", "步骤", "如何", "怎么", "入门", "第一步", "复现"),
    "实测与对比": ("实测", "对比", "评测", "测试结果", "亲测"),
    "经验复盘": ("复盘", "踩坑", "经验", "教训", "失败", "总结"),
    "资讯解读": ("发布", "更新", "解读", "新闻", "最新", "论文"),
    "个人叙事": ("我", "我的", "今天", "记录", "碎碎念"),
}
NEEDS = {
    "步骤与复现": ("怎么", "如何", "步骤", "教程", "复现"),
    "资料与来源": ("链接", "资料", "出处", "来源", "论文", "代码"),
    "比较与选择": ("对比", "区别", "哪个好", "推荐", "选择"),
    "使用障碍": ("报错", "失败", "不会", "不懂", "问题"),
}
AUDIENCE_NEEDS = {
    "AI与智能体": "希望了解智能体或大模型的能力与使用方式的人",
    "算法与工程": "希望理解算法思路和工程实践的人",
    "论文与研究": "希望了解研究问题、实验结论及原始资料的人",
    "职场与成长": "关心工作经历、职业选择与成长方法的人",
    "工具与效率": "寻找工具选择和效率改进办法的人",
    "日常与生活": "希望交流日常经历与生活安排的人",
    "旅行与户外": "对出行安排、户外活动和生活体验感兴趣的人",
    "宠物": "关注养宠陪伴与宠物日常体验的人",
    "美食与烹饪": "寻找饮食体验、做饭方法或餐厅参考的人",
    "穿搭与美妆": "寻找穿搭、美妆或护肤方法参考的人",
    "运动与健身": "希望了解运动方式和训练体验的人",
    "摄影与创作": "希望学习拍摄、剪辑或表达方法的人",
}


def _matches(text: str, term: str) -> bool:
    text, term = text.casefold(), term.casefold()
    # Python's Unicode \b treats Chinese characters as word characters, so it
    # misses "Agent教程". ASCII boundaries accept mixed Chinese/English writing
    # without finding "ai" inside "email" or "agent" inside "reagent".
    return (
        bool(re.search(r"(?<![a-z0-9_])" + re.escape(term) + r"(?![a-z0-9_])", text))
        if term.isascii()
        else term in text
    )


def labels(text: str, vocabulary: dict[str, tuple[str, ...]]) -> list[str]:
    lowered = text.lower()
    return [
        label for label, terms in vocabulary.items() if any(_matches(lowered, t) for t in terms)
    ]


def evidence(post: dict[str, Any]) -> dict[str, str]:
    return {key: str(post.get(key) or "") for key in ("note_id", "title", "url")}


def _without_hashtags(text: str) -> str:
    """Exclude inline platform tags from stronger title/body evidence."""
    text = re.sub(r"#[^#\n]{1,100}\[话题\]#?", " ", text)
    text = re.sub(r"#[^\s#]{1,100}#", " ", text)
    return re.sub(r"(?<![a-zA-Z0-9_])#[^\s#，。！？；、]+", " ", text)


def expected_audience(post: dict[str, Any]) -> list[dict[str, Any]]:
    """Describe supported needs, prioritizing title/body over promotional tags.

    At most five content-backed hypotheses are a display cap, not a demographic
    or popularity estimate. Tags are used only when content supplies no matched
    topic, with a smaller two-item cap and an explicit weak-evidence label.
    """
    title = _without_hashtags(str(post.get("title") or ""))
    body = _without_hashtags(str(post.get("body") or ""))
    candidates = []
    for topic, terms in TOPICS.items():
        title_hits = [term for term in terms if _matches(title, term)]
        body_hits = [term for term in terms if _matches(body, term)]
        if title_hits or body_hits:
            candidates.append((topic, title_hits, body_hits))
    weak = not candidates
    if weak:
        tag_text = " ".join(str(tag) for tag in post.get("tags") or [])
        candidates = [
            (topic, [], [term for term in terms if _matches(tag_text, term)])
            for topic, terms in TOPICS.items()
            if labels(tag_text, {topic: terms})
        ]
    # Prefer title support, then first appearance in the body. Dictionary order
    # is never a proxy for importance, e.g. AI tags must not outrank a life story.
    ranking_body = tag_text if weak else body
    candidates.sort(
        key=lambda item: (
            not bool(item[1]),
            min((title.casefold().find(term.casefold()) for term in item[1]), default=len(title)),
            min(
                (ranking_body.casefold().find(term.casefold()) for term in item[2]),
                default=len(ranking_body),
            ),
        )
    )
    result = []
    text = title + " " + body
    for topic, title_hits, body_hits in candidates[: 2 if weak else 5]:
        need = AUDIENCE_NEEDS[topic]
        if (
            not weak
            and topic == "职场与成长"
            and any(
                term in text for term in ("不上班", "不工作", "辞职", "离职", "休假", "生活选择")
            )
        ):
            need = "正在思考工作与个人生活如何安排的人"
        if not weak and topic == "AI与智能体" and labels(text, {"实测": STYLES["实测与对比"]}):
            need = "想比较智能体或大模型方案的实际效果与适用边界的人"
        if weak:
            reason = "仅标签出现「" + "、".join(body_hits[:3]) + "」；正文尚未提供对应依据"
            basis = "根据标签推测的弱线索；不能据此认定正文主题或实际受众"
        else:
            parts = []
            if title_hits:
                parts.append("标题出现「" + "、".join(title_hits[:3]) + "」")
            if body_hits:
                parts.append("正文出现「" + "、".join(body_hits[:3]) + "」")
            reason = "；".join(parts)
            basis = "根据稿件主题推测：" + reason + "；尚未由受众数据验证"
        result.append(
            {
                "label": need,
                "topic": topic,
                "basis": basis,
                "reason": reason,
                "source": "tags" if weak else "title_body",
                "evidence": [evidence(post)],
            }
        )
    return result


def post_topics(post: dict[str, Any]) -> list[str]:
    text = _without_hashtags(str(post.get("title", "")) + " " + str(post.get("body", "")))
    # Promotional tags must not overrule a readable work's actual topic.
    return labels(text, TOPICS) or list(dict.fromkeys(post.get("tags") or []))


def discovery_keywords(posts: list[dict[str, Any]], limit: int = 3) -> list[str]:
    """Bounded literal queries, with writing form for personal narratives.

    Search terms are candidate recall, never proof of matching positioning.
    Keep a broad query to avoid hiding relevant accounts without diary labels.
    """
    portrait = profile(posts)
    topics = [item["label"] for item in portrait["topics"]]
    texts = [_without_hashtags(str(p.get("title", "")) + " " + str(p.get("body", "")))
             for p in posts]
    terms = []
    for topic in topics:
        vocabulary = TOPICS.get(topic, (topic,))
        counts = [(sum(_matches(text, term) for text in texts), term) for term in vocabulary]
        count, term = max(counts, key=lambda item: item[0])
        if count:
            terms.append(term)
    if not terms:
        return list(dict.fromkeys(str(p["title"])[:40] for p in posts if p.get("title")))[:limit]
    personal = sum(bool(labels(text, {"personal": STYLES["个人叙事"]})) for text in texts)
    if personal * 2 >= len(posts):
        form = "工作日常" if "职场与成长" in topics else "日常记录"
        queries = [f"{term} {form}" for term in terms[:2]] + terms[:1]
    else:
        queries = terms
    return list(dict.fromkeys(queries))[:limit]


def title_tokens(title: str) -> set[str]:
    """Literal fallback for domains outside the baseline vocabulary, not semantics."""
    tokens = set(re.findall(r"[a-z]{3,}", title.lower()))
    for segment in re.findall(r"[\u4e00-\u9fff]+", title[:120]):
        tokens.update(segment[index : index + 2] for index in range(len(segment) - 1))
    return tokens - {
        "the",
        "and",
        "for",
        "with",
        "我的",
        "今天",
        "如何",
        "怎么",
        "这个",
        "一个",
        "我们",
        "分享",
        "记录",
        "教程",
        "入门",
        "最新",
    }


def profile(posts: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize an author's observable works with per-claim references."""
    buckets: dict[str, dict[str, list[dict[str, str]]]] = {
        "topics": defaultdict(list),
        "styles": defaultdict(list),
        "formats": defaultdict(list),
        "text_tokens": defaultdict(list),
    }
    for post in posts:
        text = str(post.get("title", "")) + " " + str(post.get("body", ""))
        values = {
            "topics": post_topics(post),
            "text_tokens": sorted(title_tokens(str(post.get("title", "")))),
            "styles": labels(text, STYLES),
            "formats": [str(post.get("content_type") or "unknown")],
        }
        for category, names in values.items():
            for name in names:
                buckets[category][name].append(evidence(post))
    result: dict[str, Any] = {"post_count": len(posts)}
    for category, groups in buckets.items():
        result[category] = [
            {"label": name, "count": len(refs), "evidence": refs[:5]}
            for name, refs in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0]))[
                : (100 if category == "text_tokens" else 8)
            ]
        ]
    topic_names = [item["label"] for item in result["topics"][:3]]
    style_names = [item["label"] for item in result["styles"][:2]]
    result["summary"] = (
        f"在已采集的 {len(posts)} 篇作品中，主题线索集中在 {'、'.join(topic_names)}；"
        f"表达线索包括 {'、'.join(style_names) or '尚未识别'}。"
        if topic_names
        else "作品证据不足，暂不判断创作定位。可补充正文、标签或更多历史作品。"
    )
    return result


def compare_peers(
    own: dict[str, Any], peers: dict[str, list[dict[str, Any]]], profiles: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    own_topics = {item["label"] for item in own["topics"]}
    own_styles = {item["label"] for item in own["styles"]}
    own_tokens = {item["label"] for item in own.get("text_tokens", [])}
    results: list[dict[str, Any]] = []
    for creator_id, posts in peers.items():
        other = profile(posts)
        other_topics = {item["label"] for item in other["topics"]}
        other_styles = {item["label"] for item in other["styles"]}
        shared = own_topics & other_topics
        other_tokens = {item["label"] for item in other["text_tokens"]}
        shared_tokens = own_tokens & other_tokens
        if not shared and not shared_tokens:
            continue
        # Jaccard similarity has no performance interpretation; sorting is
        # content relevance, not a causal or popularity-based quality ranking.
        topic_overlap = (
            len(shared) / len(own_topics | other_topics)
            if shared
            else len(shared_tokens) / len(own_tokens | other_tokens)
        )
        shared_styles = own_styles & other_styles
        # Equal topic/style weights are an initial, transparent relevance heuristic.
        # Missing style evidence leaves topic relevance alone and is disclosed.
        style_overlap = (
            len(shared_styles) / len(own_styles | other_styles)
            if own_styles and other_styles
            else None
        )
        similarity = (
            (topic_overlap + style_overlap) / 2 if style_overlap is not None else topic_overlap
        )
        info = profiles.get(creator_id, {})
        new_styles = sorted(other_styles - own_styles)
        differences = []
        if other_topics - own_topics:
            differences.append("对方还覆盖：" + "、".join(sorted(other_topics - own_topics)))
        if own_topics - other_topics:
            differences.append("你还覆盖：" + "、".join(sorted(own_topics - other_topics)))
        if new_styles:
            differences.append("对方作品中另有表达线索：" + "、".join(new_styles))
        matching = [
            post
            for post in posts
            if shared & set(post_topics(post))
            or (not shared and shared_tokens & title_tokens(str(post.get("title", ""))))
        ]
        matching.sort(key=lambda post: (-bool(post.get("body")), str(post["note_id"])))
        learning = (
            [f"围绕共同主题 {'、'.join(sorted(shared))}，比较开头问题、论据和结尾行动。"]
            if shared
            else [
                f"标题共同词「{'、'.join(sorted(shared_tokens)[:5])}」提供了弱文本线索；先核对作品是否真的同题，再比较表达。"
            ]
        )
        if not shared:
            differences.append("仅匹配标题文字，尚不能确认相同主题或相同风格。")
        style_examples = []
        for style in new_styles[:2]:
            examples = [
                post
                for post in posts
                if style
                in labels(str(post.get("title", "")) + " " + str(post.get("body", "")), STYLES)
            ]
            if examples:
                style_examples.append(examples[0])
                learning.append(
                    f"参考《{examples[0]['title']}》的「{style}」，观察是否适合你的目标定位。"
                )
        results.append(
            {
                "creator_id": creator_id,
                "display_name": info.get("display_name")
                or posts[0].get("creator_name")
                or creator_id,
                "profile_url": info.get("profile_url")
                or f"https://www.xiaohongshu.com/user/profile/{creator_id}",
                "similarity": round(similarity, 3),
                "shared_topics": sorted(shared),
                "shared_text_tokens": sorted(shared_tokens)[:10],
                "match_basis": "topic_and_style" if shared else "weak_title_overlap",
                "shared_styles": sorted(shared_styles),
                "style_evidence": "available" if style_overlap is not None else "insufficient",
                "differences": differences or ["当前样本尚未提供足够的差异证据。"],
                "learning_points": learning,
                "evidence": list(
                    {p["note_id"]: evidence(p) for p in matching[:3] + style_examples}.values()
                ),
                "post_count": len(posts),
                **peer_activity(posts),
            }
        )
    # Scores from topic overlap and lexical fallback are not comparable evidence.
    # Keep all topic-backed candidates before weak title matches, even when a
    # short generic title happens to have a large lexical Jaccard score.
    return sorted(
        results,
        key=lambda item: (
            item["activity"] != "active",
            item["match_basis"] == "weak_title_overlap",
            -item["similarity"],
            item["creator_id"],
        ),
    )[:10]


def audience(
    latest: dict[str, Any] | None, interactions: list[dict[str, Any]], posts: list[dict[str, Any]]
) -> dict[str, Any]:
    selected = [item for item in interactions if latest and item["note_id"] == latest["note_id"]]
    actor_notes: dict[str, set[str]] = defaultdict(set)
    for item in interactions:
        actor_notes[item["actor_id"]].add(item["note_id"])
    needs: Counter[str] = Counter()
    hours: Counter[int] = Counter()
    unknown = 0
    for item in selected:
        needs.update(labels(item.get("text", ""), NEEDS))
        if item.get("occurred_at"):
            date = datetime.fromisoformat(item["occurred_at"]).astimezone(ZoneInfo("Asia/Shanghai"))
            hours[date.hour] += 1
        else:
            unknown += 1
    actors = sorted({item["actor_id"] for item in selected})
    public_actors = []
    for actor_id in actors:
        records = [item for item in selected if item["actor_id"] == actor_id]
        public_actors.append(
            {
                "actor_id": actor_id,
                "display_name": next(
                    (x["actor_name"] for x in records if x.get("actor_name")), actor_id
                ),
                "self_description": next(
                    (x["actor_bio"] for x in records if x.get("actor_bio")), ""
                ),
                "interaction_count": len(records),
                "interacted_post_count": len(actor_notes[actor_id]),
            }
        )
    expected = expected_audience(latest) if latest else []
    return {
        "expected": expected,
        "observed": {
            "interaction_count": len(selected),
            "unique_actors": len(actors),
            "repeat_actors": sum(len(actor_notes[actor]) > 1 for actor in actors),
            "actors": public_actors[:50],
            "needs": [
                {"label": name, "count": count, "evidence": [evidence(latest)] if latest else []}
                for name, count in needs.most_common()
            ],
            "hours": [{"hour": hour, "count": count} for hour, count in sorted(hours.items())],
            "timezone": "Asia/Shanghai",
            "unknown_time_count": unknown,
        },
        "limitations": [
            "仅描述已采集的可见互动；不能代表所有观看者或曝光人群。",
            "互动时段是观察结果，不能据此证明最佳发稿时间；未知发生时间不参与时段统计。",
            "公开自述按原文展示，不从点赞推断年龄、性别、职业或人格。",
            "预期受众是标题与正文触发的需求假设，最多五项；仅有标签时最多两项弱线索。",
            "规则未命中的需求保持未知；不会为凑足人群数量而复述标签或补造身份。",
        ],
    }


def draft_advice(
    title: str, body: str, own: dict[str, Any], posts: list[dict[str, Any]], goal: str
) -> dict[str, Any]:
    text = title + "\n" + body
    topics = labels(text, TOPICS)
    own_topics = {item["label"] for item in own["topics"]}
    overlap = own_topics & set(topics)
    refs = [evidence(post) for post in posts if set(topics) & set(post_topics(post))][:5]
    suggestions = []
    if not body.strip():
        suggestions.append(
            {
                "title": "补充正文或视频脚本",
                "reason": "当前只有标题，无法审查论证、步骤与表达结构。",
                "evidence": refs,
            }
        )
    else:
        if labels(text, {"教程": STYLES["步骤教学"]}) and not re.search(
            r"第一步|步骤\s*1|1[.、]|首先", body
        ):
            suggestions.append(
                {
                    "title": "把教学承诺落实为步骤",
                    "reason": (
                        "标题或正文承诺教学，但尚未识别明确的第一步；补充输入、操作和可检查的结果。"
                    ),
                    "evidence": refs,
                }
            )
        if labels(text, {"实测": STYLES["实测与对比"]}) and not any(
            word in body for word in ("条件", "样本", "环境", "版本")
        ):
            suggestions.append(
                {
                    "title": "说明实测条件",
                    "reason": "稿件含实测或对比表述，建议补充版本、样本和比较条件，让读者能复核。",
                    "evidence": refs,
                }
            )
        if labels(text, {"研究": TOPICS["论文与研究"]}) and not re.search(
            r"https?://|doi:|arxiv:", body, re.I
        ):
            suggestions.append(
                {
                    "title": "附上原始资料链接",
                    "reason": (
                        "稿件涉及研究，但尚未找到可核对链接；"
                        "标注论文或原始资料，区分引用和你的解释。"
                    ),
                    "evidence": refs,
                }
            )
        suggestions.append(
            {
                "title": "验证这篇稿件服务的具体问题",
                "reason": (
                    "在开头写清读者遇到什么问题，结尾给出可执行行动；发布后对照评论中的问题复盘。"
                ),
                "evidence": refs,
            }
        )
    alignment = (
        "延续已有主题：" + "、".join(sorted(overlap))
        if overlap
        else "当前草稿与已识别历史主题没有重合；可作为新方向实验，不据此否定转型。"
    )
    if goal:
        alignment += " 你设定的发展方向：" + goal
    return {
        "topics": topics,
        "alignment": alignment,
        "expected_audience": [
            item["label"] for item in expected_audience({"title": title, "body": body})
        ],
        "suggestions": suggestions,
        "references": refs,
        "limitations": [
            "本地规则基于稿件文本给出可核对建议，不预测流量。",
            "未提供的视频画面、声音和字幕不参与分析。",
        ],
    }
