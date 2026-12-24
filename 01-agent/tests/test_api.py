"""api.handle: the contract every adapter serializes. FakeModel, no network."""

import pytest
from model_swap import api


async def events(body):
    return [e async for e in api.handle(body)]


async def test_turn_is_the_default_action(fakes):
    out = await events({"session_id": "s1", "prompt": "hi", "model": "openai/gpt-6-luna"})
    assert "".join(e["text"] for e in out if e["type"] == "text") == "openai/gpt-6-luna says hi"


async def test_models_lists_the_allowlist_without_credentials(fakes, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x" * 24)
    (out,) = await events({"action": "models"})
    assert out["type"] == "models" and out["default"] == "openai/gpt-6-luna"
    assert "x" * 24 not in str(out)


async def test_agent_describes_a_mode(fakes):
    (out,) = await events({"action": "agent", "mode": "builder"})
    assert out["type"] == "agent" and [s["name"] for s in out["skills"]] == ["budget-check", "trip-itinerary"]


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ([], "JSON object"),
        ({"action": "delete"}, "action must be"),
        ({"prompt": "hi"}, "session_id must be a string"),
        ({"session_id": "s1", "prompt": 3}, "prompt must be a string"),
        ({"action": "agent", "mode": "shell"}, "mode must be one of"),
    ],
)
async def test_bad_input_is_one_error_event(fakes, body, fragment):
    (out,) = await events(body)
    assert out["type"] == "error" and fragment in out["message"]
