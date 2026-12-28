"""Credentials never reach a log line or the browser. Fake keys are built at runtime (gitleaks)."""

import io
import logging
import threading

from conftest import FakeModel, collect
from model_swap import runner, secrets

FAKE_KEY = "sk-" + "x" * 8 + "Y" * 24  # shaped like a provider key, built so no literal key is in the repo


def _capture(logger_name: str) -> tuple[logging.Logger, io.StringIO]:
    out = io.StringIO()
    handler = logging.StreamHandler(out)  # added after install, like uvicorn's or the Lambda runtime's
    logger = logging.getLogger(logger_name)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger, out


def test_child_logger_args_dict_args_and_traceback_are_masked():
    secrets.install_log_redaction()
    logger, out = _capture("strands.some.child")
    logger.info("key %s", FAKE_KEY)
    logger.info("key %(k)s", {"k": FAKE_KEY})
    try:
        raise RuntimeError(f"provider said {FAKE_KEY}")
    except RuntimeError:
        logger.exception("failed")
    text = out.getvalue()
    assert FAKE_KEY not in text
    assert text.count("***") >= 3


def test_plain_args_are_kept_for_formatters_that_read_them():
    """uvicorn's access formatter unpacks record.args (five values); masking must not empty them."""
    secrets.install_log_redaction()
    logger, _out = _capture("uvicorn.access.test")
    record = logger.makeRecord(
        logger.name,
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1", "POST", f"/invocations?k={FAKE_KEY}", "1.1", 200),
        None,
    )
    client, method, path, version, status = record.args
    assert (client, method, version, status) == ("127.0.0.1:1", "POST", "1.1", 200)
    assert FAKE_KEY not in path and FAKE_KEY not in record.getMessage()


def test_resolved_secret_of_any_shape_is_masked(monkeypatch):
    value = "plain-" + "z" * 20
    monkeypatch.setenv("OPENAI_API_KEY", value)
    assert secrets.get_secret("OPENAI_API_KEY") == value
    assert value not in secrets.redact(f"echo {value}")


def test_tool_input_is_redacted_and_result_is_redacted_before_it_is_cut():
    message = {
        "content": [
            {"toolUse": {"toolUseId": "t1", "name": "x", "input": {"nested": [f"use {FAKE_KEY}"]}}},
            {"toolResult": {"toolUseId": "t1", "content": [{"text": "a" * 1990 + FAKE_KEY}]}},
        ]
    }
    use, result = runner._blocks(message)
    assert FAKE_KEY not in str(use["input"])
    assert FAKE_KEY[:10] not in result["text"]  # cut after masking, so no key prefix survives the cut


def test_key_split_across_stream_chunks_is_masked():
    redactor = runner._TextRedactor()
    half = len(FAKE_KEY) // 2
    out = redactor.feed(f"here: {FAKE_KEY[:half]}") + redactor.feed(f"{FAKE_KEY[half:]} done")
    out += redactor.flush()
    assert FAKE_KEY not in out and FAKE_KEY[:half] not in out
    assert out == "here: *** done"


class SlowModel(FakeModel):
    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        for _ in range(200):
            yield {"contentBlockDelta": {"delta": {"text": "word "}}}
            await __import__("asyncio").sleep(0.01)
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}


async def test_turn_deadline_cancels_the_turn(fakes, monkeypatch):
    spec = "openai/gpt-6-luna"
    fakes[spec] = SlowModel(spec)
    monkeypatch.setenv("TURN_DEADLINE_SECONDS", "0.2")
    events = await collect("s1", "go", "toolbox", spec)
    assert next(e for e in events if e["type"] == "result")["stop_reason"] == "cancelled"
    assert threading.active_count() < 50  # the timer thread ends with the turn
