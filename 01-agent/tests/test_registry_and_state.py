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
        registry.get_info("openai/gpt-4.1-mini")


def test_missing_credential_is_unavailable_not_a_crash():
    info = registry.get_info("openai/gpt-4.1-mini")
    assert registry.is_available(info) is False
    with pytest.raises(registry.ModelUnavailable, match="OPENAI_API_KEY"):
        registry.build_model("openai/gpt-4.1-mini")
    with pytest.raises(registry.ModelUnavailable, match="ANTHROPIC_API_KEY"):
        registry.build_model("anthropic/claude-haiku-4-5-20251001")


def test_placeholder_key_counts_as_unset(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-REPLACE_ME")
    assert get_secret("OPENAI_API_KEY") is None


def test_public_listing_never_contains_a_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    listing = registry.public_listing()
    assert SECRET not in json.dumps(listing)
    openai = next(m for m in listing if m["spec"] == "openai/gpt-4.1-mini")
    assert openai["available"] is True  # a boolean, not the value
    assert set(openai) == {"spec", "label", "provider", "kind", "available", "show_tokens"}


def test_local_models_hide_tokens():
    by_spec = {m["spec"]: m for m in registry.public_listing()}
    assert by_spec["ollama/qwen3:4b"]["show_tokens"] is False
    assert by_spec["openai/gpt-4.1-mini"]["show_tokens"] is True
    assert by_spec["bedrock/us.amazon.nova-pro-v1:0"]["kind"] == "managed"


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


@pytest.mark.parametrize("backend,missing", [("s3", "STATE_S3_BUCKET"), ("dynamodb", "STATE_DYNAMODB_TABLE")])
def test_aws_backend_without_settings_names_the_missing_variable(monkeypatch, backend, missing):
    monkeypatch.setenv("SESSION_STORE", backend)
    with pytest.raises(state.BackendConfigError, match=missing):
        state.session_manager("s1")


def test_describe_labels_the_default_as_ephemeral():
    assert state.describe()["session"] == {"backend": "memory", "ephemeral": True}
