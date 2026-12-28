"""Test doubles. No test in this folder opens a network connection."""

from __future__ import annotations

import copy
from collections.abc import AsyncIterator
from typing import Any

import pytest
from model_swap import registry, runner, state
from strands.models import Model


class FakeModel(Model):
    """A model that answers ``"<name> says hi"`` and records what it was sent.

    ``seen_messages`` is the history the provider would have received, so a test can prove
    that after a switch the new model got the conversation the old one produced.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self.seen_messages: list[list[dict[str, Any]]] = []
        self.seen_system_prompts: list[str] = []

    def update_config(self, **model_config: Any) -> None:  # pragma: no cover - required by Model
        pass

    def get_config(self) -> dict[str, Any]:
        return {"model_id": self.name}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):  # pragma: no cover
        raise NotImplementedError
        yield

    async def stream(
        self, messages, tool_specs=None, system_prompt=None, **kwargs
    ) -> AsyncIterator[dict[str, Any]]:
        self.seen_messages.append(copy.deepcopy(list(messages)))
        self.seen_system_prompts.append(system_prompt or "")
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        yield {"contentBlockDelta": {"delta": {"text": f"{self.name} says hi"}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 10, "outputTokens": 5, "totalTokens": 15},
                "metrics": {"latencyMs": 1},
            }
        }


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """Fresh state per test: no credentials, in-process stores, no memory extraction model."""
    for name in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "AGENT_PACK_DIR",
        "AGENT_SANDBOX",
        "SESSION_STORE",
        "MEMORY_STORE",
        "MEMORY_EXTRACTOR_MODEL",
        "MODEL_ALLOWLIST_FILE",
        "PROVIDER_KEYS_SECRET",
        "AGENT_MCP_CONFIG",
        "MCP_GATEWAY_URL",
        "AGENT_PACK_TOOLS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MEMORY_STORE", "none")
    # The generic tests use the travel pack (no mcp.json); AGENT_MCP=off keeps every test offline.
    monkeypatch.setenv("AGENT_PACK", "travel")
    monkeypatch.setenv("AGENT_MCP", "off")
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")  # closed port: no local Ollama is consulted
    monkeypatch.chdir(tmp_path)
    registry.clear_cache()
    runner.reset_cache()
    state._storage.cache_clear()  # fresh in-process stores
    yield
    registry.clear_cache()
    runner.reset_cache()


@pytest.fixture
def fakes(monkeypatch) -> dict[str, FakeModel]:
    """Make every provider builder return a FakeModel named after the spec, one per spec."""
    made: dict[str, FakeModel] = {}

    def build(info: registry.ModelInfo) -> FakeModel:
        return made.setdefault(info.spec, FakeModel(info.spec))

    for provider in list(registry._BUILDERS):
        monkeypatch.setitem(registry._BUILDERS, provider, build)
    monkeypatch.setattr(registry, "is_available", lambda info, ollama_models=None: True)
    monkeypatch.setattr(runner, "is_available", registry.is_available)
    return made


async def collect(session_id: str, prompt: str, mode: str, spec: str) -> list[dict[str, Any]]:
    return [event async for event in runner.run_turn(session_id, prompt, mode, spec)]
