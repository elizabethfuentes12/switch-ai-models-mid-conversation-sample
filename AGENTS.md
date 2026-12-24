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
- Tests: `pytest` from the repo root (config in `pyproject.toml`; `01-agent/tests`). They use a
  `FakeModel` and open no network connection.
- Real-provider smoke (opt-in, costs cents): `python 01-agent/tests/smoke_openai.py [anthropic]`
  with `OPENAI_API_KEY` set (and `ANTHROPIC_API_KEY` for `anthropic`).
- Lint and format: `ruff check --fix 01-agent && ruff format 01-agent`.
- Use another pack with no code change: `AGENT_PACK_DIR=/path/to/pack` (same shape as
  `01-agent/packs/travel`: `instructions.md`, `tools/*.py`, `skills/<name>/SKILL.md`).
- Secrets scan: `gitleaks detect --source . --redact` (runs in pre-commit too).
- Per-track run and deploy commands live in each track's README once the track exists.

## Conventions

- Python 3.13, pinned dependencies, `ruff` for lint and format.
- Credentials come only from environment variables (local `.env`, Docker secrets, Strands Box
  routes, AWS Secrets Manager). Never in code, logs, traces, the browser payload, or this file.
- Model ids reach the server only through the allowlist in `model_swap/registry.py`.
- "Open source model" means open weights running on infrastructure you control (Ollama,
  self-hosted vLLM). Bedrock models are labeled "managed".
- Switching the model is `agent.model = build_model(spec)` and nothing else; do not add routers,
  middleware or a second history store. `run_turn` in `runner.py` is the only entry point the
  adapters call.
- Builder mode has no `shell` on purpose (host shell risk); see `docs/ARCHITECTURE.md`.
- Tests must not contain literal strings shaped like API keys (gitleaks flags them); build fake
  keys at runtime. Run `gitleaks detect --source . --redact` and read its exit code before committing.
- Repository text is English; the owner's conversation is Spanish.
- `.scratch/` and `.probe-venv/` at the workspace root are build-sandbox scratch, not part of
  the repository.

## State

- Phase 0 (skeleton, governance, gitleaks, pre-commit) done.
- Phase 1 (agent, runner, tests) done: `pytest` 30 passed; real OpenAI runs verified the model
  switch, per-model tokens and cost, builder and sdk modes, and a new tool and skill picked up
  from a copied pack. Not verified: Anthropic (no key in the build session), Docker, AWS.
- Skill loading is model-dependent (see the measured table in `docs/ARCHITECTURE.md`).
- Phases 2 to 8 pending; see `PLAN.md`.
