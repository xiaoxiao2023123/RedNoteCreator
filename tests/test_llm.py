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


def test_settings_api_never_echoes_key_on_success_or_validation_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ModelClient, "catalog", lambda _: {
        "ok": True, "models": [{"id": "test-model", "name": "Synthetic model"}],
    })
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


def test_catalog_uses_model_names_without_saving_key_or_requesting_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET"
        assert request.url.path == "/v1/models"
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        return httpx.Response(200, json={"data": [
            {"id": "test-model", "name": "Readable synthetic name"},
            {"id": "second-model"}, None, {"id": 123},
        ]})

    transport(monkeypatch, respond)
    store = SettingsStore(tmp_path / "model.json")
    result = store.catalog(settings())
    assert result["models"] == [
        {"id": "test-model", "name": "Readable synthetic name"},
        {"id": "second-model", "name": "second-model"},
    ]
    assert not store.path.exists()
    assert store.read().public()["configured"] is False
    assert SECRET not in json.dumps(result)
    assert len(requests) == 1


def test_catalog_endpoint_does_not_save_config_or_arm_automatic_analysis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    def catalog(client: ModelClient) -> dict[str, Any]:
        requests.append(client.settings)
        return {"ok": True, "models": [{"id": "test-model", "name": "Synthetic"}]}

    monkeypatch.setattr(ModelClient, "catalog", catalog)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:18421") as client:
        before = client.get("/api/creator/model-settings").json()
        response = client.post("/api/creator/model-catalog", headers=HEADERS, json={
            **settings().model_dump(exclude={"api_key"}), "api_key": SECRET,
        })
        assert response.status_code == 200
        assert SECRET not in response.text
        after = client.get("/api/creator/model-settings").json()
        assert after["provider"] == before["provider"]
        assert after["base_url"] == before["base_url"]
        assert after["has_api_key"] is False
        assert after["automation"]["status"] == "off"
        assert not (tmp_path / "model.json").exists()
        assert len(requests) == 1


def test_catalog_failure_or_unavailable_model_does_not_replace_saved_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(tmp_path)
    store = app.state.research_service.settings
    store.save(settings(auto_analyze=False))
    original = store.path.read_bytes()
    monkeypatch.setattr(ModelClient, "catalog", lambda _: {
        "ok": True, "models": [{"id": "different-model", "name": "Different"}],
    })
    with TestClient(app, base_url="http://127.0.0.1:18421") as client:
        response = client.post("/api/creator/model-settings", headers=HEADERS, json={
            **settings().model_dump(exclude={"api_key"}), "api_key": SECRET,
        })
        assert response.status_code == 422
        assert store.path.read_bytes() == original
        assert app.state.automatic_research.state()["status"] == "off"

        def fail(_: ModelClient) -> dict[str, Any]:
            raise ModelError("API Key 无效或已失效")

        monkeypatch.setattr(ModelClient, "catalog", fail)
        response = client.post("/api/creator/model-catalog", headers=HEADERS, json={
            **settings().model_dump(exclude={"api_key"}), "api_key": SECRET,
        })
        assert response.status_code == 422
        assert SECRET not in response.text
        assert store.path.read_bytes() == original


def test_catalog_blank_key_reuses_only_the_same_saved_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = []

    def catalog(client: ModelClient) -> dict[str, Any]:
        seen.append(client.settings.api_key.get_secret_value())
        return {"ok": True, "models": [{"id": "test-model", "name": "Synthetic"}]}

    monkeypatch.setattr(ModelClient, "catalog", catalog)
    store = SettingsStore(tmp_path / "model.json")
    store.save(settings())
    original = store.path.read_bytes()
    blank = settings().model_copy(update={"api_key": SecretStr("")})
    store.catalog(blank)
    store.catalog(blank.model_copy(update={"base_url": "https://different.example/v1"}))
    assert seen == [SECRET, ""]
    assert store.path.read_bytes() == original


def test_deepseek_catalog_reads_names_and_balance_without_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        paths.append(request.url.path)
        if request.url.path == "/models":
            return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}]})
        assert request.url.path == "/user/balance"
        return httpx.Response(200, json={"balance_infos": [
            {"currency": "CNY", "total_balance": "12.00"},
        ]})

    transport(monkeypatch, respond)
    result = ModelClient(ModelSettings(api_key=SecretStr(SECRET))).catalog()
    assert result["models"] == [{"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"}]
    assert result["balance"] == [{"currency": "CNY", "total_balance": "12.00"}]
    assert paths == ["/models", "/user/balance"]
    assert SECRET not in json.dumps(result)


def test_public_settings_distinguish_unsaved_defaults_from_local_configuration(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path / "model.json")
    fresh = store.public()
    assert fresh["settings_saved"] is False
    assert fresh["has_api_key"] is False
    assert fresh["configured"] is False
    saved = store.save(settings())
    assert saved["settings_saved"] is True
    assert saved["provider"] == "openai_compatible"
    assert saved["model"] == "test-model"
    assert SECRET not in json.dumps(saved)
    assert SettingsStore(store.path).public()["settings_saved"] is True


@pytest.mark.parametrize("payload", [
    {},
    {"provider": "deepseek"},
    {"model": "deepseek-flash"},
    {"provider": "", "model": "deepseek-flash"},
    {"provider": "deepseek", "model": ""},
    {"provider": "deepseek", "model": "   "},
])
def test_api_requires_explicit_provider_and_model_before_saving_or_connecting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: dict[str, str],
) -> None:
    def forbidden(_: ModelClient) -> dict[str, Any]:
        raise AssertionError("an incomplete selection must not contact the model service")

    monkeypatch.setattr(ModelClient, "catalog", forbidden)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:18421") as client:
        response = client.post("/api/creator/model-settings", headers=HEADERS, json={
            **payload, "api_key": SECRET,
        })
        assert response.status_code == 422
        assert SECRET not in response.text
        assert not (tmp_path / "model.json").exists()
        assert client.get("/api/creator/model-settings").json()["settings_saved"] is False


@pytest.mark.parametrize("supplied_model", [None, ""])
def test_catalog_api_accepts_no_model_without_selecting_or_saving_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, supplied_model: str | None,
) -> None:
    seen: list[ModelSettings] = []

    def catalog(client: ModelClient) -> dict[str, Any]:
        seen.append(client.settings)
        return {"ok": True, "models": [{"id": "choose-me", "name": "Choose me"}]}

    monkeypatch.setattr(ModelClient, "catalog", catalog)
    payload = {"provider": "openai_compatible", "api_key": SECRET}
    if supplied_model is not None:
        payload["model"] = supplied_model
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:18421") as client:
        response = client.post("/api/creator/model-catalog", headers=HEADERS, json=payload)
        assert response.status_code == 200
        assert seen[0].model == "", "querying the catalog must not silently select a model"
        assert seen[0].base_url == "https://api.openai.com/v1"
        state = client.get("/api/creator/model-settings").json()
        assert state["settings_saved"] is False
        assert state["has_api_key"] is False
        assert state["automation"]["status"] == "off"
        assert not (tmp_path / "model.json").exists()


def test_first_cloud_save_requires_personal_key_and_never_imports_other_installations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = SettingsStore(tmp_path / "other-install" / "model.json")
    other.save(settings())
    monkeypatch.setenv("DEEPSEEK_API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)

    def forbidden(_: ModelClient) -> dict[str, Any]:
        raise AssertionError("no key must be rejected before contacting a model provider")

    monkeypatch.setattr(ModelClient, "catalog", forbidden)
    own_path = tmp_path / "new-install"
    with TestClient(create_app(own_path), base_url="http://127.0.0.1:18421") as client:
        response = client.post("/api/creator/model-settings", headers=HEADERS, json={
            "provider": "deepseek", "model": "deepseek-flash", "api_key": "",
        })
        assert response.status_code == 422
        assert "你自己的 API Key" in response.json()["detail"]
        assert SECRET not in response.text
        assert not (own_path / "model.json").exists()
        assert client.get("/api/creator/model-settings").json()["has_api_key"] is False


def test_save_keeps_only_same_endpoint_key_and_preserves_configuration_on_cross_address_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[ModelSettings] = []

    def catalog(client: ModelClient) -> dict[str, Any]:
        seen.append(client.settings)
        return {"ok": True, "models": [{"id": "test-model", "name": "Synthetic"}]}

    monkeypatch.setattr(ModelClient, "catalog", catalog)
    app = create_app(tmp_path)
    store = app.state.research_service.settings
    store.save(settings(auto_analyze=False))
    original = store.path.read_bytes()
    with TestClient(app, base_url="http://127.0.0.1:18421") as client:
        rejected = client.post("/api/creator/model-settings", headers=HEADERS, json={
            "provider": "openai_compatible", "model": "test-model",
            "base_url": "https://different.example/v1", "api_key": "",
        })
        assert rejected.status_code == 422
        assert store.path.read_bytes() == original
        assert seen == []
        saved = client.post("/api/creator/model-settings", headers=HEADERS, json={
            "provider": "openai_compatible", "model": "test-model",
            "base_url": "https://model.example/v1", "api_key": "", "auto_analyze": False,
        })
        assert saved.status_code == 200
        assert saved.json()["settings_saved"] is True
        assert seen[0].api_key.get_secret_value() == SECRET
        assert SECRET not in saved.text


def test_ollama_save_still_requires_explicit_model_but_not_a_cloud_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ModelClient, "catalog", lambda _: {
        "ok": True, "models": [{"id": "local-selected", "name": "Synthetic local model"}],
    })
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:18421") as client:
        response = client.post("/api/creator/model-settings", headers=HEADERS, json={
            "provider": "ollama", "model": "local-selected", "auto_analyze": False,
        })
        assert response.status_code == 200
        public = response.json()
        assert public["settings_saved"] is True
        assert public["base_url"] == "http://127.0.0.1:11434/v1"
        assert public["model"] == "local-selected"
        assert public["has_api_key"] is False


def test_corrupt_saved_file_does_not_appear_as_a_selected_model_or_leak_its_contents(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path / "model.json")
    store.path.write_text("invalid " + SECRET)
    public = store.public()
    assert public["settings_saved"] is False
    assert public["configured"] is False
    assert public["has_api_key"] is False
    assert public["settings_error"]
    assert SECRET not in json.dumps(public)
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1:18421") as client:
        response = client.get("/api/creator/model-settings")
        assert response.status_code == 200
        assert response.json()["settings_saved"] is False
        assert response.json()["automation"]["status"] == "off"
        assert SECRET not in response.text
        research = client.get("/api/creator/research-state")
        assert research.status_code == 200
        assert research.json()["settings_error"]
        assert research.json()["automation"]["status"] == "off"
        assert SECRET not in research.text


def test_available_model_catalog_is_scoped_to_credentials_not_only_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SettingsStore(tmp_path / "model.json")
    first = settings()
    second = settings().model_copy(update={"api_key": SecretStr("another-synthetic-key")})
    store.save(first)

    def catalog(client: ModelClient) -> dict[str, Any]:
        model = "first-model" if client.settings.api_key == first.api_key else "second-model"
        return {"models": [{"id": model, "name": model}]}

    monkeypatch.setattr(ModelClient, "catalog", catalog)
    store.catalog(first)
    assert store.catalog(second)["models"][0]["id"] == "second-model"
    assert store.public()["models_catalog"][0]["id"] == "first-model"
    store.save(second)
    assert store.public()["models_catalog"][0]["id"] == "second-model"
    assert "another-synthetic-key" not in repr(store._catalogs)
