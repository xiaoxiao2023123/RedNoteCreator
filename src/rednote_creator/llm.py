"""Local model settings and bounded OpenAI-compatible JSON requests."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

PROVIDERS = [
    {"id": "deepseek", "label": "DeepSeek", "base_url": "https://api.deepseek.com",
     "model": "deepseek-flash"},
    {"id": "openai_compatible", "label": "OpenAI / 兼容接口",
     "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    {"id": "ollama", "label": "本机 Ollama", "base_url": "http://127.0.0.1:11434/v1",
     "model": "qwen3:8b"},
]
DEEPSEEK_MODELS = [
    {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"},
    {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro"},
]


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: Literal["deepseek", "openai_compatible", "ollama"] = "deepseek"
    base_url: str = Field(default="https://api.deepseek.com", max_length=500)
    model: str = Field(default="deepseek-flash", min_length=1, max_length=150)
    api_key: SecretStr = Field(default_factory=lambda: SecretStr(""), max_length=1000)
    auto_analyze: bool = True

    def configuration_key(self) -> str:
        identity = [self.provider, self.base_url, self.model]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    @model_validator(mode="after")
    def destination(self) -> ModelSettings:
        self.base_url = self.base_url.rstrip("/")
        parsed = urlsplit(self.base_url)
        if (not parsed.hostname or parsed.username or parsed.password or parsed.query
                or parsed.fragment):
            raise ValueError("模型地址不能包含凭据、查询参数或片段")
        if self.provider == "ollama":
            if (parsed.scheme not in {"http", "https"}
                    or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}):
                raise ValueError("Ollama 地址必须是本机回环地址")
        elif parsed.scheme != "https":
            raise ValueError("云端模型地址必须使用 HTTPS")
        if self.provider == "deepseek" and self.base_url not in {
            "https://api.deepseek.com", "https://api.deepseek.com/v1",
        }:
            raise ValueError("DeepSeek 使用官方地址；第三方服务请选择兼容接口")
        return self

    def public(self) -> dict[str, Any]:
        return {
            **self.model_dump(exclude={"api_key"}),
            "has_api_key": bool(self.api_key.get_secret_value()),
            "configured": self.provider == "ollama" or bool(self.api_key.get_secret_value()),
            "providers": PROVIDERS,
            "models_catalog": DEEPSEEK_MODELS if self.provider == "deepseek" else [],
        }


class ModelSettingsRequest(ModelSettings):
    """A save request must record an explicit provider and model choice."""

    provider: Literal["deepseek", "openai_compatible", "ollama"] = Field(...)
    model: str = Field(min_length=1, max_length=150)

    @model_validator(mode="before")
    @classmethod
    def provider_address(cls, value: Any) -> Any:
        if isinstance(value, dict) and "base_url" not in value:
            preset = next((item for item in PROVIDERS if item["id"] == value.get("provider")), None)
            if preset:
                return {**value, "base_url": preset["base_url"]}
        return value


class ModelCatalogRequest(ModelSettingsRequest):
    """Fetching available models precedes selecting one; it does not save settings."""

    model: str = Field(default="", max_length=150)


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._catalogs: dict[tuple[str, str, str], list[dict[str, str]]] = {}

    @staticmethod
    def _catalog_key(settings: ModelSettings) -> tuple[str, str, str]:
        # Available models belong to credentials, not merely to an API host.
        credential = hashlib.sha256(settings.api_key.get_secret_value().encode()).hexdigest()
        return settings.provider, settings.base_url, credential

    def public(self) -> dict[str, Any]:
        with self._lock:
            try:
                settings = self.read()
            except ValueError:
                return {
                    **ModelSettings().public(), "settings_saved": False,
                    "settings_error": "本机模型配置无法读取，请重新选择模型并保存设置",
                }
            result = {**settings.public(), "settings_saved": self.path.is_file()}
            result["models_catalog"] = self._catalogs.get(
                self._catalog_key(settings), result["models_catalog"],
            )
            return result

    def resolve(self, requested: ModelSettings) -> ModelSettings:
        """Resolve a blank key without saving or sending a generation request."""
        try:
            previous = self.read()
        except ValueError:
            previous = ModelSettings()
        settings = requested.model_copy(deep=True)
        if (not settings.api_key.get_secret_value() and settings.provider == previous.provider
                and settings.base_url == previous.base_url):
            settings.api_key = previous.api_key
        return settings

    def catalog(self, requested: ModelSettings) -> dict[str, Any]:
        settings = self.resolve(requested)
        result = ModelClient(settings).catalog()
        with self._lock:
            self._catalogs[self._catalog_key(settings)] = result["models"]
        return {**result, "key_status": "validated" if settings.api_key.get_secret_value()
                else "not_required"}

    def read(self) -> ModelSettings:
        with self._lock:
            if not self.path.exists():
                return ModelSettings()
            try:
                return ModelSettings.model_validate_json(self.path.read_text())
            except (ValueError, OSError) as exc:
                raise ValueError("本机模型配置无法读取，请重新保存设置") from exc

    def save(self, requested: ModelSettings) -> dict[str, Any]:
        with self._lock:
            settings = self.resolve(requested)
            data = settings.model_dump(exclude={"api_key"})
            data["api_key"] = settings.api_key.get_secret_value()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary: str | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.path.parent, delete=False,
                ) as handle:
                    temporary = handle.name
                    os.chmod(temporary, 0o600)
                    json.dump(data, handle, ensure_ascii=False)
                os.replace(temporary, self.path)
            finally:
                if temporary and os.path.exists(temporary):
                    os.unlink(temporary)
            return self.public()


class ModelError(ValueError):
    """User-safe failure. Raw remote bodies and credentials are never displayed."""


class ModelClient:
    def __init__(self, settings: ModelSettings) -> None:
        self.settings = settings

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None
                 ) -> dict[str, Any]:
        settings = self.settings
        if not settings.public()["configured"]:
            raise ModelError("请先配置模型 API Key，或选择已运行的本机 Ollama")
        key = settings.api_key.get_secret_value()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            with httpx.Client(
                timeout=httpx.Timeout(20 if method == "GET" else 180, connect=10),
                follow_redirects=False,
                trust_env=False,
            ) as client, client.stream(
                method, settings.base_url + path, headers=headers, json=payload,
            ) as response:
                if response.status_code != 200:
                    reason = {
                        401: "API Key 无效或已失效", 402: "模型账户余额不足",
                        403: "模型服务拒绝访问，请检查权限", 404: "模型或接口地址不存在",
                        429: "模型服务限流，请稍后手动重试",
                    }.get(response.status_code, f"模型服务返回 HTTP {response.status_code}")
                    raise ModelError(reason)
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > 2_000_000:
                        raise ModelError("模型响应超过大小限制")
                data: Any = json.loads(content)
                if not isinstance(data, dict):
                    raise ModelError("模型接口返回了无效 JSON")
                return dict(data)
        except httpx.TimeoutException as exc:
            raise ModelError("模型请求超时；没有生成报告，可稍后手动重试") from exc
        except httpx.HTTPError as exc:
            raise ModelError("无法连接模型服务，请检查地址和网络") from exc
        except (ValueError, UnicodeError) as exc:
            if isinstance(exc, ModelError):
                raise
            raise ModelError("模型接口返回了无效 JSON") from exc

    def catalog(self) -> dict[str, Any]:
        data = self._request("GET", "/models")
        entries = data.get("data")
        if not isinstance(entries, list):
            raise ModelError("模型列表格式无效，请检查兼容接口地址")
        labels = {item["id"]: item["name"] for item in DEEPSEEK_MODELS}
        models = [{"id": str(item["id"]), "name": str(item.get("name") or (
            labels.get(item["id"], item["id"]) if self.settings.provider == "deepseek"
            else item["id"]
        ))} for item in entries if isinstance(item, dict) and isinstance(item.get("id"), str)]
        result: dict[str, Any] = {"ok": True, "models": models, "message": "模型连接正常"}
        if self.settings.provider == "deepseek":
            balance = self._request("GET", "/user/balance")
            entries = balance.get("balance_infos")
            if not isinstance(entries, list):
                raise ModelError("模型服务返回的余额格式无效")
            result["balance"] = [
                {"currency": item.get("currency"), "total_balance": item.get("total_balance")}
                for item in entries if isinstance(item, dict)
            ]
        return result

    def test(self) -> dict[str, Any]:
        result = self.catalog()
        models = [item["id"] for item in result["models"]]
        if self.settings.model not in models:
            raise ModelError("连接成功，但所选模型不在服务返回的模型列表中，请重新选择")
        return {**result, "models": models}

    def generate(
        self, system: str, evidence: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, int]]:
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(evidence, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": 9000,
            "stream": False,
        }
        if self.settings.provider == "deepseek":
            payload["thinking"] = {"type": "disabled"}
        data = self._request("POST", "/chat/completions", payload)
        try:
            choice = data["choices"][0]
            if not isinstance(choice, dict):
                raise ValueError("choice object required")
            if choice.get("finish_reason") != "stop":
                raise ModelError("模型输出未完整结束，报告未保存，请稍后重试或更换模型")
            result = json.loads(choice["message"]["content"])
            if not isinstance(result, dict):
                raise ValueError("object required")
            usage = data.get("usage", {})
            if not isinstance(usage, dict):
                usage = {}
            counts = {name: int(usage[name]) for name in (
                "prompt_tokens", "completion_tokens", "total_tokens",
            ) if isinstance(usage.get(name), int) and usage[name] >= 0}
            return result, counts
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            if isinstance(exc, ModelError):
                raise
            raise ModelError("模型输出不是完整的 JSON 报告，请手动重试或更换模型") from exc
