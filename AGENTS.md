# AGENTS.md

Sample: one Strands harness agent whose model, memory backend and tool pool are swapped
without losing the conversation, runnable on a laptop, in a fully open-source stack, in AWS
Lambda and in Amazon Bedrock AgentCore. Full design and phase order in `PLAN.md`; read it
before changing scope.

## Layout

- `agent/`: the agent itself. `agent.json` is the Strands harness portable definition;
  `build_agent.py` turns it into a `strands.Agent` plus per-target storage overrides;
  `tools/` (Toolbox mode), `skills/` (Builder mode), `packs/travel/` (default domain pack).
- `core/`: `registry.py` (models as `provider/name`, availability booleans only),
  `swap.py` (three model-switch mechanisms), `state.py` (session and memory backends from
  environment variables), `metrics.py` (tokens, latency, estimated cost), `security.py`
  (allowlist, caps, Cedar policy).
- `open-source/`: level 0 native + Strands Box, level 1 Docker Compose, level 2 Kubernetes,
  level 3 OpenTofu. `web/`: React + Vite UI. `aws/`: CDK stacks `00-base`, `01-lambda`,
  `02-agentcore`, `03-self-hosted-model`. `evals/`: strands-evals experiments. `tests/`.

## Commands

- Setup: `uv venv --python 3.13 .venv && uv pip install -e ".[dev]"` (from the repo root).
- Tests: `uv run pytest` (no network; uses `FakeModel`).
- Secrets scan: `gitleaks detect --source . --redact` (runs in pre-commit too).
- Per-track run and deploy commands live in each track's README once the track exists.

## Conventions

- Python 3.13, pinned dependencies, `ruff` for lint and format.
- Credentials come only from environment variables (local `.env`, Docker secrets, Strands Box
  routes, AWS Secrets Manager). Never in code, logs, traces, the browser payload, or this file.
- Model ids reach the server only through the allowlist in `core/registry.py`.
- "Open source model" means open weights running on infrastructure you control (Ollama,
  self-hosted vLLM). Bedrock models are labeled "managed".
- Repository text is English; the owner's conversation is Spanish.
- `.scratch/` and `.probe-venv/` at the workspace root are build-sandbox scratch, not part of
  the repository.

## State

- Phase 0 (skeleton, governance, gitleaks, pre-commit) done.
- Phases 1 to 8 pending; see `PLAN.md`.
