"""Synthetic model credentials and in-process transport only; never call a provider."""

from __future__ import annotations

import json
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from rednote_creator.app import create_app
from rednote_creator.llm import ModelClient, ModelError, ModelSettings, SettingsStore

SECRET = "synthetic-key-not-a-real-credential"
HEADERS = {"X-RedNoteCreator": "1"}


def settings(**values: Any) -> ModelSettings:
    return ModelSettings(
        provider="openai_compatible",
        base_url="https://model.example/v1",
        model="test-model",
        api_key=SecretStr(SECRET),
        **values,
    )


def transport(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> None:
    original = httpx.Client

    def client(**kwargs: Any) -> httpx.Client:
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return original(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr("rednote_creator.llm.httpx.Client", client)


def test_settings_are_private_atomic_and_blank_key_retention_is_endpoint_scoped(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path / "model.json")
    public = store.save(settings())
    assert SECRET not in json.dumps(public)
    assert public["has_api_key"] is True
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    same = settings().model_copy(update={"api_key": SecretStr("")})
    store.save(same)
    assert store.read().api_key.get_secret_value() == SECRET
    changed_endpoint = same.model_copy(update={"base_url": "https://different.example/v1"})
    assert store.save(changed_endpoint)["has_api_key"] is False
    assert store.read().api_key.get_secret_value() == ""
    store.save(settings())
    assert (
        store.save(
            ModelSettings(
                provider="ollama", base_url="http://127.0.0.1:11434/v1", model="local-model"
            )
        )["has_api_key"]
        is False
    )
    assert list(tmp_path.iterdir()) == [store.path]


def test_damaged_settings_can_be_replaced_without_exposing_raw_file(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "model.json")
    store.path.write_text("invalid json " + SECRET)
    with pytest.raises(ValueError) as error:
        store.read()
    assert SECRET not in str(error.value)
    assert store.save(settings())["configured"] is True


@pytest.mark.parametrize(
    ("provider", "base_url"),
    [
        ("openai_compatible", "http://model.example/v1"),
        ("deepseek", "https://third-party.example/v1"),
        ("ollama", "http://remote.example:11434/v1"),
        ("ollama", "http://127.0.0.1.evil.example/v1"),
        ("openai_compatible", "https://name:password@model.example/v1"),
        ("openai_compatible", "https://model.example/v1?key=value"),
    ],
)
def test_model_destinations_reject_unsafe_configuration(provider: str, base_url: str) -> None:
    with pytest.raises(ValidationError):
        ModelSettings.model_validate({"provider": provider, "base_url": base_url})


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:11434/v1", "http://localhost:11434/v1", "http://[::1]:11434/v1"]
)
def test_ollama_accepts_only_explicit_loopback_destinations(url: str) -> None:
    assert ModelSettings(provider="ollama", base_url=url).public()["configured"]


def test_http_auth_is_in_header_and_request_does_not_use_proxy_or_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://model.example/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        assert SECRET not in request.content.decode()
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            },
        )

    transport(monkeypatch, respond)
    result, usage = ModelClient(settings()).generate("Static system", {"posts": []})
    assert result == {"ok": True}
    assert usage["total_tokens"] == 16


@pytest.mark.parametrize("status", [301, 401, 402, 403, 404, 429, 500])
def test_remote_failures_never_echo_response_secrets(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    transport(monkeypatch, lambda _: httpx.Response(status, text=SECRET))
    with pytest.raises(ModelError) as error:
        ModelClient(settings()).test()
    assert SECRET not in str(error.value)


@pytest.mark.parametrize("body", [b"invalid", b"[]", b"\xff", b"x" * 2_000_001])
def test_invalid_or_oversized_json_is_user_safe(
    monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    transport(monkeypatch, lambda _: httpx.Response(200, content=body))
    with pytest.raises(ModelError) as error:
        ModelClient(settings()).test()
    assert SECRET not in str(error.value)


@pytest.mark.parametrize(
    "data",
    [
        {"choices": []},
        {"choices": [None]},
        {"choices": [{"finish_reason": "stop", "message": {"content": "invalid " + SECRET}}]},
        {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]},
    ],
)
def test_generation_schema_failures_are_safe(
    monkeypatch: pytest.MonkeyPatch, data: dict[str, Any]
) -> None:
    transport(monkeypatch, lambda _: httpx.Response(200, json=data))
    with pytest.raises(ModelError) as error:
        ModelClient(settings()).generate("system", {})
    assert SECRET not in str(error.value)


def test_null_usage_is_missing_and_null_model_list_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": None}
            if request.method == "GET"
            else {
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": None,
            },
        )

    transport(monkeypatch, respond)
    client = ModelClient(settings())
    assert client.generate("system", {}) == ({}, {})
    with pytest.raises(ModelError):
        client.test()


def test_settings_api_never_echoes_key_on_success_or_validation_failure(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:18421") as client:
        saved = client.post(
            "/api/creator/model-settings",
            headers=HEADERS,
            json={
                "provider": "openai_compatible",
                "base_url": "https://model.example/v1",
                "model": "test-model",
                "api_key": SECRET,
            },
        )
        assert saved.status_code == 200
        assert SECRET not in saved.text
        assert SECRET not in client.get("/api/creator/model-settings").text
        invalid = client.post(
            "/api/creator/model-settings",
            headers=HEADERS,
            json={"provider": "wrong", "api_key": SECRET},
        )
        assert invalid.status_code == 422
        assert SECRET not in invalid.text
