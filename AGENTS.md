# AGENTS.md

Sample: one Strands harness agent whose model, memory backend and tool pool are swapped
without losing the conversation, runnable on a laptop, in a fully open-source stack, in AWS
Lambda and in Amazon Bedrock AgentCore. Full design and phase order in `PLAN.md`; read it
before changing scope.

## Layout

- `docs/ARCHITECTURE.md`: design, diagrams, and the justification of every component.
- `agent/`: `build.py` builds the three agent modes; `packs/<name>/` holds instructions,
  `tools/` (Toolbox) and `skills/` (Builder). The default pack is `travel`.
- `core/`: `registry.py` (allowlisted models, availability booleans), `secrets.py` (the only
  place credentials are read), `state.py` (session and memory backends from env vars),
  `runner.py` (`run_turn`, shared by every adapter), `models.json` (allowlist).
- `open_source/`: FastAPI adapter and the Box, Compose, Kubernetes and OpenTofu recipes.
- `aws/`: CDK stacks `00-base`, `01-lambda`, `02-agentcore`, optional extras.
- `web/`: static UI, no build step. `evals/`, `tests/`.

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
