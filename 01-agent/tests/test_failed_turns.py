"""A turn that fails must not break the conversation. FakeModel, no network.

Found by the real Ollama checks in ``05-evals/runs/2026-12-27-core-local.md`` (``live_core.py ollama``).
"""

from conftest import FakeModel, collect
from model_swap import registry, runner

A, B = "openai/gpt-6-luna", "ollama/qwen3:4b"


class FailingModel(FakeModel):
    """Listed and built, but every call fails, like an Ollama that answers 500."""

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        raise RuntimeError("model runner has unexpectedly stopped (status code: 500)")
        yield


def kinds(events):
    return [e["type"] for e in events]


async def test_model_that_appears_after_the_session_started_is_an_error_event(fakes, monkeypatch):
    """The router's candidates are fixed when the session's agent is built (Ollama started later)."""

    def only_a(info, ollama_models=None):
        return info.spec == A

    monkeypatch.setattr(registry, "is_available", only_a)
    monkeypatch.setattr(runner, "is_available", only_a)
    await collect("s1", "My codeword is TIDEPOOL", "toolbox", A)

    monkeypatch.setattr(
        registry, "is_available", lambda info, ollama_models=None: True
    )  # the model comes up afterwards
    monkeypatch.setattr(runner, "is_available", lambda info, ollama_models=None: True)
    events = await collect("s1", "codeword?", "toolbox", B)
    assert kinds(events)[-1] == "error"
    assert "not available here" in events[-1]["message"]

    events = await collect("s1", "codeword?", "toolbox", A)  # the conversation goes on
    assert "error" not in kinds(events)
    assert "TIDEPOOL" in str(fakes[A].seen_messages[-1])


async def test_failing_model_gives_an_error_event_and_the_next_model_keeps_the_context(fakes):
    fakes[B] = FailingModel(B)
    await collect("s1", "My codeword is TIDEPOOL", "toolbox", A)
    events = await collect("s1", "codeword?", "toolbox", B)
    assert kinds(events)[-1] == "error"
    # The provider's own text stays in the server log; the browser gets the model and the error type.
    assert "status code" not in events[-1]["message"] and "RuntimeError" in events[-1]["message"]
    assert "result" not in kinds(events)

    events = await collect("s1", "codeword again?", "toolbox", A)
    assert "error" not in kinds(events)
    assert "TIDEPOOL" in str(fakes[A].seen_messages[-1])


async def test_failed_turn_is_not_recorded_as_the_model_that_answered(fakes):
    fakes[B] = FailingModel(B)
    await collect("s1", "hi", "toolbox", A)
    failed = await collect("s1", "again", "toolbox", B)
    assert "error" in kinds(failed)
    events = await collect("s1", "once more", "toolbox", A)
    assert "model_switched" not in kinds(events)  # A answered last, so nothing switched
