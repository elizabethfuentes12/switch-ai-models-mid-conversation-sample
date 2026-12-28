# Core, local real verification (2026-12-27)

Code state: run before the `model_spec` fix of the same day. The memory and Ollama failure modes were not re-run on the current core.

Scope: `01-agent/model_swap` in process and the FastAPI adapter, with real OpenAI, Anthropic, Bedrock
(`AWS_PROFILE` set in the shell, `BEDROCK_ENABLED=true`, us-east-1) and Ollama `qwen3:4b`. Pack `coding`. No code
in `model_swap` was changed. Offline suite before and after: `pytest -q` 65 passed; with the new
`test_failed_turns.py` 67 passed, 1 xfailed (strict, see finding 1).

## 1. `live_swap.py`, four providers, three modes, `MEMORY_STORE` unset

`python 01-agent/tests/live_swap.py` (OpenAI, Anthropic, Bedrock Nova 2 Lite, Ollama, one per turn).

| mode | messages kept at turns 2, 3, 4 | codeword on every later model | latency of the Ollama turn | result |
|---|---|---|---|---|
| toolbox | 4, 8, 10 | yes | 42.8 s | pass |
| builder | 4, 8, 10 | yes | 42.5 s | first model did not load a skill |
| sdk | 4, 8, 10 | yes | 14.1 s | pass |

Cost per hosted turn: 0.000424 to 0.007068 USD (Bedrock is the highest).
The builder failure ("the first model did not load a skill") is the model-dependent behavior already noted in
`docs/TOOLS-AND-SKILLS.md`: OpenAI called `programmatic_tool_caller` instead of `skills`. Two reruns of
`--modes builder` loaded the skill and passed (`tools=['skills']`). Over three runs: 2 of 3 load the skill.
Context survived every switch in all three runs.

## 2. `MEMORY_STORE=file`, `SESSION_STORE=file` (`live_core.py memory`)

Fresh state dir under `.scratch/core/`, removed afterwards. User A tells OpenAI a made-up fact in session 1;
agents are shut down (extraction written); then:

| claim | toolbox | sdk |
|---|---|---|
| A, new session, Anthropic: fact recalled | pass | pass |
| B, new session, Bedrock: fact not recalled ("I do not know.") | pass | pass |
| B uses A's session id: starts with 0 messages, does not know the fact | pass | pass |
| A reloads own session from disk (2 messages) | pass | pass |
| files of A and B in separate folders: `memory/user-<A>/personal-facts.md`, `sessions/<A>/...`, `sessions/<B>/...` | pass | pass |

First run of the check had a bug in the check itself (it counted the messages after B's turn, not before);
fixed, rerun green.

## 3. Ollama failures (`live_core.py ollama`)

The check starts its own `ollama serve` on 127.0.0.1:11435 and stops it; the Ollama on 11434 was not touched
and is still running. Mode toolbox.

(a) Ollama down when the session is created: the listing marks it unavailable; choosing it returns one event
`{"type": "error", "message": "'ollama/qwen3:4b' has no credential or host here"}` (from `_validate`, no model
call); the next turn on Anthropic emits `{"type":"model_switched","from":"openai/gpt-6-luna","to":"anthropic/claude-haiku-5-5","messages_kept":2}` and repeats the codeword. Pass.

(b) Ollama up, answers turn 1; OpenAI turn 2 recalls the codeword (`messages_kept` 2); Ollama stopped; choosing
it returns the same single `error` event as in (a) (the 0.6 s `/api/tags` probe in `registry.is_available` runs
before every turn); Bedrock turn 4 keeps the context (`messages_kept` 4). Pass. In one earlier run, turn 1 on
the freshly started Ollama returned an error and the chain failed after it; I did not capture its text and it
did not repeat in the next run (turn 1 took 9.0 s). Cause not established; the first turn on a freshly started
Ollama may be slow or fail while the model loads (a new-session turn took 117 s in the run before).

(b2) Ollama listed but its chat call fails (a stub server lists `qwen3:4b` and answers 500 to chat, the case
the probe cannot catch). Events seen by the caller:
`{"type":"model_switched","from":"openai/gpt-6-luna","to":"ollama/qwen3:4b","messages_kept":2}` then
`{"type":"error","message":"ResponseError: model runner has unexpectedly stopped (status code: 500)"}`
(no `result`, no `metrics`). The next turn on Anthropic keeps the context. Pass for the error and the context;
see finding 1.

(c) Ollama started after the session was created: the session's router was built without it, so choosing it in
that session gives `{"type":"model_switched","from":"anthropic/claude-haiku-5-5","to":"ollama/qwen3:4b","messages_kept":4}`
then `{"type":"error","message":"ModelUnavailable: 'ollama/qwen3:4b' is not available here"}`. The error does
reach the caller. A new session offers Ollama and answers (`OK`, 117 s on the cold model). The old session
works again on OpenAI with the context, but see finding 1.

### Finding 1 (bug, not patched): a failed turn is recorded as the model that answered

`01-agent/model_swap/runner.py` lines 166 to 174: `agent.state.set(_LAST_MODEL_KEY, model_spec)` and the
`model_switched` event run before the model has answered. In (b2) and (c) the failing model stays recorded as
the last one, so the next turn reports `model_switched` with `"from": "ollama/qwen3:4b"` although Ollama never
answered. Observed: `{"type":"model_switched","from":"ollama/qwen3:4b","to":"openai/gpt-6-luna","messages_kept":5}`.
The failed prompt also stays in the history (messages 4 to 5 in (c), 2 to 3 in (b2)): two user messages in a row.
OpenAI, Anthropic and Bedrock accepted that in these runs. The caller also gets a `model_switched` event in the
same stream as the error. Suggested fix: set the state and emit the event after the first model event, or restore
the previous value in the `except` (and drop the dangling user message).
Regression test: `01-agent/tests/test_failed_turns.py::test_failed_turn_is_not_recorded_as_the_model_that_answered`
(`xfail(strict=True)`: it fails the suite when the bug is fixed, so the marker gets removed).

### Finding 2 (design limit): a session's candidates are fixed when its agent is built

`registry.build_router()` runs in `build_agent`; the agent stays in `runner._CACHE`. A provider that comes up
later is offered by `/models` and passes `_validate`, but fails inside the router until the session leaves the
cache (a new session id, a restart or eviction). The error text `ModelUnavailable: '...' is not available here`
does not say that. Test: `test_model_that_appears_after_the_session_started_is_an_error_event`.

## 4. Unknown, unavailable and malformed input (`live_core.py errors`)

Every case returned exactly one event of type `error` and no model call:

| input | message |
|---|---|
| model not in allowlist (`openai/not-a-model`, `gpt`) | `model '...' is not in the allowlist` |
| model without credential (empty `ANTHROPIC_API_KEY`) | `'anthropic/claude-haiku-5-5' has no credential or host here` |
| user id `a/b`, `../x`, empty, 129 characters | `user id must be 1-128 characters of letters, digits, '-' or '_'` |
| session id `a/b` | `session_id must be 1-64 characters of letters, digits, '-' or '_'` |
| mode `nope` | `mode must be one of ('toolbox', 'builder', 'sdk')` |
| empty prompt, prompt over `MAX_PROMPT_CHARS` | `prompt is empty`, length message |
| same session id in another mode | `session runs in mode 'toolbox'; use a new session id for 'sdk'` |
| body not an object, `model` not a string | `body must be a JSON object`, `model must be a string` |

## 5. FastAPI server (`uvicorn --app-dir 03-open-source/server app:app` on a free 127.0.0.1 port, curl)

- `GET /ping`: 200 `{"status":"healthy"}`.
- `POST /invocations {"action":"models"}`: `data:` event with the default and the listing.
- One session (`http-1`, toolbox), codeword told to OpenAI, then Anthropic, Bedrock, Ollama, OpenAI: each
  stream starts with `model_switched` (`messages_kept` 2, 4, 6, 8), text arrives as many small `text` events,
  ends with `result` and `metrics`; every later model repeated `KELP-204`, Ollama included (latency 16.6 s,
  `show_tokens:false`). Content type `text/event-stream; charset=utf-8`; `: ping` keepalive comments appear
  during the slow Ollama turn.
- Errors: unknown model, bad mode and array body are HTTP 200 with one `error` event; invalid JSON is HTTP 422
  (`application/json`, FastAPI's own); a 20,000-character body is HTTP 413.
- Server stopped; the log held no key shape. Port 11434 Ollama still running.

## Not verified

- Strands Box. MCP servers were on only in the three `live_swap.py` runs (default); `live_core.py` and the server run used `AGENT_MCP=off`.
- `MEMORY_STORE=memory` and `dynamodb`, `SESSION_STORE=dynamodb`.
- The cause of the one unexplained Ollama turn-1 error in (b).
- Concurrent turns on the same session, and the cache eviction under load.
- Bedrock `usage_by_model` reported `inputTokens: 0` next to `totalTokens: 3785` (cache accounting); not
  investigated.

## Commands

```
export AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 BEDROCK_ENABLED=true; unset MEMORY_STORE
.venv/bin/python 01-agent/tests/live_swap.py
.venv/bin/python 01-agent/tests/live_core.py memory | ollama | errors
.venv/bin/uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port <free-port>
.venv/bin/pytest -q
```
