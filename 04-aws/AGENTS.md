# AGENTS.md (04-aws)

AWS track: three independent CDK (Python) apps, one folder each, deployed in order. Region us-east-1.
Full commands, decisions and doc links: `README.md`.

- `01-base/` ModelSwapBase (Cognito, S3 + CloudFront, secrets). `02-lambda/` ModelSwapLambda (`handler.py`,
  `lambda_stack.py`). `03-agentcore/` ModelSwapAgentCore (`entrypoint.py`, `agentcore_stack.py`; `box_runner.py` = trusted side that
  writes `box.toml` + `policy.dw` per request and starts Strands Box, `box_agent.py` = the workload inside Box).
- `scripts/`: `build-lambda-zip.sh [--agentcore]` (zip folder in `build/`, gitignored), `deploy-ui.sh [lambda|agentcore]`,
  `set-provider-keys.py`, `create-test-user.py`, `get-token.py`, `cold-start-check.py`, `agentcore-session-check.py`,
  `check-logs.py`, `browser-check.py`.
- Setup: `uv venv --python 3.13 04-aws/.venv && uv pip install --python 04-aws/.venv/bin/python -r 04-aws/requirements.txt`.
  Synth/deploy: `cd 04-aws/<folder> && AWS_PROFILE=<profile> cdk synth|deploy` (needs the build step first).
- Conventions: cdk-nag AwsSolutions on every app, each suppression with a reason; no account id, key or password in
  code or output (use `scripts/_stack.py` outputs, Secrets Manager); adapters call only `model_swap.api.handle`.
- Gotchas: Lambda zip ships no `opentelemetry*` (the layer provides it); AgentCore zip needs `bin/opentelemetry-instrument`;
  botocore OpenTelemetry instrumentation stays disabled (it puts the access key id in spans); the build resolves the
  pack through `model_swap.agent.pack_dir()`.
- Box gotchas (all hit on the real runtime): policy paths under HOME must be spelled `~/`, so the policy names only the
  workspace; HOME is never a filesystem grant (Box refuses a grant holding a credential store); Linux needs `read`
  beside every `write`; Box owns `OTEL_EXPORTER_OTLP_*` (do not set them in `env`); the anthropic SDK sends
  `Authorization: Bearer`, so the Anthropic route keeps the default header; `monty = false` + `[tool.python3]` for
  real Python. The runtime already runs as uid 991; Box refuses root.
- `BOX=on|off` in the stack switches Box; `BOX_PROBE` must stay `off` outside development.
- State: redeployed with the coding pack and Box on 2026-12-24, gates green (`05-evals/runs/2026-12-24-aws-coding.md`).
  Open: Lambda 504 at 29 s on MCP-heavy turns; Box workspace lost across microVMs without a runtime session header;
  Box cancellation/cleanup checks not done.
