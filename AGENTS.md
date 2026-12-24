# AGENTS.md

Sample: one Strands harness agent whose model, memory backend and tool pool are swapped
without losing the conversation, runnable on a laptop, in a fully open-source stack, in AWS
Lambda and in Amazon Bedrock AgentCore. Full design and phase order in `PLAN.md`; read it
before changing scope.

## Layout

Numbered folders in reading and deploy order; full tree and the reason for each piece in
`docs/ARCHITECTURE.md`.

- `01-agent/`: the agent. Python package `model_swap/` (registry, secrets, state, runner, agent
  builder), `packs/<name>/` (instructions, `tools/`, `skills/`), `tests/`.
- `02-web/`: static UI, no build step.
- `03-open-source/`: `01-native-box`, `02-docker-compose`, `03-kubernetes`, `04-opentofu`.
- `04-aws/`: CDK stacks `01-base`, `02-lambda`, `03-agentcore`, `04-extras`.
- `05-evals/`: experiments and `METHODOLOGY.md`.

## Commands

- Setup: `uv venv --python 3.13 .venv && uv pip install -e ".[dev]"` (from the repo root).
- Tests: `pytest` from the repo root (config in `pyproject.toml`; `01-agent/tests`).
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
