# API contract

Every deployment exposes the same two routes, so the web UI and `01-agent/tests/live_swap.py`
work against all of them unchanged. Two routes because Amazon Bedrock AgentCore Runtime serves
only `POST /invocations` and `GET /ping`; the other targets use the same shape instead of adding
routes AgentCore cannot have. The dispatch lives in one place, `01-agent/model_swap/api.py`;
each adapter only parses the body and serializes the events.

## Routes

| Route | Body | Answer |
|---|---|---|
| `GET /ping` | none | `{"status": "healthy"}` |
| `POST /invocations` | JSON object, `action` below | wire events |

How each target returns the events:

| Target | Adapter | Events as |
|---|---|---|
| Open source (`03-open-source/`) | FastAPI | SSE: `Content-Type: text/event-stream`, one `data: <event JSON>` line per event |
| AWS Lambda (`04-aws/02-lambda`) | Lambda handler behind Amazon API Gateway, no FastAPI | one JSON document `{"events": [...]}` |
| AWS AgentCore (`04-aws/03-agentcore`) | AgentCore Runtime entrypoint | SSE |

A client reads the `Content-Type` and handles both.

## Actions

| `action` | Other fields | Events |
|---|---|---|
| `turn` (default) | `session_id` (1-64 of `A-Za-z0-9_-`), `prompt` (max `MAX_PROMPT_CHARS`, default 4000), `mode` (`toolbox`, `builder`, `sdk`; default `toolbox`), `model` (an allowlisted spec; default the server default) | `model_switched`?, `text`*, `tool_use`*, `tool_result`*, `result`, `metrics`, `memory` |
| `models` | none | one `models`: `default` and the browser-safe allowlist (spec, label, provider, kind, `available`, `show_tokens`) |
| `agent` | `mode` | one `agent`: the live agent's `tools` and the pack's `skills` (name and description each) |

Any invalid input, unknown model or failed turn is one `error` event with a redacted `message`,
never a stack trace. Before the body reaches `api.handle`, the transport may reject it: FastAPI
answers 413 for a body over 16 KB and 422 for a body that is not JSON; each AWS adapter
documents its own limits in its README. A session keeps its mode; a mode change needs a new `session_id`.

## Turn events

| `type` | Fields |
|---|---|
| `model_switched` | `from`, `to`, `messages_kept` (the history the new model receives) |
| `text` | `text` (a streamed chunk) |
| `tool_use` | `id`, `name`, `input` |
| `tool_result` | `id`, `status`, `text` (first 2000 characters, redacted) |
| `result` | `stop_reason` |
| `metrics` | `model`, `latency_ms`, `messages`, `context_size`, `show_tokens`; when `show_tokens`: `usage_by_model`, `cost_usd` |
| `memory` | `session` and `memory`: `backend`, `ephemeral` |

## What never crosses the boundary

No credential, key name value, secret id or account id is ever in an event: `models` reports
`available` as a boolean, and `secrets.redact` masks every credential the server resolved plus
common key shapes in text, tool results and errors. Authentication is the deployment's job
(Cognito on AWS); the body carries no token.
