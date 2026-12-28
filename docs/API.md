# API contract

Every deployment exposes the same two routes, so the web UI and `01-agent/tests/live_swap.py`
work against all of them unchanged. Two routes because Amazon Bedrock AgentCore Runtime serves
only `POST /invocations` and `GET /ping`; the other targets use the same shape instead of adding
routes AgentCore cannot have. The dispatch lives in one place, `01-agent/model_swap/api.py`;
each adapter only parses the body, reads the user from its own authentication and serializes the
events.

## What routes does a deployment serve?

| Route | Body | Answer |
|---|---|---|
| `GET /ping` | none | `{"status": "healthy"}` |
| `POST /invocations` | JSON object, `action` below | wire events |

## How does each target return the events?

| Target | Adapter | Events as |
|---|---|---|
| Open source (`03-open-source/`: laptop and Lambda MicroVMs) | FastAPI | SSE: `Content-Type: text/event-stream`, one `data: <event JSON>` line per event |
| AWS Lambda (`04-aws/02-lambda`) | `handler.py`, a plain `def handler(event, context)` behind an API Gateway REST API (Lambda proxy integration, buffered) | one JSON document `{"events": [...]}` with `Content-Type: application/json`, sent when the turn ends |
| AWS AgentCore (`04-aws/03-agentcore`) | AgentCore Runtime entrypoint | SSE |

A client reads the `Content-Type` and handles both.

Lambda does not stream because the [Strands Lambda guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
does not, and its note at the top sends streaming workloads to Fargate. A buffered REST integration
times out at 29 s ([API Gateway quotas](https://docs.aws.amazon.com/apigateway/latest/developerguide/limits.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)),
so the Lambda stack cancels a turn at 25 s (`TURN_DEADLINE_SECONDS`): the answer is still
`200` with the events so far and a `result` whose `stop_reason` is `cancelled`, not a 504.

## Which user does a request belong to?

The adapter sets the user, never the body. Conversations and memory are scoped to it.

| Target | Where the user comes from |
|---|---|
| FastAPI | the single user `local` on a laptop; in a Lambda MicroVM the owner the lifecycle hook sets once from the Cognito `sub` the broker passes in the run hook payload (until then turns get 503). The MicroVM endpoint accepts only the token the broker issued for that user |
| Lambda | the `sub` claim that the API Gateway Cognito authorizer puts in the proxy event; no `sub`, `401` |
| AgentCore | the `sub` of the Cognito access token in the `Authorization` header, which the runtime forwards because the stack allowlists it; no `sub`, one `error` event |

## Actions

| `action` | Other fields | Events |
|---|---|---|
| `turn` (default) | `session_id` (1-64 of `A-Za-z0-9_-`), `prompt` (max `MAX_PROMPT_CHARS`, default 4000), `mode` (`toolbox`, `builder`, `sdk`; default `toolbox`), `model` (an allowlisted spec; default the server default) | `model_switched`?, `text`*, `tool_use`*, `tool_result`*, `result`, `metrics` |
| `models` | none | one `models`: `default` and the browser-safe allowlist (spec, label, provider, kind, `available`, `show_tokens`) |
| `agent` | `mode` | one `agent`: the live agent's `tools` and the pack's `skills` (name and description each) |

A session keeps its mode; a mode change needs a new `session_id`.

## What happens when something fails?

Any failure is one `error` event, never a stack trace. The message depends on who caused it:

| Cause | `message` |
|---|---|
| Invalid input (bad field, unknown or unavailable model, mode change in a session, a session already running a turn) | a sentence written by the server, with credentials masked |
| An error while the model runs the turn | `<model> failed (<ExceptionType>); the details are in the server log`. Provider and AWS text (ARNs, request ids, URLs) stays in the log |
| Any other server error (missing pack, storage setting) | `the server could not handle this request; the details are in its log` |

Before the body reaches `api.handle`, the transport may reject it: FastAPI answers 413 for a body
over 16 KB and 422 for a body that is not JSON; the Lambda handler answers the same two codes with
`{"error": ...}`; API Gateway answers 401 or 403 before the handler runs. The AgentCore runtime
documents its own limits in its service guide, and Strands Box errors reach the browser as a
generic message ([04-aws/README.md](../04-aws/README.md)).

## How long can a turn run?

Every turn is bounded, as the [production guide](https://strandsagents.com/docs/user-guide/sdk/deploy/operating-agents-in-production/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)
("Execution Limits") asks. `AGENT_MAX_TURNS` (default 25) limits the model turns of one invocation.
`TURN_DEADLINE_SECONDS`, when set, cancels the turn at that wall-clock time and the stream ends with
`stop_reason: "cancelled"`.

| Target | `TURN_DEADLINE_SECONDS` | Why |
|---|---|---|
| FastAPI | unset locally and in the MicroVM image | no host deadline is set; a MicroVM limit on one request was not checked |
| Lambda | 25 | the buffered integration times out at 29 s |
| AgentCore | 270 inside Strands Box | the runtime ends a synchronous request after 15 minutes; the Box process is killed 10 s after the deadline |

## Turn events

| `type` | Fields |
|---|---|
| `model_switched` | `from`, `to`, `messages_kept` (the history the new model receives) |
| `text` | `text` (a streamed chunk, redacted across chunk boundaries) |
| `tool_use` | `id`, `name`, `input` (redacted) |
| `tool_result` | `id`, `status`, `text` (redacted, then cut to 2000 characters) |
| `result` | `stop_reason` (for example `end_turn`, `cancelled`) |
| `metrics` | `model`, `latency_ms`, `messages`, `context_size`, `show_tokens`; when `show_tokens`: `usage_by_model`, `cost_usd` |

`tool_use.input` and `tool_result.text` reach the browser as the tool produced them, after
redaction. A tool that returns a server path or internal data shows it to the user. Write pack
tools with that in mind.

`model_switched` compares with the model that last answered successfully. The server records it
when a model call succeeds, so a turn that failed does not count as the model that answered.

## What never crosses the boundary

No credential, key name value, secret id or account id is meant to be in an event: `models`
reports `available` as a boolean, and `secrets.redact` masks every credential the server resolved
plus common key shapes (OpenAI and Anthropic keys, AWS access key ids, bearer tokens) in text,
tool inputs, tool results and errors. The same masking covers every log record of the process. It
masks known shapes; it is not a guarantee against every secret a tool could print.
Authentication is the deployment's job (Cognito on AWS); the body carries no token.
