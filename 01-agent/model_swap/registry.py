"""Model registry: ``provider/name`` specs to Strands ``Model`` instances.

The registry is the only way a client reaches a model: a spec must be in the allowlist
(``core/models.json`` or ``MODEL_ALLOWLIST_FILE``). It reports which providers have a usable
credential as booleans and never returns a credential.

Kinds:

* ``api``: hosted API with a per-token price (OpenAI, Anthropic, Gemini, Groq, ...).
* ``local``: open weights running on hardware you control (Ollama, vLLM on Lambda GPU). The UI
  hides tokens for these: there is no per-token price to compare.
* ``managed``: Amazon Bedrock. Labeled "managed", never "open source".
"""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from strands.models import Model

from .secrets import get_secret, has_secret

_ALLOWLIST_FILE = Path(__file__).with_name("models.json")


class ModelNotAllowed(ValueError):
    """Raised when a spec is not in the server-side allowlist."""


class ModelUnavailable(RuntimeError):
    """Raised when a listed model cannot be built (missing credential, unreachable host)."""


@dataclass(frozen=True)
class ModelInfo:
    spec: str
    label: str
    kind: str  # api | local | managed

    @property
    def provider(self) -> str:
        return self.spec.split("/", 1)[0]

    @property
    def name(self) -> str:
        return self.spec.split("/", 1)[1]

    @property
    def show_tokens(self) -> bool:
        return self.kind != "local"


# provider -> (credential env name or None, OpenAI-compatible base URL or None)
_OPENAI_COMPATIBLE: dict[str, tuple[str, str | None]] = {
    "openai": ("OPENAI_API_KEY", None),
    "gemini": ("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/"),
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1"),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),
    "mistral": ("MISTRAL_API_KEY", "https://api.mistral.ai/v1"),
}

_lock = threading.Lock()
_cache: dict[str, Model] = {}


def _allowlist_path() -> Path:
    return Path(os.environ.get("MODEL_ALLOWLIST_FILE", _ALLOWLIST_FILE))


def load_allowlist() -> tuple[str, list[ModelInfo]]:
    data = json.loads(_allowlist_path().read_text())
    models = [
        ModelInfo(spec=m["spec"], label=m.get("label", m["spec"]), kind=m.get("kind", "api"))
        for m in data["models"]
    ]
    return data.get("default", models[0].spec), models


def get_info(spec: str) -> ModelInfo:
    """Return the allowlist entry for ``spec`` or raise ``ModelNotAllowed``."""
    for info in load_allowlist()[1]:
        if info.spec == spec:
            return info
    raise ModelNotAllowed(f"model {spec!r} is not in the allowlist")


def default_spec() -> str:
    """The configured default if usable, else the first allowlisted model that is available."""
    configured = os.environ.get("DEFAULT_MODEL") or load_allowlist()[0]
    for spec in (configured, *[m.spec for m in load_allowlist()[1]]):
        if is_available(get_info(spec)):
            return spec
    return configured


def _ollama_host() -> str:
    return os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")


def _ollama_models() -> set[str]:
    try:
        with urllib.request.urlopen(f"{_ollama_host()}/api/tags", timeout=0.6) as response:
            return {m["name"] for m in json.load(response).get("models", [])}
    except Exception:  # noqa: BLE001 - unreachable host simply means unavailable
        return set()


def is_available(info: ModelInfo) -> bool:
    """Whether the model could be used right now. Never raises and never exposes a credential."""
    provider = info.provider
    if provider in _OPENAI_COMPATIBLE:
        return has_secret(_OPENAI_COMPATIBLE[provider][0])
    if provider == "anthropic":
        return has_secret("ANTHROPIC_API_KEY")
    if provider == "ollama":
        return info.name in _ollama_models()
    if provider == "lambda-vllm":
        return bool(os.environ.get("LAMBDA_VLLM_FUNCTION"))
    if provider == "bedrock":
        return os.environ.get("BEDROCK_ENABLED", "").lower() in {"1", "true", "yes"}
    if provider == "openai-compatible":
        return bool(os.environ.get("OPENAI_COMPATIBLE_BASE_URL"))
    return False


def public_listing() -> list[dict[str, Any]]:
    """Browser-safe listing: spec, label, kind, availability booleans. No credentials."""
    return [
        {
            "spec": info.spec,
            "label": info.label,
            "provider": info.provider,
            "kind": info.kind,
            "available": is_available(info),
            "show_tokens": info.show_tokens,
        }
        for info in load_allowlist()[1]
    ]


def _build_openai_compatible(info: ModelInfo) -> Model:
    from strands.models.openai import OpenAIModel

    env_name, base_url = _OPENAI_COMPATIBLE[info.provider]
    key = get_secret(env_name)
    if not key:
        raise ModelUnavailable(f"{info.provider}: credential {env_name} is not set")
    client_args: dict[str, Any] = {"api_key": key}
    if base_url:
        client_args["base_url"] = base_url
    return OpenAIModel(client_args=client_args, model_id=info.name)


def _build_anthropic(info: ModelInfo) -> Model:
    from strands.models.anthropic import AnthropicModel

    key = get_secret("ANTHROPIC_API_KEY")
    if not key:
        raise ModelUnavailable("anthropic: credential ANTHROPIC_API_KEY is not set")
    return AnthropicModel(client_args={"api_key": key}, model_id=info.name, max_tokens=4096)


def _build_ollama(info: ModelInfo) -> Model:
    from strands.models.ollama import OllamaModel

    return OllamaModel(_ollama_host(), model_id=info.name)


def _build_bedrock(info: ModelInfo) -> Model:
    from strands.models import BedrockModel

    return BedrockModel(model_id=info.name, region_name=os.environ.get("AWS_REGION", "us-east-1"))


def _build_openai_generic(info: ModelInfo) -> Model:
    from strands.models.openai import OpenAIModel

    base_url = os.environ.get("OPENAI_COMPATIBLE_BASE_URL")
    if not base_url:
        raise ModelUnavailable("openai-compatible: OPENAI_COMPATIBLE_BASE_URL is not set")
    key = get_secret("OPENAI_COMPATIBLE_API_KEY") or "none"
    return OpenAIModel(client_args={"api_key": key, "base_url": base_url}, model_id=info.name)


def _build_lambda_vllm(info: ModelInfo) -> Model:
    from .lambda_vllm import LambdaVllmModel

    function = os.environ.get("LAMBDA_VLLM_FUNCTION")
    if not function:
        raise ModelUnavailable("lambda-vllm: LAMBDA_VLLM_FUNCTION is not set")
    return LambdaVllmModel(function_name=function, model_id=info.name)


_BUILDERS: dict[str, Callable[[ModelInfo], Model]] = {
    **dict.fromkeys(_OPENAI_COMPATIBLE, _build_openai_compatible),
    "anthropic": _build_anthropic,
    "ollama": _build_ollama,
    "bedrock": _build_bedrock,
    "openai-compatible": _build_openai_generic,
    "lambda-vllm": _build_lambda_vllm,
}


def build_model(spec: str) -> Model:
    """Build (and cache) the ``Model`` for an allowlisted spec."""
    info = get_info(spec)
    with _lock:
        if spec not in _cache:
            _cache[spec] = _BUILDERS[info.provider](info)
        return _cache[spec]


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def model_id_of(model: Model) -> str:
    """Best-effort model id of a Strands model instance, for display."""
    config = model.get_config() if hasattr(model, "get_config") else {}
    return str(config.get("model_id") or getattr(model, "model_id", type(model).__name__))
