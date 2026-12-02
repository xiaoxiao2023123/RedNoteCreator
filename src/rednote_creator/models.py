"""Bounded, public-data inputs for the creator workspace."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PublicModel(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


def public_url(value: str) -> str:
    if not value:
        return value
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"www.xiaohongshu.com", "xiaohongshu.com"}
        or parsed.username
        or parsed.password
        or parsed.port not in {None, 443}
    ):
        raise ValueError("只接受 https://www.xiaohongshu.com 的公开链接")
    return value


class CreatorProfile(PublicModel):
    creator_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    display_name: str = Field(default="", max_length=200)
    profile_url: str = Field(default="", max_length=2048)
    bio: str = Field(default="", max_length=5000)
    goal: str = Field(default="", max_length=5000)
    is_self: bool = False

    _url = field_validator("profile_url")(public_url)


class CreatorPost(PublicModel):
    note_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    creator_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    creator_name: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=1000)
    body: str = Field(default="", max_length=30000)
    detail_read: bool = False
    url: str = Field(default="", max_length=2048)
    published_at: datetime | None = None
    content_type: Literal["video", "image", "text", "unknown"] = "unknown"
    like_count: int | None = Field(default=None, ge=0, le=10**12)
    comment_count: int | None = Field(default=None, ge=0, le=10**12)
    collect_count: int | None = Field(default=None, ge=0, le=10**12)
    tags: list[str] = Field(default_factory=list, max_length=40)

    _url = field_validator("url")(public_url)

    @field_validator("published_at")
    @classmethod
    def timestamp(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("发布时间必须包含时区；未知时间请留空")
        if value and value > datetime.now(UTC):
            raise ValueError("已发布作品不能使用未来时间")
        return value

    @field_validator("tags")
    @classmethod
    def bounded_tags(cls, values: list[str]) -> list[str]:
        if any(len(item) > 100 for item in values):
            raise ValueError("标签不能超过100字符")
        return list(dict.fromkeys(item.strip() for item in values if item.strip()))


class CreatorInteraction(PublicModel):
    event_id: str = Field(default="", max_length=200)
    note_id: str = Field(min_length=1, max_length=100)
    actor_id: str = Field(min_length=1, max_length=100)
    kind: Literal["like", "favorite", "comment", "follow"]
    occurred_at: datetime | None = None
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    text: str = Field(default="", max_length=10000)
    actor_name: str = Field(default="", max_length=200)
    actor_bio: str = Field(default="", max_length=5000)

    @field_validator("occurred_at", "observed_at")
    @classmethod
    def timezone_required(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("互动时间必须包含时区；未知发生时间请留空")
        return value


class IngestBatch(PublicModel):
    profile: CreatorProfile | None = None
    posts: list[CreatorPost] = Field(default_factory=list, max_length=300)
    interactions: list[CreatorInteraction] = Field(default_factory=list, max_length=500)
    source_url: str = Field(default="", max_length=2048)

    _url = field_validator("source_url")(public_url)


class Draft(PublicModel):
    title: str = Field(default="", max_length=1000)
    body: str = Field(default="", max_length=30000)
