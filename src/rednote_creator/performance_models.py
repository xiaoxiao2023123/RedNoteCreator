"""Evidence contracts for private creator-dashboard observations."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

POST_METRICS = frozenset(
    {
        "views",
        "likes",
        "comments",
        "collects",
        "follows",
        "shares",
        "impressions",
        "cover_ctr",
        "avg_watch_seconds",
    }
)
ACCOUNT_METRICS = frozenset(
    {
        "views",
        "impressions",
        "profile_visits",
        "new_followers",
        "unfollows",
        "net_followers",
        "likes",
        "comments",
        "collects",
        "shares",
        "followers",
    }
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


def aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("时间必须包含时区")
    return value


def dashboard_url(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or url.hostname != "creator.xiaohongshu.com"
        or url.username
        or url.password
        or url.port not in (None, 443)
        or url.query
        or url.fragment
    ):
        raise ValueError("仅接受不含凭据或查询参数的小红书创作后台来源")
    return value


class Metric(Input):
    value: float = Field(ge=-(10**12), le=10**12)
    as_of: datetime | None = None
    cadence: Literal["realtime", "daily", "unknown"] = "unknown"
    _aware = field_validator("as_of")(aware)


def check_metrics(metrics: dict[str, Metric], allowed: frozenset[str]) -> None:
    if not metrics or not set(metrics) <= allowed:
        raise ValueError("指标名称未知或指标为空")
    for key, metric in metrics.items():
        if key != "net_followers" and metric.value < 0:
            raise ValueError("累计指标不可为负")
        if key == "cover_ctr" and metric.value > 1:
            raise ValueError("封面点击率请使用0到1之间的小数")
        if key not in {"cover_ctr", "avg_watch_seconds"} and not metric.value.is_integer():
            raise ValueError("次数指标必须是整数")


class PostObservation(Input):
    note_id: str | None = Field(default=None, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    title: str = Field(max_length=1000)
    published_at: datetime | None = None
    content_type: Literal["image", "video", "text", "unknown"] = "unknown"
    visibility: Literal["public", "private", "unknown"] = "unknown"
    metrics: dict[str, Metric]
    _aware = field_validator("published_at")(aware)

    @model_validator(mode="after")
    def valid_metrics(self) -> PostObservation:
        check_metrics(self.metrics, POST_METRICS)
        return self


class AccountObservation(Input):
    period_start: date
    period_end: date
    metrics: dict[str, Metric]
    source_url: str = "https://creator.xiaohongshu.com/new/home"
    _source = field_validator("source_url")(dashboard_url)

    @model_validator(mode="after")
    def valid_window(self) -> AccountObservation:
        if self.period_end < self.period_start:
            raise ValueError("账号统计结束日期早于开始日期")
        check_metrics(self.metrics, ACCOUNT_METRICS)
        return self


class Coverage(Input):
    complete: bool = True
    pages: int = Field(default=1, ge=0, le=1000)
    expected_posts: int | None = Field(default=None, ge=0, le=100000)
    collected_posts: int = Field(default=0, ge=0, le=100000)
    errors: list[str] = Field(default_factory=list, max_length=100)


class SnapshotBatch(Input):
    owner_id: str = Field(min_length=1, max_length=100)
    observed_at: datetime
    source_url: str = "https://creator.xiaohongshu.com/statistics/data-analysis"
    source: Literal["creator_dashboard", "creator_export"] = "creator_dashboard"
    identity_basis: Literal["confirmed_display_name", "manual_import"] = "confirmed_display_name"
    dashboard_display_name: str = Field(default="", max_length=200)
    dashboard_account_number: str = Field(default="", max_length=100, pattern=r"^[a-zA-Z0-9_-]*$")
    posts: list[PostObservation] = Field(default_factory=list, max_length=1000)
    account: AccountObservation | None = None
    coverage: Coverage | None = None
    _aware = field_validator("observed_at")(aware)
    _source = field_validator("source_url")(dashboard_url)

    @model_validator(mode="after")
    def time_order(self) -> SnapshotBatch:
        for post in self.posts:
            if post.published_at and post.published_at > self.observed_at:
                raise ValueError("不能采集尚未发布的作品")
            for metric in post.metrics.values():
                if metric.as_of and metric.as_of > self.observed_at:
                    raise ValueError("数据截止时间不能晚于采集时间")
        if self.account:
            observed_date = self.observed_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
            if self.account.period_end > observed_date:
                raise ValueError("账号统计窗口不能在采集日期之后")
            for metric in self.account.metrics.values():
                if metric.as_of and metric.as_of > self.observed_at:
                    raise ValueError("账号数据截止时间不能晚于采集时间")
        return self


class SettingsInput(Input):
    owner_id: str | None = None
    enabled: bool | None = None
    dashboard_display_name: str | None = Field(default=None, max_length=200)
    dashboard_account_number: str | None = Field(
        default=None, max_length=100, pattern=r"^[a-zA-Z0-9_-]*$"
    )


class OwnerInput(Input):
    owner_id: str | None = None


class TopicInput(OwnerInput):
    note_id: str = Field(min_length=1, max_length=100)
    topic: str = Field(min_length=1, max_length=80)


class SyncResult(Input):
    owner_id: str
    status: Literal["ok", "failed", "login_required", "rate_limited"]
    error: str = Field(default="", max_length=1000)
