"""Model registry: ``provider/name`` specs to Strands ``Model`` instances.

The registry is the only way a client reaches a model: a spec must be in the allowlist
(``models.json`` or ``MODEL_ALLOWLIST_FILE``). It reports which providers have a usable
credential as booleans and never returns a credential.

Providers are the four the sample tests for real: ``openai``, ``anthropic`` (API keys),
``bedrock`` (IAM, no key) and ``ollama`` (open weights you run). Each builder is the provider's
documented Strands constructor (https://strandsagents.com/docs/user-guide/sdk/model-providers/).

Kinds: ``api`` (hosted, per-token price), ``managed`` (Amazon Bedrock), ``local`` (open weights
on hardware you control; the UI hides tokens because there is no per-token price).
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
_KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


class ModelNotAllowed(ValueError):
    """Raised when a spec is not in the server-side allowlist."""


class ModelUnavailable(RuntimeError):
    """Raised when a listed model cannot be built (missing credential)."""


@dataclass(frozen=True)
class ModelInfo:
    spec: str
    label: str
    kind: str  # api | managed | local

    @property
    def provider(self) -> str:
        return self.spec.split("/", 1)[0]

    @property
    def name(self) -> str:
        return self.spec.split("/", 1)[1]

    @property
    def show_tokens(self) -> bool:
        return self.kind != "local"


_lock = threading.Lock()
_cache: dict[str, Model] = {}


def load_allowlist() -> tuple[str, list[ModelInfo]]:
    data = json.loads(Path(os.environ.get("MODEL_ALLOWLIST_FILE", _ALLOWLIST_FILE)).read_text())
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
    except Exception:  # noqa: BLE001 - an unreachable host simply means unavailable
        return set()


def is_available(info: ModelInfo) -> bool:
    """Whether the model could be used right now. Never raises and never exposes a credential."""
    if info.provider in _KEYS:
        return has_secret(_KEYS[info.provider])
    if info.provider == "bedrock":  # IAM decides; the deployment says whether it granted access
        return os.environ.get("BEDROCK_ENABLED", "").lower() in {"1", "true", "yes"}
    if info.provider == "ollama":
        return info.name in _ollama_models()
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


def _key(info: ModelInfo) -> str:
    key = get_secret(_KEYS[info.provider])
    if not key:
        raise ModelUnavailable(f"{info.provider}: credential {_KEYS[info.provider]} is not set")
    return key


# The same classes and cache settings create_harness picks for a "provider/name" string, built here
# because the harness keeps that resolver private and a model switch needs an instance. Prompt
# caching: https://strandsagents.com/docs/user-guide/sdk/model-providers/prompt-caching/
def _openai(info: ModelInfo) -> Model:
    from strands.models import CacheConfig
    from strands.models.openai_responses import OpenAIResponsesModel

    return OpenAIResponsesModel(
        client_args={"api_key": _key(info)}, model_id=info.name, cache_config=CacheConfig(strategy="auto")
    )


def _anthropic(info: ModelInfo) -> Model:
    from strands.models import CacheConfig
    from strands.models.anthropic import AnthropicModel

    return AnthropicModel(
        client_args={"api_key": _key(info)},
        model_id=info.name,
        max_tokens=4096,
        cache_config=CacheConfig(strategy="auto", tools_ttl=True),
    )


def _bedrock(info: ModelInfo) -> Model:
    from strands.models import BedrockModel, CacheConfig

    return BedrockModel(
        model_id=info.name,
        region_name=os.environ.get("AWS_REGION", "us-east-1"),
        cache_config=CacheConfig(strategy="auto", tools_ttl=True),  # a no-op on models without cache points
    )


def _ollama(info: ModelInfo) -> Model:  # Ollama has no prompt caching
    from strands.models.ollama import OllamaModel

    # Ollama's server cuts a prompt longer than its default context (2050 tokens in its log) and keeps
    # only the most recent part, so the system prompt and the first turns vanish without an error.
    # num_ctx sets the window per request (documented `options` of OllamaModel).
    num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
    return OllamaModel(_ollama_host(), model_id=info.name, options={"num_ctx": num_ctx})


_BUILDERS: dict[str, Callable[[ModelInfo], Model]] = {
    "openai": _openai,
    "anthropic": _anthropic,
    "bedrock": _bedrock,
    "ollama": _ollama,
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
