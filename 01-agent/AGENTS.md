# AGENTS.md (01-agent)

The agent core: one Strands harness agent per user and session that changes model on every turn
(OpenAI, Anthropic, Amazon Bedrock, Ollama, and other providers through LiteLLM) and keeps the messages. Python 3.13, Strands Agents SDK.
Every deployment adapter (FastAPI, Lambda, AgentCore) calls this package through `api.handle`.

```mermaid
flowchart LR
  A["Adapter: FastAPI, Lambda or AgentCore"] --> B["api.handle(body, user_id)"]
  B --> C["runner.run_turn"]
  C --> D["Agent cache by (user_id, session_id)"]
  D --> E["agent.build_agent: harness or sdk agent"]
  E --> F["ModelRouter + UserChoice"]
  F --> G["Candidates: openai, anthropic, bedrock, ollama, litellm"]
  E --> H["Pack: instructions, tools, skills, mcp.json; or a gateway (AGENT_MCP_CONFIG)"]
  E --> I["Session store per user: memory, file, dynamodb"]
```

## Key files

- `pyproject.toml`, `uv.lock`: the Python project of the whole repo (extras `server`, `aws`, `dev`, `evals`, `litellm`) and the ruff config; the venv is `01-agent/.venv`. Run tools from the repo root with `--project 01-agent` or `--config 01-agent/pyproject.toml`.
- `model_swap/registry.py`: allowlist (`models.json`), builders, `UserChoice`, `build_router()`.
- `model_swap/runner.py`: `run_turn`, limits, redaction, wire events. `api.py` is the contract in `docs/API.md`.
- `packs/<name>/`: `instructions.md`, `tools/*.py`, `skills/<name>/SKILL.md`, optional `mcp.json`.
  Default pack `coding`; `travel` is the second pack and the test fixture.
- `tests/`: offline unit tests; `live_swap.py` and `live_core.py` call real providers; `show_agent.py` is offline.

## Commands

From the repo root:

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server
(cd 01-agent && .venv/bin/pytest)                                  # must pass; FakeModel, no network
01-agent/.venv/bin/ruff check --fix --config 01-agent/pyproject.toml . && 01-agent/.venv/bin/ruff format --config 01-agent/pyproject.toml .  # must be clean
01-agent/.venv/bin/python 01-agent/tests/show_agent.py     # what the model receives per mode
# live check (costs money, needs keys, AWS_PROFILE and BEDROCK_ENABLED handled by the script):
AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 01-agent/.venv/bin/python 01-agent/tests/live_swap.py \
  --models openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,bedrock/openai.gpt-oss-120b-1:0
```

`live_swap.py` takes one model per turn (`--models` or `LIVE_MODELS`); its default chain ends in Ollama.
`live_core.py ollama` needs the `ollama` binary and starts its own server on port 11435.

## Environment variables that matter

`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, the key a `litellm/...` entry names in `key` (all also from `PROVIDER_KEYS_SECRET`), `BEDROCK_ENABLED=true` (Bedrock is unusable without it),
`OLLAMA_HOST`, `SESSION_STORE` (`memory` default, `file`, `dynamodb`), `AGENT_PACK` / `AGENT_PACK_DIR`, `AGENT_MCP=off`, `AGENT_MCP_CONFIG` (an `mcpServers` file instead of the pack's `mcp.json`; an unset `${VAR}` in it fails the build instead of dropping the server),
`MEMORY_STORE`, `AGENT_MAX_TURNS`, `TURN_DEADLINE_SECONDS`. Full table in `README.md`.

## Gotchas

- `packs/coding/tools/_syntax.py` holds the syntax check with no `strands` import; the AWS gateway Lambda
  (`04-aws/04-gateway`) ships it and `code.py` wraps it, so change the logic there.
- `AGENT_PACK_TOOLS=off` (every deployment) loads no pack tool: the tools come from a gateway. The open-source tools
  service serves the same `tools/` files with `03-open-source/gateway/pack_server.py`.

- The router reads `invocation_state["model_spec"]` (`registry.INVOCATION_KEY`). The key `"model"` is reserved: the SDK tool executor overwrites it before every tool call.
- Never assign `agent.model`; switching goes through `ModelRouter` only. `select` returns `None` after a failed attempt, so there is no silent fallback.
- Pack tools load as objects (`load_tools_from_file_path`). Files in `tools/` starting with `_` are helpers. Duplicate tool names raise.
- Every key is scoped to `user_id`, set by the adapter from its authentication, never from the request body.
- `AGENT_SANDBOX=box` gives builder mode `read`, `write`, `edit`, `shell`. Set it only inside Strands Box.
- Redaction: errors reach the client as `<model> failed (<ExceptionType>)`; details stay in the log. Keep it that way.
- Tests must not contain literal strings shaped like API keys; build fake keys at runtime.
- No hot reload: a new tool or skill appears in the next agent build.
- Ollama gets `num_ctx` from `OLLAMA_NUM_CTX` (default 16384); without it long prompts are cut silently.

## Boundaries

- Always: run `pytest` and `ruff` before finishing; back a change with the current Strands or AWS documentation.
- Ask first: adding a builder to `_BUILDERS` (it needs a `live_swap.py` run; the `litellm` builder has one, so a `litellm/...` entry needs only its key), a dependency, a change to the request contract in `docs/API.md`.
- Never: commit keys, tokens or account ids; log credentials; add middleware or a second history store; run Ollama on the laptop unless asked.

## State

- `pytest` runs offline with a `FakeModel`.
- `live_swap.py` has passed with OpenAI, Anthropic, Bedrock Nova, Bedrock gpt-oss-120b and Ollama in the three modes (recorded runs).

Not verified: Strands Box locally on macOS; the memory and Ollama failure modes of `live_core.py` on the current core.
