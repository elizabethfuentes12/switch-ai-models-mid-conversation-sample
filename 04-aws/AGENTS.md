# AGENTS.md (04-aws)

AWS track: three independent CDK (Python) apps, one folder each, deployed in order. Region us-east-1.
Full commands, decisions and doc links: `README.md`.

- `01-base/` ModelSwapBase (Cognito, S3 + CloudFront, secrets). `02-lambda/` ModelSwapLambda (`handler.py`,
  `lambda_stack.py`). `03-agentcore/` ModelSwapAgentCore (`entrypoint.py`, `agentcore_stack.py`).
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
- State: deployed and verified 2026-12-24 (see `05-evals/runs/2026-12-24-aws-*.md`). `core-patch-last-model.diff` is a
  proposed change to `01-agent` that the deployed build includes.
