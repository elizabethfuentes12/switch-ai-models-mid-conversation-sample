# Lambda response streaming and shared MCP connections (2026-12-26)

> **Superseded.** This run tested a design that no longer exists: API Gateway `response_transfer_mode=STREAM`, the
> Lambda Web Adapter layer, `server.py`, `run.sh` and `scripts/long-turn-check.py` were removed. The Lambda is now a
> plain buffered `handler.py` (one JSON document, 29 s function timeout, turns cancelled at 25 s), because the
> [Strands Lambda guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/) does not stream
> and sends streaming workloads to Fargate. The numbers below are kept as evidence of that experiment only and do not
> describe the current code. The shared-MCP-connections section also no longer applies: MCP connections are per agent.


Changes: API Gateway REST `response_transfer_mode=STREAM` + the AWS Lambda Web Adapter layer (arm64, v30) +
`04-aws/02-lambda/server.py` (bare ASGI app, uvicorn, no web framework) started by `run.sh` under
`opentelemetry-instrument`; function and integration timeout 5 minutes. MCP clients are built once per process
and shared by every agent (`agent._mcp_clients`), with `auto_reconnect` in `mcp.json`.

## Shared MCP connections (local, real providers)

```text
agent 0: build 4.78s, tools 11      <- first agent connects to the three servers
agent 1: build 0.01s, tools 11
agent 2: build 0.00s, tools 11
three sessions at once (sdk, toolbox, builder) over the same clients: all answered, 3.2 to 4.0 s
```

## Lambda gate

| Check | Result |
|---|---|
| Call without a token | 401 |
| `GET /ping` with a token | 200 (5.3 s, the cold start) |
| Chunks arrive while the model writes | text chunks about 20 ms apart; first event of a turn 1.4 to 3 s |
| Nine turns that call DeepWiki and Context7 (3 per mode) | 9 of 9 answered `200`, slowest 27.6 s (before: 5 of 9 returned `504` at 29.3 s) |
| One turn that makes five DeepWiki calls in a row (`scripts/long-turn-check.py`) | `HTTP 200, 143 events, first tool result at 17.2 s, total 70.8 s` (an earlier run: 50.8 s). A buffered integration cuts at 29 s |
| `live_swap.py --url` with `openai/gpt-6-luna`, `anthropic/claude-haiku-5-5`, `bedrock/us.amazon.nova-2-lite-v1:0`, `bedrock/openai.gpt-oss-120b-1:0`, three modes | `OK: context survived every model switch` |
| New execution environment (`cold-start-check.py`) | `OK: history survived a cold start`, answered in 9.2 s including init |
| Traces (`/model-swap/lambda/spans`, last hour) | `gen_ai.request.model`: claude-haiku-5-5 106, gpt-6-luna 11, nova-2-lite 8, gpt-oss-120b 6; tool spans present |
| Keys in logs (`check-logs.py`, 840 events, function and spans groups) | 0 hits |
| Browser (Chrome, Cognito sign-in), three models | `04-aws/screenshots/lambda-stream-ui.png`: 8 messages kept at the last switch, MCP tools listed |

## What failed on the way

- First deploy: `502`. The adapter replaces the managed runtime, so `/opt/python` was not on `PYTHONPATH` and
  `opentelemetry-instrument` could not import its package. `run.sh` now exports it, as the ADOT wrapper did.
- The ADOT wrapper (`/opt/otel-instrument`) and the adapter both need `AWS_LAMBDA_EXEC_WRAPPER`, so the adapter takes
  it and the app starts under the same `opentelemetry-instrument` command; `aws-lambda` is added to the disabled
  instrumentations because there is no Lambda handler to wrap. Spans are flushed at the end of each request
  because the function is frozen after the response.
- `cold-start-check.py` read only JSON; it now reads SSE too.
