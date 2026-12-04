from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from rednote_creator import peer_comparison
from rednote_creator import service as service_module
from rednote_creator.database import Database
from rednote_creator.peer_comparison import build_peer_comparison
from rednote_creator.research import PROMPT_VERSION
from rednote_creator.service import CreatorService


@pytest.fixture
def creator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CreatorService:
    db = Database(tmp_path / "test.sqlite")
    db.initialize()
    service = CreatorService(db)
    service.setup({"creator_id": "owner"})
    monkeypatch.setattr(peer_comparison, "current_time",
                        lambda: datetime(2025, 2, 1, tzinfo=UTC))
    return service


def post(note: str, author: str = "owner", **values: Any) -> dict[str, Any]:
    return {"note_id": note, "creator_id": author, "title": note,
            "content_type": "image", "published_at": "2025-01-25T00:00:00Z", **values}


def report(service: CreatorService, relations: dict[str, str], *, owner: str = "owner",
           version: str = PROMPT_VERSION) -> None:
    service.db.conn.execute("CREATE TABLE IF NOT EXISTS research_jobs "
                            "(owner_id TEXT,status TEXT,data_json TEXT)")
    service.db.conn.execute("INSERT INTO research_jobs VALUES(?,?,?)", (
        owner, "complete", json.dumps({"report": {"prompt_version": version, "peers": [
            {"creator_id": key, "relation": value, "selection_reason": "合成正文依据"}
            for key, value in relations.items()]}})))
    service.db.conn.commit()


def observe(service: CreatorService, monkeypatch: pytest.MonkeyPatch,
            when: str, posts: list[dict[str, Any]]) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return datetime.fromisoformat(when)
    monkeypatch.setattr(service_module, "datetime", Clock)
    service.ingest({"posts": posts})


def test_only_latest_current_owner_report_confirms_comparable_peers(
    creator: CreatorService,
) -> None:
    creator.ingest({"posts": [post("a"), post("b", "similar"), post("c", "reference"),
                               post("d", "brand"), post("e", "unread")]})
    report(creator, {"brand": "same_position"})
    report(creator, {"similar": "same_position", "reference": "writing_reference",
                     "brand": "not_comparable"})
    report(creator, {"brand": "same_position"}, owner="other")
    report(creator, {"brand": "same_position"}, version="legacy")
    result = build_peer_comparison(creator)
    assert [p["creator_id"] for p in result["confirmed"]] == ["similar"]
    assert [p["creator_id"] for p in result["writing_references"]] == ["reference"]
    assert [p["creator_id"] for p in result["excluded"]] == ["brand"]
    assert [p["creator_id"] for p in result["pending"]] == ["unread"]


def test_same_topic_without_body_confirmation_is_pending(creator: CreatorService) -> None:
    creator.ingest({"posts": [post("a", title="AI日记"), post("b", "peer", title="AI日记")]})
    result = build_peer_comparison(creator)
    assert result["status"] == "needs_verification"
    assert result["confirmed"] == []
    assert result["pending"][0]["creator_id"] == "peer"


def test_summary_retains_unknown_zero_and_matches_format_and_period(
    creator: CreatorService,
) -> None:
    creator.ingest({"posts": [post("a", like_count=0), post("a2", like_count=10),
                               post("missing"), post("b", "peer", like_count=4),
                               post("video", "peer", content_type="video", like_count=999),
                               post("old", "peer", published_at="2024-12-01T00:00:00Z"),
                               post("undated", "peer", published_at=None)]})
    report(creator, {"peer": "same_position"})
    strata = build_peer_comparison(creator)["confirmed"][0]["strata"]
    assert len(strata) == 1
    assert strata[0]["own"]["posts"] == 3
    assert strata[0]["own"]["metrics"]["likes"] == {"known_posts": 2, "total": 10, "median": 5}
    assert strata[0]["own"]["metrics"]["collects"]["total"] is None
    assert strata[0]["peer"]["posts"] == 1
    assert strata[0]["peer"]["metrics"]["likes"]["median"] == 4


def test_changes_use_two_actual_frames_fixed_intersection_and_do_not_fill_unknown(
    creator: CreatorService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    observe(creator, monkeypatch, "2025-01-26T00:00:00+00:00", [
        post("a", like_count=1), post("b", "peer", like_count=10, collect_count=2),
        post("removed", "peer", like_count=100)])
    observe(creator, monkeypatch, "2025-01-27T00:00:00+00:00", [
        post("a", like_count=0), post("b", "peer", like_count=15, collect_count=None),
        post("new", "peer", like_count=500)])
    report(creator, {"peer": "same_position"})
    data = build_peer_comparison(creator)["confirmed"][0]["strata"][0]
    change = data["peer_change"]
    assert change["status"] == "available"
    assert change["metrics"]["likes"]["posts"] == 1
    assert change["metrics"]["likes"]["total_delta"] == 5
    assert change["metrics"]["likes"]["median_delta"] == 5
    assert not change["mixed_intervals"]
    assert change["metrics"]["collects"]["total_delta"] is None
    assert data["own_change"]["metrics"]["likes"]["total_delta"] == -1
    rows = creator.db.conn.execute("SELECT metrics_json FROM creator_public_snapshots "
                                   "WHERE note_id='b' ORDER BY observed_at").fetchall()
    assert json.loads(rows[1][0]) == {"likes": 15}


def test_legacy_posts_are_baselines_not_manufactured_history(creator: CreatorService) -> None:
    with creator.db.conn:
        for item in [post("a", like_count=0), post("b", "peer", like_count=1)]:
            creator.db.conn.execute("INSERT INTO creator_posts VALUES(?,?,?)",
                                    (item["note_id"], item["creator_id"], json.dumps(item)))
    report(creator, {"peer": "same_position"})
    data = build_peer_comparison(creator)["confirmed"][0]["strata"][0]
    assert data["own"]["metrics"]["likes"]["total"] == 0
    assert data["peer_change"]["status"] == "unknown"
    count = creator.db.conn.execute("SELECT count(*) FROM creator_public_snapshots").fetchone()[0]
    assert count == 0


def test_repeated_single_timestamp_and_other_workspace_cannot_make_growth(
    creator: CreatorService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = "2025-01-26T00:00:00+00:00"
    observe(creator, monkeypatch, first, [post("a"), post("b", "peer", like_count=1)])
    observe(creator, monkeypatch, first, [post("b", "peer", like_count=2)])
    creator.setup({"creator_id": "another"})
    observe(creator, monkeypatch, "2025-01-27T00:00:00+00:00", [post("b", "peer", like_count=9)])
    creator.setup({"creator_id": "owner"})
    report(creator, {"peer": "same_position"})
    change = build_peer_comparison(creator)["confirmed"][0]["strata"][0]["peer_change"]
    assert change["status"] == "unknown"


def test_observations_rollback_with_bad_batch(creator: CreatorService) -> None:
    creator.ingest({"posts": [post("a")]})
    with pytest.raises(ValueError):
        creator.ingest({"posts": [post("fresh", like_count=2), post("a", "imposter")]})
    count = creator.db.conn.execute("SELECT count(*) FROM creator_public_snapshots").fetchone()[0]
    assert count == 0


def test_history_retention_is_bounded(
    creator: CreatorService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(peer_comparison, "MAX_HISTORY", 2)
    observe(creator, monkeypatch, "2024-01-01T00:00:00+00:00", [post("old", like_count=1)])
    observe(creator, monkeypatch, "2025-01-25T00:00:00+00:00", [
        post("a", like_count=1), post("b", like_count=2), post("c", like_count=3)])
    rows = creator.db.conn.execute("SELECT note_id FROM creator_public_snapshots").fetchall()
    assert len(rows) == 2
    assert "old" not in [row[0] for row in rows]


def test_individual_detail_observations_use_each_posts_real_endpoints(
    creator: CreatorService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    creator.ingest({"posts": [post("own")]})
    observations = [
        ("2025-01-26T00:00:00+00:00", "a", 1),
        ("2025-01-27T00:00:00+00:00", "b", 2),
        ("2025-01-28T00:00:00+00:00", "a", 4),
        ("2025-01-29T00:00:00+00:00", "b", 7),
    ]
    for when, note, likes in observations:
        observe(creator, monkeypatch, when, [post(note, "peer", like_count=likes)])
    observe(creator, monkeypatch, "2025-01-30T00:00:00+00:00",
            [post("only-once", "peer", like_count=500)])
    report(creator, {"peer": "same_position"})
    data = build_peer_comparison(creator)
    change = data["confirmed"][0]["strata"][0]["peer_change"]
    metric = change["metrics"]["likes"]
    assert change["status"] == "available" and change["mixed_intervals"]
    assert metric["posts"] == 2 and metric["total_delta"] == 8 and metric["median_delta"] == 4
    assert metric["mixed_intervals"]
    assert change["from_observed_at"] == observations[0][0]
    assert change["to_observed_at"] == observations[3][0]
    assert metric["intervals"] == [
        {"note_id": "a", "title": "a", "from_observed_at": observations[0][0],
         "to_observed_at": observations[2][0]},
        {"note_id": "b", "title": "b", "from_observed_at": observations[1][0],
         "to_observed_at": observations[3][0]},
    ]


def test_explicit_owner_stays_fixed_after_workspace_switch(creator: CreatorService) -> None:
    creator.ingest({"posts": [post("a", like_count=1), post("b", "peer", like_count=3),
                               post("other-note", "another", like_count=999)]})
    report(creator, {"peer": "same_position"})
    creator.setup({"creator_id": "another"})
    report(creator, {"peer": "not_comparable"}, owner="another")
    fixed = build_peer_comparison(creator, owner_id="owner")
    assert fixed["owner_id"] == "owner"
    assert fixed["confirmed"][0]["strata"][0]["own"]["metrics"]["likes"]["total"] == 1
    current = build_peer_comparison(creator)
    assert current["owner_id"] == "another"
    assert not current["confirmed"] and current["excluded"][0]["creator_id"] == "peer"
    empty = build_peer_comparison(creator, owner_id="")
    assert empty["status"] == "no_owner" and empty["owner_id"] is None
    assert not empty["confirmed"] and not empty["pending"]


def test_selected_publication_period_reports_public_account_totals_and_posting_counts(
    creator: CreatorService,
) -> None:
    from datetime import date

    creator.ingest({"posts": [
        post("own-now", like_count=3, published_at="2025-01-25T00:00:00Z"),
        post("own-before", like_count=100, published_at="2025-01-24T00:00:00Z"),
        post("peer-now", "peer", like_count=0, published_at="2025-01-25T00:00:00Z"),
        post("peer-unknown", "peer", like_count=999, published_at=None),
    ]})
    report(creator, {"peer": "same_position"})
    result = build_peer_comparison(creator, period_start=date(2025, 1, 25),
                                   period_end=date(2025, 1, 25))
    summary = result["confirmed"][0]["account"]
    assert summary["own"]["posts"] == 1 and summary["own"]["previous_posts"] == 1
    assert summary["own"]["metrics"]["likes"]["total"] == 3
    assert summary["peer"]["posts"] == 1 and summary["peer"]["previous_posts"] == 0
    assert summary["peer"]["metrics"]["likes"]["total"] == 0
    assert set(summary["peer"]["metrics"]) == {"likes", "collects", "comments"}
    assert "impressions" not in summary["peer"]["metrics"]
    assert "avg_watch_seconds" not in summary["peer"]["metrics"]
    assert summary["peer"]["first_published_at"] is not None


@pytest.mark.parametrize("size", [3, 5])
def test_recent_posts_are_counted_independently_across_publication_gaps(
    creator: CreatorService, size: int,
) -> None:
    creator.ingest({"posts": [
        post(f"{author}-{day}", author, published_at=f"2024-{month}-{day:02}T00:00:00Z")
        for author, month in (("owner", "12"), ("peer", "06")) for day in range(1, 7)
    ] + [post("unknown-date", "peer", published_at=None, like_count=999)]})
    result = build_peer_comparison(creator, recent_count=size, shortlist=[{
        "creator_id": "peer", "rank": 1, "reason": "已读两位正文", "display_name": "同行",
    }])
    card = result["confirmed"][0]
    assert result["period"] is None
    for side, author in (("own", "owner"), ("peer", "peer")):
        assert [p["note_id"] for p in card["sample_posts"][side]] == [
            f"{author}-{i}" for i in range(6, 6 - size, -1)
        ]
    assert card["account"]["peer"]["posts"] == size


def test_known_private_own_notes_never_enter_public_totals_counts_or_changes(
    creator: CreatorService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rednote_creator.performance import PerformanceService
    from rednote_creator.performance_models import SnapshotBatch

    for when, public_likes, hidden_likes in [
        ("2025-01-26T00:00:00+00:00", 1, 10), ("2025-01-27T00:00:00+00:00", 3, 99),
    ]:
        observe(creator, monkeypatch, when, [
            post("public", like_count=public_likes), post("hidden", like_count=hidden_likes),
            post("unknown", like_count=0), post("peer", "peer", like_count=1),
        ])
    report(creator, {"peer": "same_position"})
    # The public collector also works before dashboard tables have been initialized.
    assert build_peer_comparison(creator)["confirmed"][0]["account"]["own"]["posts"] == 3
    performance = PerformanceService(creator)

    def visibility(note: str, value: str, when: str) -> None:
        performance.ingest(SnapshotBatch.model_validate({
            "owner_id": "owner", "source": "creator_export", "identity_basis": "manual_import",
            "observed_at": when, "posts": [{
                "note_id": note, "title": note, "published_at": "2025-01-25T00:00:00Z",
                "visibility": value, "metrics": {"likes": {"value": 0}},
            }],
        }))

    visibility("hidden", "private", "2025-01-28T00:00:00+00:00")
    visibility("unknown", "unknown", "2025-01-28T00:00:00+00:00")
    with creator.db.conn:
        creator.db.conn.execute("INSERT INTO performance_snapshots VALUES(?,?,?,?,?)", (
            "another-owner", "public", "2025-01-29T00:00:00+00:00", "2025-01-29",
            json.dumps({"visibility": "private"}),
        ))
    peer = build_peer_comparison(creator)["confirmed"][0]
    assert peer["account"]["own"]["posts"] == 2
    assert peer["account"]["own"]["metrics"]["likes"]["total"] == 3
    assert peer["strata"][0]["own"]["posts"] == 2
    changes = peer["strata"][0]["own_change"]
    assert changes["metrics"]["likes"]["total_delta"] == 2
    assert {item["note_id"] for item in changes["intervals"]} == {"public", "unknown"}
    # A later explicit public observation supersedes the old private status.
    visibility("hidden", "public", "2025-01-30T00:00:00+00:00")
    assert build_peer_comparison(creator)["confirmed"][0]["account"]["own"]["posts"] == 3
