"""Synthetic evidence: no private account data is committed to this suite."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rednote_creator import performance
from rednote_creator.database import Database
from rednote_creator.performance import PerformanceService
from rednote_creator.performance_api import create_performance_router
from rednote_creator.performance_models import SettingsInput, SnapshotBatch, SyncResult
from rednote_creator.service import CreatorService

if TYPE_CHECKING:
    from pathlib import Path

PUB = "2026-01-01T15:59:00+00:00"  # 23:59 Shanghai, not UTC midnight.
NOW = datetime(2026, 1, 12, 4, tzinfo=UTC)
SOURCE = "https://creator.xiaohongshu.com/statistics/data-analysis"


@pytest.fixture
def subject(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PerformanceService:
    monkeypatch.setattr(performance, "current_time", lambda: NOW)
    db = Database(tmp_path / "test.db")
    service = CreatorService(db)
    service.setup({"creator_id": "owner", "display_name": "合成账号"})
    service.ingest(
        {
            "posts": [
                {
                    "note_id": "note",
                    "creator_id": "owner",
                    "title": "算法日记",
                    "published_at": PUB,
                    "content_type": "image",
                }
            ]
        }
    )
    return PerformanceService(service)


def metric(value: float, as_of: str | None, cadence: str = "realtime") -> dict[str, Any]:
    return {"value": value, "as_of": as_of, "cadence": cadence}


def batch(observed_at: str = "2026-01-12T04:00:00+00:00", **changes: Any) -> SnapshotBatch:
    result = {
        "owner_id": "owner",
        "observed_at": observed_at,
        "source": "creator_export",
        "identity_basis": "manual_import",
        "source_url": SOURCE,
        "posts": [
            {
                "note_id": "note",
                "title": "算法日记",
                "published_at": PUB,
                "content_type": "image",
                "visibility": "public",
                "metrics": {
                    "views": metric(20, observed_at),
                    "impressions": metric(100, "2026-01-11T15:59:59+00:00", "daily"),
                    "avg_watch_seconds": metric(28, None, "daily"),
                    "follows": metric(10, observed_at),
                    "collects": metric(6, observed_at),
                },
            }
        ],
        **changes,
    }
    return SnapshotBatch.model_validate(result)


def bind(subject: PerformanceService) -> None:
    subject.settings(
        SettingsInput(dashboard_display_name="合成账号", dashboard_account_number="123")
    )


def test_profile_counts_merge_posts_and_respect_topic_edits(subject: PerformanceService) -> None:
    subject.service.ingest({"posts": [
        {"note_id": "home", "creator_id": "owner", "title": "论文评测"},
        {"note_id": "other", "creator_id": "peer", "title": "其他作者"},
    ]})
    snapshot = batch()
    extra = snapshot.posts[0].model_copy(update={"note_id": "dashboard", "title": "论文方法"})
    subject.ingest(snapshot.model_copy(update={"posts": [*snapshot.posts, extra]}))
    counts = subject.set_topic("note", "职场日记")["publication_counts"]
    assert counts == {"total": 3, "topics": [
        {"topic": "技术方法与实践", "count": 2}, {"topic": "职场日记", "count": 1},
    ]}
    subject.service.setup({"creator_id": "new"})
    assert subject.report()["publication_counts"] == {"total": 0, "topics": []}


def test_binding_and_account_isolation(subject: PerformanceService) -> None:
    assert subject.sync_status()["status"] == "needs_binding"
    assert not subject.sync_status()["due"]
    subject.settings(SettingsInput(dashboard_display_name="合成账号"))
    assert not subject.sync_status()["binding_confirmed"]
    bind(subject)
    assert subject.sync_status()["due"]
    wrong = batch(
        source="creator_dashboard",
        identity_basis="confirmed_display_name",
        dashboard_display_name="合成账号",
        dashboard_account_number="999",
    )
    with pytest.raises(ValueError, match="绑定账号不同"):
        subject.ingest(wrong)
    right = wrong.model_copy(update={"dashboard_account_number": "123"})
    assert subject.ingest(right)["accepted"] == 1
    subject.service.setup({"creator_id": "other"})
    assert subject.report()["posts"] == []
    with pytest.raises(ValueError, match="账号已经切换"):
        subject.ingest(right)
    with pytest.raises(ValueError, match="账号已经切换"):
        subject.sync_result(SyncResult(owner_id="owner", status="ok"))


def test_append_only_observations_and_replay_idempotence(subject: PerformanceService) -> None:
    one = batch()
    subject.ingest(one)
    subject.ingest(one)
    assert subject.report()["posts"][0]["snapshot_count"] == 1
    conflict = one.model_copy(deep=True)
    conflict.posts[0].metrics["views"].value = 99
    result = subject.ingest(conflict)
    assert result["accepted"] == 0 and len(result["rejected"]) == 1
    earlier = batch("2026-01-11T20:00:00+00:00")
    subject.ingest(earlier)
    report = subject.report()
    assert report["posts"][0]["snapshot_count"] == 2
    assert report["account"]["snapshot_days"] == 1  # both Jan12 locally
    assert report["posts"][0]["metrics"]["views"]["value"] == 20


def test_comparison_report_uses_persisted_evidence_and_current_manual_topic(
    subject: PerformanceService,
) -> None:
    first = batch("2026-01-11T15:59:59+00:00")
    first.posts[0].metrics["views"].value = 10
    subject.ingest(first)
    subject.ingest(batch())
    subject.set_topic("note", "人工确认的工作日记")
    report = subject.report()
    comparison = report["comparison"]
    assert comparison["account"]["post_count"] == 1
    assert comparison["account"]["observation_days"] == 2
    assert comparison["account"]["totals"]["views"]["value"] == 20
    assert comparison["account"]["totals"]["follows"]["value"] == 10
    changes = comparison["account"]["change"]["metrics"]
    assert changes["views"]["delta"] == 10
    assert changes["impressions"]["delta"] is None  # same cutoff, not another data period
    assert "avg_watch_seconds" not in comparison["account"]["totals"]
    assert comparison["topics"][0]["topic"] == "人工确认的工作日记"
    assert comparison["posts"][0]["milestones"] == report["posts"][0]["milestones"]
    subject.service.setup({"creator_id": "other"})
    assert subject.report()["comparison"]["account"]["post_count"] == 0


def test_unique_title_and_minute_match_preserves_seconds_and_known_format(
    subject: PerformanceService,
) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0].update(note_id=None, content_type="unknown", visibility="private")
    raw["posts"][0]["published_at"] = "2026-01-01T23:59:00+08:00"
    assert subject.ingest(SnapshotBatch.model_validate(raw))["accepted"] == 1
    post = subject.report()["posts"][0]
    assert post["note_id"] == "note" and post["content_type"] == "image"
    next_raw = batch("2026-01-12T04:01:00+00:00").model_dump(mode="json")
    next_raw["posts"][0].update(content_type="unknown", visibility="unknown")
    subject.ingest(SnapshotBatch.model_validate(next_raw))
    assert subject.report()["posts"][0]["visibility"] == "private"
    assert subject.report()["topics"] == []
    assert subject.report()["advice"] == []


def test_missing_or_ambiguous_identity_rejects_only_affected_rows(
    subject: PerformanceService,
) -> None:
    subject.service.ingest(
        {
            "posts": [
                {
                    "note_id": "duplicate",
                    "creator_id": "owner",
                    "title": "算法日记",
                    "published_at": PUB,
                }
            ]
        }
    )
    raw = batch().model_dump(mode="json")
    raw["posts"].append({**raw["posts"][0], "note_id": None})
    result = subject.ingest(SnapshotBatch.model_validate(raw))
    assert result["accepted"] == 1
    assert len(result["rejected"]) == 1
    assert not result["complete"]
    subject.service.ingest({"posts": [{"note_id": "foreign", "creator_id": "peer"}]})
    raw["posts"] = [{**raw["posts"][0], "note_id": "foreign"}]
    assert subject.ingest(SnapshotBatch.model_validate(raw))["accepted"] == 0


def test_new_dashboard_note_id_can_be_recorded_without_public_card(
    subject: PerformanceService,
) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0]["note_id"] = "brand_new"
    result = subject.ingest(SnapshotBatch.model_validate(raw))
    assert result["accepted"] == 1
    assert subject.report()["posts"][0]["note_id"] == "brand_new"


def test_milestones_use_metric_cutoff_not_capture_date_and_keep_unknown_missing(
    subject: PerformanceService,
) -> None:
    pub = datetime.fromisoformat(PUB)
    observations = [(24, 10), (25, 11), (72, 20), (168, 30)]
    for hours, views in observations:
        cutoff = (pub + timedelta(hours=hours)).isoformat()
        raw = batch().model_dump(mode="json")
        raw["observed_at"] = (pub + timedelta(hours=hours + 20)).isoformat()
        raw["posts"][0]["metrics"] = {
            "views": metric(views, cutoff),
            "avg_watch_seconds": metric(6, None, "daily"),
        }
        subject.ingest(SnapshotBatch.model_validate(raw))
    milestones = subject.report()["posts"][0]["milestones"]
    assert [milestones[str(d)]["metrics"]["views"]["value"] for d in (1, 3, 7)] == [10, 20, 30]
    assert milestones["1"]["metrics"]["views"]["age_hours"] == 24
    assert milestones["1"]["status"] == "partial"
    assert "avg_watch_seconds" in milestones["1"]["missing_metrics"]


@pytest.mark.parametrize(
    "age,expected", [(23.999, "missing"), (24, "available"), (47.999, "available"), (48, "missing")]
)
def test_d1_exact_boundary(subject: PerformanceService, age: float, expected: str) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0]["metrics"] = {
        "views": metric(4, (datetime.fromisoformat(PUB) + timedelta(hours=age)).isoformat())
    }
    subject.ingest(SnapshotBatch.model_validate(raw))
    assert subject.report()["posts"][0]["milestones"]["1"]["status"] == expected


def test_future_milestones_pending_old_missing_not_backfilled(subject: PerformanceService) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0].update(note_id="recent", published_at=(NOW - timedelta(hours=2)).isoformat())
    raw["posts"][0]["metrics"] = {"views": metric(4, NOW.isoformat())}
    subject.ingest(SnapshotBatch.model_validate(raw))
    assert subject.report()["posts"][0]["milestones"]["1"]["status"] == "pending"
    subject.ingest(batch())
    old = next(p for p in subject.report()["posts"] if p["note_id"] == "note")
    assert old["milestones"]["1"]["status"] == "missing"


def test_model_validation_keeps_zero_distinct_from_missing_and_rejects_invalid_time(
    subject: PerformanceService,
) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0]["metrics"] = {"views": metric(0, NOW.isoformat())}
    subject.ingest(SnapshotBatch.model_validate(raw))
    result = subject.report()
    assert result["account"]["post_totals"]["views"]["value"] == 0
    assert "collects" not in result["account"]["post_totals"]
    for bad in [metric(float("nan"), None), metric(-1, None), metric(0.5, None)]:
        raw["posts"][0]["metrics"] = {"views": bad}
        with pytest.raises(ValidationError):
            SnapshotBatch.model_validate(raw)
    raw["posts"][0]["metrics"] = {"views": metric(1, "2026-01-13T00:00:00Z")}
    with pytest.raises(ValidationError):
        SnapshotBatch.model_validate(raw)
    raw["posts"][0]["metrics"] = {"views": metric(1, "2026-01-11T00:00:00")}
    with pytest.raises(ValidationError):
        SnapshotBatch.model_validate(raw)


def test_topic_overrides_partition_formats_and_do_not_invent_account_mean(
    subject: PerformanceService,
) -> None:
    subject.ingest(batch())
    raw = batch().model_dump(mode="json")
    raw["posts"][0].update(note_id="video", content_type="video")
    subject.ingest(SnapshotBatch.model_validate(raw))
    report = subject.report()
    assert len(report["topics"]) == 2
    assert report["account"]["overall_avg_watch_seconds"] is None
    assert "follows" not in report["account"]["post_totals"]
    assert "cover_ctr" not in report["account"]["post_totals"]
    subject.set_topic("note", "我的主题", "owner")
    assert (
        next(p for p in subject.report()["posts"] if p["note_id"] == "note")["topic_source"]
        == "manual"
    )
    with pytest.raises(ValueError):
        subject.set_topic("foreign", "other", "owner")


def test_official_account_windows_remain_separate_and_do_not_add_rolling_periods(
    subject: PerformanceService,
) -> None:
    for stamp, start, end, net in [
        ("2026-01-11T04:00:00Z", "2026-01-04", "2026-01-10", -2),
        ("2026-01-12T04:00:00Z", "2026-01-05", "2026-01-11", 1),
    ]:
        raw = batch(stamp, posts=[]).model_dump(mode="json")
        raw["posts"] = []
        raw["account"] = {
            "period_start": start,
            "period_end": end,
            "metrics": {"net_followers": metric(net, None, "daily")},
        }
        subject.ingest(SnapshotBatch.model_validate(raw))
    account = subject.report()["account"]
    assert len(account["official_history"]) == 2
    assert account["official_metrics"]["metrics"]["net_followers"]["value"] == 1
    assert account["post_totals"] == {}


def test_daily_success_requires_nonempty_complete_receipt(subject: PerformanceService) -> None:
    bind(subject)
    with pytest.raises(ValueError, match="尚无有效"):
        subject.sync_result(SyncResult(owner_id="owner", status="ok"))
    raw = batch().model_dump(mode="json")
    raw["coverage"] = {"complete": False, "pages": 1, "collected_posts": 1, "expected_posts": 2}
    subject.ingest(SnapshotBatch.model_validate(raw))
    partial = subject.sync_result(SyncResult(owner_id="owner", status="ok"))
    assert partial["status"] == "partial" and partial["last_success_at"] is None
    subject.ingest(batch("2026-01-12T04:01:00Z"))
    success = subject.sync_result(SyncResult(owner_id="owner", status="ok"))
    assert success["status"] == "ok" and not success["due"]
    restarted = PerformanceService(subject.service)
    assert not restarted.sync_status()["due"]


def test_retry_limits_persist_and_rate_limit_cannot_be_bypassed(
    subject: PerformanceService,
) -> None:
    bind(subject)
    for _ in range(3):
        subject.sync_result(SyncResult(owner_id="owner", status="failed", error="timeout"))
    assert subject.sync_status()["attempts_today"] == 3
    assert not PerformanceService(subject.service).sync_status()["due"]
    with pytest.raises(ValueError, match="已尝试3次"):
        subject.request_sync("owner")


def test_rate_limit_requires_cooldown(subject: PerformanceService) -> None:
    bind(subject)
    subject.sync_result(SyncResult(owner_id="owner", status="rate_limited"))
    with pytest.raises(ValueError, match="冷却"):
        subject.request_sync()


def test_d7_benchmark_has_traceable_actions(subject: PerformanceService) -> None:
    raw = batch().model_dump(mode="json")
    cutoff = (datetime.fromisoformat(PUB) + timedelta(days=7)).isoformat()
    raw["posts"] = [
        {
            "note_id": str(i),
            "title": "算法日记",
            "published_at": PUB,
            "content_type": "image",
            "metrics": {"cover_ctr": metric(rate, cutoff)},
        }
        for i, rate in enumerate([0.02, 0.10, 0.12, 0.14])
    ]
    subject.ingest(SnapshotBatch.model_validate(raw))
    post = next(p for p in subject.report()["posts"] if p["note_id"] == "0")
    advice = post["advice"][0]
    assert advice["benchmark"]["median"] == 0.12
    assert len(advice["evidence"]) == 4
    assert advice["action"] and advice["validation"]


def test_routes_reject_invalid_inputs_and_preserve_api_shape(subject: PerformanceService) -> None:
    app = FastAPI()
    app.include_router(create_performance_router(subject.service))
    client = TestClient(app)
    assert client.get("/api/creator/performance").json()["owner_id"] == "owner"
    assert client.post("/api/creator/performance-snapshots", json={}).status_code == 422
    assert (
        client.post(
            "/api/creator/performance-snapshots", json=batch().model_dump(mode="json")
        ).json()["accepted"]
        == 1
    )
    assert (
        client.post(
            "/api/creator/performance-topic",
            json={"owner_id": "other", "note_id": "note", "topic": "x"},
        ).status_code
        == 422
    )
    assert (
        client.post("/api/creator/performance-settings", json={"enabled": False}).status_code == 200
    )


@pytest.mark.parametrize("switch_at", ["report", "sync_status"])
def test_report_keeps_one_account_snapshot_during_concurrent_switch(
    subject: PerformanceService, monkeypatch: pytest.MonkeyPatch, switch_at: str,
) -> None:
    original = getattr(PerformanceService, switch_at)

    def switch_then_return(instance: PerformanceService, *args: Any) -> dict[str, Any]:
        before = original(instance, *args) if switch_at == "report" else None
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(instance.service.setup, {"creator_id": "other"}).result(timeout=5)
        return before if before is not None else original(instance)

    monkeypatch.setattr(PerformanceService, switch_at, switch_then_return)
    app = FastAPI()
    app.include_router(create_performance_router(subject.service))
    with TestClient(app) as client:
        response = client.get("/api/creator/performance")
    assert response.status_code == 200
    data = response.json()
    assert data["owner_id"] == data["sync"]["owner_id"] == "owner"
    assert data["peer_comparison"]["owner_id"] == "owner"
    current = subject.service.owner()
    assert current is not None and current["creator_id"] == "other"


def test_partial_receipt_explains_bounded_coverage_and_rejections(
    subject: PerformanceService,
) -> None:
    bind(subject)
    raw = batch().model_dump(mode="json")
    raw["posts"].append({**raw["posts"][0], "note_id": None, "title": "未匹配作品"})
    raw["coverage"] = {
        "complete": False,
        "pages": 1,
        "collected_posts": 2,
        "expected_posts": 20,
        "errors": ["account_window_unavailable", "x" * 900],
    }
    result = subject.ingest(SnapshotBatch.model_validate(raw))
    assert result["accepted"] == 1
    details = subject.sync_status()["last_coverage"]
    assert details["accepted"] == 1 and details["rejected_count"] == 1
    assert details["expected_posts"] == 20 and details["collected_posts"] == 2
    assert len(details["errors"][1]) == 250
    assert details["rejected"][0]["title"] == "未匹配作品"
    status = subject.sync_result(SyncResult(owner_id="owner", status="ok"))
    assert status["status"] == "partial"
    assert "account_window_unavailable" in status["error"]
    assert "未唯一匹配" in status["error"]
    assert len(status["error"]) <= 1000
    assert PerformanceService(subject.service).sync_status()["last_coverage"] == details


def test_old_outbox_does_not_replace_latest_coverage(subject: PerformanceService) -> None:
    bind(subject)
    latest = batch().model_dump(mode="json")
    latest["coverage"] = {"complete": True, "pages": 1, "collected_posts": 1}
    subject.ingest(SnapshotBatch.model_validate(latest))
    expected = subject.sync_status()["last_coverage"]
    old = batch("2026-01-11T20:00:00+00:00").model_dump(mode="json")
    old["coverage"] = {
        "complete": False,
        "pages": 1,
        "collected_posts": 1,
        "errors": ["old_page_error"],
    }
    subject.ingest(SnapshotBatch.model_validate(old))
    assert subject.sync_status()["last_coverage"] == expected
    assert subject.sync_result(SyncResult(owner_id="owner", status="ok"))["status"] == "ok"


def test_manual_diary_topic_overrides_technical_title_for_advice(
    subject: PerformanceService,
) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0]["title"] = "20260101技术方法实践"
    subject.ingest(SnapshotBatch.model_validate(raw))
    subject.set_topic("note", "工作日记与职业感受", "owner")
    advice = subject.report()["posts"][0]["advice"]
    assert advice[0]["title"] == "延续这篇里的真实事件与个人选择"
    assert "感受是否改变" in advice[0]["action"]
    assert "操作步骤" not in advice[0]["action"]
    title_advice = next(a for a in advice if a["title"] == "给标题补一个具体看点")
    assert "真实事件" in title_advice["action"]
    assert advice[0]["evidence"][0]["metrics"]["collects"] == 6


def test_technical_rule_topic_keeps_method_advice_without_calling_it_a_diary(
    subject: PerformanceService,
) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0]["title"] = "20260101技术方法实践"
    subject.ingest(SnapshotBatch.model_validate(raw))
    advice = subject.report()["posts"][0]["advice"]
    assert advice[0]["title"] == "围绕这篇补一篇可操作的实践稿"
    assert "待验证计划" in advice[0]["action"]
    title_advice = next(a for a in advice if a["title"] == "给标题补一个具体看点")
    assert "方法的适用场景" in title_advice["action"]
    assert "日记" not in title_advice["action"]
    assert "复现提问" in advice[0]["validation"]


def test_life_and_unrecognized_manual_topics_have_distinct_neutral_extensions(
    subject: PerformanceService,
) -> None:
    subject.ingest(batch())
    subject.set_topic("note", "生活随笔", "owner")
    life = subject.report()["posts"][0]["advice"][0]
    assert "生活场景" in life["title"]
    assert "新感受" in life["action"]
    assert "不必强行提炼教程" in life["action"]
    subject.set_topic("note", "我的观察专栏", "owner")
    custom = subject.report()["posts"][0]["advice"][0]
    assert custom["title"] == "沿着你确认的主题延展一篇"
    assert "不预设它是教程或日记" in custom["action"]
    assert custom["evidence"] and custom["validation"]


def test_report_integrates_conversion_without_using_account_net_followers(
    subject: PerformanceService,
) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"][0]["metrics"]["follows"]["as_of"] = raw["posts"][0]["metrics"]["impressions"][
        "as_of"
    ]
    raw["account"] = {
        "period_start": "2026-01-05",
        "period_end": "2026-01-11",
        "metrics": {"net_followers": metric(999, None, "daily")},
    }
    subject.ingest(SnapshotBatch.model_validate(raw))
    report = subject.report()
    assert report["posts"][0]["conversion"]["current"]["per_1000"] == 100
    assert report["posts"][0]["conversion"]["current"]["attributed_follows"] == 10
    assert report["conversion"]["topics"][0]["weighted_per_1000"] == 100
    assert report["conversion"]["strata"][0]["candidate_topics"] == []


def test_advice_only_targets_two_recent_dated_public_posts(subject: PerformanceService) -> None:
    raw = batch().model_dump(mode="json")
    raw["posts"] = [
        {"note_id": str(i), "title": "算法日记", "published_at": published,
         "visibility": visibility, "metrics": {"collects": metric(100 - i, None)}}
        for i, (published, visibility) in enumerate([
            ("2026-01-02T00:00:00Z", "public"),
            ("2026-01-03T00:00:00Z", "public"),
            ("2026-01-03T09:00:00+08:00", "public"),
            (None, "public"),
            ("2026-01-04T00:00:00Z", "private"),
        ])
    ]
    subject.ingest(SnapshotBatch.model_validate(raw))
    report = subject.report()
    assert {p["note_id"] for p in report["posts"] if p["advice"]} == {"1", "2"}
    assert len(report["advice"]) <= 6


def test_period_api_filters_publications_and_rejects_incomplete_intervals(
    subject: PerformanceService,
) -> None:
    subject.ingest(batch())
    app = FastAPI()
    app.include_router(create_performance_router(subject.service))
    with TestClient(app) as client:
        partial = client.get('/api/creator/performance?period_start=2026-01-01')
        assert partial.status_code == 422
        reversed_dates = client.get(
            '/api/creator/performance?period_start=2026-01-02&period_end=2026-01-01')
        assert reversed_dates.status_code == 422
        response = client.get(
            '/api/creator/performance?period_start=2026-01-01&period_end=2026-01-01')
        assert response.status_code == 200
        data = response.json()
        assert data['period_analysis']['publications']['post_count'] == 1
        assert data['period_analysis']['account']['status'] == 'missing'
        assert data['peer_comparison']['owner_id'] == 'owner'
        assert data['peer_comparison']['period'] is None
        assert data['peer_comparison']['recent_count'] == 5
        empty = client.get(
            '/api/creator/performance?period_start=2026-01-02&period_end=2026-01-02').json()
        assert empty['period_analysis']['publications']['post_count'] == 0
        assert len(empty['posts']) == 1  # The full evidence store remains available.
