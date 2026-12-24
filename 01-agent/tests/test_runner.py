"""run_turn: the model switch keeps the conversation. FakeModel, no network."""

import pytest
from conftest import collect
from model_swap import runner

A, B = "openai/gpt-6-luna", "openai/gpt-6.2-sol"


def texts(events):
    return "".join(e["text"] for e in events if e["type"] == "text")


def of_type(events, kind):
    return [e for e in events if e["type"] == kind]


async def test_switch_keeps_messages_and_the_new_model_sees_them(fakes):
    first = await collect("s1", "My name is Eli", "toolbox", A)
    assert texts(first) == f"{A} says hi"
    assert not of_type(first, "model_switched")

    second = await collect("s1", "What is my name?", "toolbox", B)
    switched = of_type(second, "model_switched")
    assert switched == [{"type": "model_switched", "from": A, "to": B, "messages_kept": 2}]
    assert texts(second) == f"{B} says hi"

    # Model B was sent turn 1 (user + assistant from model A) plus the new prompt.
    sent = fakes[B].seen_messages[0]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[0]["content"][0]["text"] == "My name is Eli"
    assert sent[1]["content"][0]["text"] == f"{A} says hi"


async def test_same_model_does_not_emit_a_switch(fakes):
    await collect("s1", "one", "toolbox", A)
    again = await collect("s1", "two", "toolbox", A)
    assert not of_type(again, "model_switched")


async def test_history_survives_losing_the_process_cache(fakes):
    await collect("s1", "My name is Eli", "toolbox", A)
    runner.reset_cache()  # a restart or a Lambda cold start
    events = await collect("s1", "What is my name?", "toolbox", B)
    sent = fakes[B].seen_messages[0]
    assert sent[0]["content"][0]["text"] == "My name is Eli"
    assert len(sent) == 3
    # the previous model travels with the session, so a new process still reports the switch
    (switch,) = of_type(events, "model_switched")
    assert switch["from"] == A and switch["to"] == B


async def test_sessions_do_not_share_history(fakes):
    await collect("s1", "secret of s1", "toolbox", A)
    await collect("s2", "hello", "toolbox", A)
    assert len(fakes[A].seen_messages[-1]) == 1


async def test_metrics_event_carries_tokens_cost_context_and_message_count(fakes):
    events = await collect("s1", "hi", "toolbox", A)
    metrics = of_type(events, "metrics")[0]
    assert metrics["model"] == A and metrics["show_tokens"] is True
    assert metrics["messages"] == 2
    assert metrics["usage_by_model"][0]["totalTokens"] == 15
    assert metrics["context_size"] > 0 and metrics["latency_ms"] >= 0
    assert "cost_usd" in metrics
    assert events[-1]["type"] == "memory"


async def test_local_model_hides_tokens_and_cost(fakes):
    events = await collect("s1", "hi", "toolbox", "ollama/qwen3:4b")
    metrics = of_type(events, "metrics")[0]
    assert metrics["show_tokens"] is False
    assert "usage_by_model" not in metrics and "cost_usd" not in metrics


@pytest.mark.parametrize(
    "sid,prompt,mode,spec,fragment",
    [
        ("s1", "hi", "toolbox", "openai/not-listed", "allowlist"),
        ("s1", "x" * 4001, "toolbox", A, "longer than"),
        ("s1", "   ", "toolbox", A, "empty"),
        ("s1", "hi", "nope", A, "mode must be"),
        ("../etc/passwd", "hi", "toolbox", A, "session_id"),
    ],
)
async def test_invalid_input_is_one_error_event(fakes, sid, prompt, mode, spec, fragment):
    events = await collect(sid, prompt, mode, spec)
    assert [e["type"] for e in events] == ["error"]
    assert fragment in events[0]["message"]
    assert not fakes  # nothing was built for a rejected request


async def test_mode_change_needs_a_new_session_id(fakes):
    await collect("s1", "hi", "toolbox", A)
    events = await collect("s1", "hi", "sdk", A)
    assert events[0]["type"] == "error" and "new session id" in events[0]["message"]
    assert of_type(await collect("s1-sdk", "hi", "sdk", A), "text")


async def test_unavailable_model_keeps_the_old_one(fakes, monkeypatch):
    await collect("s1", "hi", "toolbox", A)
    from model_swap import registry

    def broken(info):
        raise registry.ModelUnavailable("no key")

    monkeypatch.setitem(registry._BUILDERS, "anthropic", broken)
    events = await collect("s1", "hi", "toolbox", "anthropic/claude-sonnet-5-6")
    assert events[0]["type"] == "error"
    assert of_type(await collect("s1", "again", "toolbox", A), "text")


async def test_cache_is_bounded(fakes, monkeypatch):
    monkeypatch.setenv("MAX_CACHED_SESSIONS", "2")
    for i in range(4):
        await collect(f"s{i}", "hi", "toolbox", A)
    assert len(runner._CACHE) == 2


@pytest.mark.parametrize(
    ("mode", "tools", "skills"),
    [
        ("toolbox", {"get_weather", "convert_currency"}, []),
        ("builder", {"skills", "programmatic_tool_caller"}, ["budget-check", "trip-itinerary"]),
        ("sdk", {"get_weather", "convert_currency"}, []),
    ],
)
def test_describe_agent_lists_what_the_mode_gives_the_model(fakes, mode, tools, skills):
    described = runner.describe_agent(mode)
    assert tools <= {t["name"] for t in described["tools"]}
    assert [s["name"] for s in described["skills"]] == skills
    assert "shell" not in {t["name"] for t in described["tools"]}
