"""Model registry: ``provider/name`` specs to Strands models, and the router that serves them.

The registry is the only way a client reaches a model: a spec must be in the allowlist
(``models.json`` or ``MODEL_ALLOWLIST_FILE``). It reports which providers have a usable
credential as booleans and never returns a credential.

The agent has one ``ModelRouter`` whose candidates are the usable allowlisted models, and each
invocation names the one to serve it in ``invocation_state["model_spec"]``. That is the documented way to
choose a model per invocation, with the conversation staying on the agent
(https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/).

Providers: ``openai``, ``anthropic`` (API keys), ``bedrock`` (IAM, no key), ``ollama`` (open weights you run)
and ``litellm`` (any provider LiteLLM supports, with the key the allowlist entry names in ``key``). Each builder is the provider's
documented Strands constructor (https://strandsagents.com/docs/user-guide/sdk/model-providers/).

Kinds: ``api`` (hosted, per-token price), ``managed`` (Amazon Bedrock), ``local`` (open weights
on hardware you control; the UI hides tokens because there is no per-token price).
"""

from __future__ import annotations

import importlib.util
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from strands.models import Model, ModelRouter, RoutingCandidate, RoutingContext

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
    key: str | None = None  # litellm only: the variable or secret key that holds the API key

    @property
    def provider(self) -> str:
        return self.spec.split("/", 1)[0]

    @property
    def name(self) -> str:
        return self.spec.split("/", 1)[1]

    @property
    def show_tokens(self) -> bool:
        return self.kind != "local"


@cache
def _read_allowlist(path: str) -> tuple[str, tuple[ModelInfo, ...]]:
    data = json.loads(Path(path).read_text())
    models = tuple(
        ModelInfo(
            spec=m["spec"], label=m.get("label", m["spec"]), kind=m.get("kind", "api"), key=m.get("key")
        )
        for m in data["models"]
    )
    return data.get("default", models[0].spec), models


def load_allowlist() -> tuple[str, list[ModelInfo]]:
    """The allowlist file, read once per path (the file is part of the deployment, like the pack)."""
    default, models = _read_allowlist(str(os.environ.get("MODEL_ALLOWLIST_FILE", _ALLOWLIST_FILE)))
    return default, list(models)


def get_info(spec: str) -> ModelInfo:
    """Return the allowlist entry for ``spec`` or raise ``ModelNotAllowed``."""
    for info in load_allowlist()[1]:
        if info.spec == spec:
            return info
    raise ModelNotAllowed(f"model {spec!r} is not in the allowlist")


def default_spec() -> str:
    """The configured default if usable, else the first allowlisted model that is available."""
    configured_default, models = load_allowlist()
    configured = os.environ.get("DEFAULT_MODEL") or configured_default
    ollama = _ollama_models() if any(m.provider == "ollama" for m in models) else set()
    for spec in (configured, *[m.spec for m in models]):
        if is_available(get_info(spec), ollama):
            return spec
    return configured


def _ollama_host() -> str:
    # Loopback by default: every local service of the sample binds to 127.0.0.1 (AGENTS.md).
    return os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")


def _ollama_models() -> set[str]:
    """Models the Ollama server has pulled, listed with the ``ollama`` client ``OllamaModel`` itself uses."""
    import ollama

    try:
        return {m.model for m in ollama.Client(_ollama_host(), timeout=0.6).list().models if m.model}
    except Exception:  # noqa: BLE001 - an unreachable host simply means unavailable
        return set()


def is_available(info: ModelInfo, ollama_models: set[str] | None = None) -> bool:
    """Whether the model could be used right now. Never raises and never exposes a credential.

    ``ollama_models`` lets a caller that checks several models ask the Ollama server once.
    """
    if info.provider in _KEYS:
        return has_secret(_KEYS[info.provider])
    if info.provider == "bedrock":
        # The sample's own switch: IAM decides access, and only the deployment knows whether it granted it.
        return os.environ.get("BEDROCK_ENABLED", "").lower() in {"1", "true", "yes"}
    if info.provider == "ollama":
        return info.name in (_ollama_models() if ollama_models is None else ollama_models)
    if info.provider == "litellm":
        return bool(info.key) and has_secret(info.key) and importlib.util.find_spec("litellm") is not None
    return False


def public_listing() -> list[dict[str, Any]]:
    """Browser-safe listing: spec, label, kind, availability booleans. No credentials."""
    models = load_allowlist()[1]
    ollama = _ollama_models() if any(m.provider == "ollama" for m in models) else set()
    return [
        {
            "spec": info.spec,
            "label": info.label,
            "provider": info.provider,
            "kind": info.kind,
            "available": is_available(info, ollama),
            "show_tokens": info.show_tokens,
        }
        for info in models
    ]


def _key(info: ModelInfo) -> str:
    name = info.key or _KEYS[info.provider]
    key = get_secret(name)
    if not key:
        raise ModelUnavailable(f"{info.provider}: credential {name} is not set")
    return key


# One documented constructor per provider: OpenAI Responses and Anthropic take the key in ``client_args``
# (https://strandsagents.com/docs/user-guide/sdk/model-providers/openai-responses/,
# https://strandsagents.com/docs/user-guide/sdk/model-providers/anthropic/), Bedrock uses IAM
# (https://strandsagents.com/docs/user-guide/sdk/model-providers/amazon-bedrock/), Ollama takes a host
# (https://strandsagents.com/docs/user-guide/sdk/model-providers/ollama/). A router takes instances, not
# "provider/name" strings, and the harness resolver for strings is not exported (configuration reference,
# "Exported building blocks") and reads keys only from the environment; here keys can come from Secrets
# Manager. Each builder uses the class and the ``CacheConfig`` the harness picks for the same provider
# (strands_harness/models.py), because the harness ignores ``caching`` on a model instance
# (https://strandsagents.com/docs/user-guide/sdk/model-providers/prompt-caching/).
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
        cache_config=CacheConfig(strategy="auto", tools_ttl=True),
    )


def _bedrock(info: ModelInfo) -> Model:
    from strands.models import BedrockModel, CacheConfig

    # No region_name: BedrockModel resolves the boto3 session's region, then AWS_REGION, then its default.
    return BedrockModel(
        model_id=info.name,
        cache_config=CacheConfig(strategy="auto", tools_ttl=True),  # a no-op on models without cache points
    )


def _ollama(info: ModelInfo) -> Model:  # Ollama has no prompt caching
    from strands.models.ollama import OllamaModel

    # Ollama's default context is 4k tokens on hosts with less than 24 GiB of VRAM
    # (https://docs.ollama.com/context-length); a longer prompt is cut from the front, so the system prompt
    # and the first turns vanish without an error (seen in its log on 2026-12-24).
    # num_ctx sets the window per request (``options`` of OllamaModel) and becomes the model's context
    # window limit, so context management acts before Ollama cuts.
    num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
    return OllamaModel(_ollama_host(), model_id=info.name, options={"num_ctx": num_ctx})


def _litellm(info: ModelInfo) -> Model:
    # Any provider LiteLLM supports, named in the spec after "litellm/" (for example
    # litellm/gemini/gemini-3.8-flash), with the API key the allowlist entry names in "key"
    # (https://strandsagents.com/docs/user-guide/sdk/model-providers/litellm/, provider ids:
    # https://docs.litellm.ai/docs/providers). Needs the `litellm` extra.
    from strands.models import CacheConfig
    from strands.models.litellm import LiteLLMModel

    return LiteLLMModel(
        client_args={"api_key": _key(info)}, model_id=info.name, cache_config=CacheConfig(strategy="auto")
    )


_BUILDERS: dict[str, Callable[[ModelInfo], Model]] = {
    "openai": _openai,
    "anthropic": _anthropic,
    "bedrock": _bedrock,
    "ollama": _ollama,
    "litellm": _litellm,
}


@cache
def build_model(spec: str) -> Model:
    """Build the ``Model`` for an allowlisted spec, once per process (candidates must be stateless,
    model routing guide, so one instance serves every agent)."""
    info = get_info(spec)
    return _BUILDERS[info.provider](info)


def clear_cache() -> None:
    """Forget built models and the allowlist (tests, or after changing credentials)."""
    build_model.cache_clear()
    _read_allowlist.cache_clear()


INVOCATION_KEY = "model_spec"


class UserChoice:
    """Routing strategy: serve the candidate named in ``invocation_state["model_spec"]``.

    Not ``"model"``: the SDK's tool executor writes ``agent.model`` into ``invocation_state["model"]`` before
    every tool call (strands/tools/executors/_executor.py, kept for backwards compatibility), so a model chosen
    there would be replaced by the router's first candidate after the first tool call.

    After a failed call it declines, so the router stops and the model's own error reaches the caller:
    a conversation never moves to another provider without being asked. Same shape as the per-tenant
    strategy of the model routing guide.
    """

    async def select(self, context: RoutingContext, **kwargs: Any) -> RoutingCandidate | None:
        if context.attempts:
            return None
        name = context.invocation_state.get(INVOCATION_KEY)
        for candidate in context.candidates:
            if candidate.name == name:
                return candidate
        raise ModelUnavailable(f"{name!r} is not available here")


def build_router() -> ModelRouter:
    """A router over every usable allowlisted model, local ones first.

    ``agent.model`` is the first candidate and context estimation uses it, so the model with the smallest
    window goes first: here that is the open-weights model on your hardware (``kind: local``)
    (https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/#work-within-current-limits).
    """
    models = load_allowlist()[1]
    ollama = _ollama_models() if any(m.provider == "ollama" for m in models) else set()
    usable = [info for info in models if is_available(info, ollama)]
    usable.sort(key=lambda info: info.kind != "local")  # stable: allowlist order within each group
    if not usable:
        raise ModelUnavailable("no allowlisted model has a usable credential or host")
    return ModelRouter(
        [RoutingCandidate(build_model(i.spec), name=i.spec) for i in usable], strategy=UserChoice()
    )
