"""Allowlist, credential handling and backend selection. No network."""

import json

import pytest
from model_swap import registry, state
from model_swap.secrets import get_secret, redact

SECRET = "sk-test-" + "ab12" * 8  # built at runtime: a fake key, not a literal


def test_unlisted_model_is_rejected():
    with pytest.raises(registry.ModelNotAllowed):
        registry.get_info("openai/not-in-the-list")
    with pytest.raises(registry.ModelNotAllowed):
        registry.build_model("openai/not-in-the-list")


def test_allowlist_file_replaces_the_default(monkeypatch, tmp_path):
    custom = tmp_path / "models.json"
    custom.write_text(json.dumps({"models": [{"spec": "openai/only-this", "kind": "api"}]}))
    monkeypatch.setenv("MODEL_ALLOWLIST_FILE", str(custom))
    assert registry.get_info("openai/only-this").spec == "openai/only-this"
    with pytest.raises(registry.ModelNotAllowed):
        registry.get_info("openai/gpt-6-luna")


def test_litellm_entry_uses_the_key_it_names(monkeypatch, tmp_path):
    """Any LiteLLM provider: the allowlist entry names its key; no provider name is in the code."""
    pytest.importorskip("litellm")
    custom = tmp_path / "models.json"
    spec = {"spec": "litellm/gemini/gemini-x", "kind": "api", "key": "GEMINI_API_KEY"}
    custom.write_text(json.dumps({"models": [spec, {"spec": "litellm/mistral/m", "kind": "api"}]}))
    monkeypatch.setenv("MODEL_ALLOWLIST_FILE", str(custom))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    info = registry.get_info("litellm/gemini/gemini-x")
    assert registry.is_available(info) is False
    with pytest.raises(registry.ModelUnavailable, match="GEMINI_API_KEY"):
        registry.build_model(info.spec)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    assert registry.is_available(info) is True
    assert registry.build_model(info.spec).config["model_id"] == "gemini/gemini-x"
    assert registry.is_available(registry.get_info("litellm/mistral/m")) is False  # no "key": never usable
    assert SECRET not in json.dumps(registry.public_listing())


def test_missing_credential_is_unavailable_not_a_crash():
    info = registry.get_info("openai/gpt-6-luna")
    assert registry.is_available(info) is False
    with pytest.raises(registry.ModelUnavailable, match="OPENAI_API_KEY"):
        registry.build_model("openai/gpt-6-luna")
    with pytest.raises(registry.ModelUnavailable, match="ANTHROPIC_API_KEY"):
        registry.build_model("anthropic/claude-haiku-5-5")


def test_placeholder_key_counts_as_unset(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "REPLACE_ME")
    assert get_secret("OPENAI_API_KEY") is None


def test_public_listing_never_contains_a_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    listing = registry.public_listing()
    assert SECRET not in json.dumps(listing)
    openai = next(m for m in listing if m["spec"] == "openai/gpt-6-luna")
    assert openai["available"] is True  # a boolean, not the value
    assert set(openai) == {"spec", "label", "provider", "kind", "available", "show_tokens"}


def test_local_models_hide_tokens():
    by_spec = {m["spec"]: m for m in registry.public_listing()}
    assert by_spec["ollama/qwen3:4b"]["show_tokens"] is False
    assert by_spec["openai/gpt-6-luna"]["show_tokens"] is True
    assert by_spec["bedrock/us.amazon.nova-2-lite-v1:0"]["kind"] == "managed"


def test_redact_masks_resolved_keys_and_key_shapes(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    get_secret("OPENAI_API_KEY")
    assert SECRET not in redact(f"error calling api with {SECRET}")
    assert "sk-proj-abcdefghijklmnopqrstuvwxyz" not in redact("key sk-proj-abcdefghijklmnopqrstuvwxyz")


@pytest.mark.parametrize("var,value", [("SESSION_STORE", "redis"), ("MEMORY_STORE", "postgres")])
def test_unknown_backend_fails_with_the_supported_list(monkeypatch, var, value):
    monkeypatch.setenv(var, value)
    with pytest.raises(state.BackendConfigError, match="supported"):
        state.session_backend() if var == "SESSION_STORE" else state.memory_backend()


def test_aws_backend_without_settings_names_the_missing_variable(monkeypatch):
    monkeypatch.setenv("SESSION_STORE", "dynamodb")
    with pytest.raises(state.BackendConfigError, match="STATE_DYNAMODB_TABLE"):
        state.session_manager("u1", "s1")


async def test_user_choice_serves_the_named_candidate_and_declines_after_a_failure(fakes):
    from model_swap.registry import RoutingCandidate, UserChoice
    from strands.models import RoutingContext

    a = RoutingCandidate(registry.build_model("openai/gpt-6-luna"), name="openai/gpt-6-luna")
    b = RoutingCandidate(registry.build_model("ollama/qwen3:4b"), name="ollama/qwen3:4b")

    def context(attempts, model):
        return RoutingContext(
            candidates=[a, b],
            messages=[],
            tool_specs=None,
            system_prompt=None,
            invocation_state={registry.INVOCATION_KEY: model},
            attempts=attempts,
        )

    strategy = UserChoice()
    assert await strategy.select(context([], "ollama/qwen3:4b")) is b
    assert await strategy.select(context([object()], "ollama/qwen3:4b")) is None
    with pytest.raises(registry.ModelUnavailable):
        await strategy.select(context([], "bedrock/x"))


def test_router_puts_local_models_first(fakes):
    router = registry.build_router()
    assert router.candidates[0].name == "ollama/qwen3:4b"
