# Implementation plan: one Strands agent, any model, any infrastructure

Working name: **model-swap**. Repository: `change-model-same-context-sample`.

This file is the contract for the build. Phases run in order; each phase ends with a
verification gate that must pass before the next one starts. Decisions already taken are
listed at the end so they are not reopened by accident.

## Thesis

A Strands agent keeps its conversation (`agent.messages`), its long-term memory and its tools
independent of the model that runs it. You can switch models mid-conversation, across
providers, between a hosted API and an open-weights model you host yourself, and the agent
keeps the context. The same agent definition runs on your laptop, in a fully open-source
Docker Compose stack, in AWS Lambda, and in Amazon Bedrock AgentCore. Only the hosting
adapter changes.

Omnara and the OpenAI Agents API sell "swap models mid-conversation" and "managed agents".
This sample shows the same capability with the Strands harness, in the open, with numbers.

## The agent (the center of the sample)

The agent is a **Strands harness** (`strands_harness.create_harness`) loaded from the
harness's own portable JSON definition (`define_harness_agent_config` /
`harness_agent_kwargs_from_config`). It is the same format the `strands` CLI exports, so the
definition can be opened with `strands dev` unchanged.

```
agent/
├── agent.json          portable harness definition: name, instructions, model, tools,
│                       mcpServers, builtinTools, skills, memory, interventions, sandbox
├── tools/              user tools as @tool functions (Toolbox mode)
├── skills/             user Agent Skills, one folder per skill with SKILL.md (Builder mode)
├── mcp_servers.json    optional MCP servers (mcpServers shape)
├── packs/travel/       default domain pack: instructions + tools + skills
└── build_agent.py      create_harness(**harness_agent_kwargs_from_config(...), **infra_overrides)
```

`infra_overrides` is the only thing that differs per hosting target, and it contains only
storage objects (`session=`, `memory={"stores": [...]}`) and an optional `sandbox`. There is
one agent and three entry adapters (WebSocket server, Lambda handler, `BedrockAgentCoreApp`).

### Three agent modes, selectable in the UI

| Mode (UI name) | What the user supplies | How it is extended | `agent.json` |
|---|---|---|---|
| **Toolbox** | ready tools | `agent/tools/*.py` with `@tool`; `mcp_servers.json`; `builtinTools` to enable or disable harness built-ins | `tools: [{module, export}]`, `mcpServers`, `skills: false` |
| **Builder** | skills | `agent/skills/<name>/SKILL.md` plus `scripts/`, `references/`; the model sees metadata up front and loads instructions on demand through the `skills` tool | `skills: "./agent/skills"`, `tools: []`, file and shell built-ins on |
| **SDK Agent** | nothing | a bare `strands.Agent` with the same tools and no harness; exists to make visible what the harness adds (same model, same question, different trajectory and token count) | separate factory, same tools module |

Adding a tool is a `.py` file plus one line in `agent.json`. Adding a skill is a folder with a
`SKILL.md`. The UI lists tools and skills from the live agent (`agent.tool_registry`, the
`AgentSkills` plugin), never from a static file.

### Default domain pack: travel assistant

- Toolbox tools: `search_flights`, `get_weather`, `convert_currency`, `calculator`,
  `current_time` (deterministic fakes with realistic shapes; no paid APIs).
- Builder skills: `trip-itinerary` (`SKILL.md` + `scripts/render_itinerary.py` producing a
  markdown itinerary) and `budget-check` (rules and references for per-day budget).
- Demo script: turn 1 on model A sets destination, dates and budget; switch to model B (an
  open-weights model running locally or self-hosted); turn 2 asks for the itinerary and the
  per-day budget; the agent uses the earlier facts, calls tools or activates the skill; memory
  extraction stores durable preferences for the next session.

Packs are swappable: a pack is `instructions` + a `tools/` folder + a `skills/` folder.

### Memory and sessions: three SDK layers, all selected by environment variables

| Layer | What it is | Harness option |
|---|---|---|
| Session | the full conversation, `agent.messages`; what survives a model switch | `session=` a `SessionManager` |
| Context management | summarizes old turns and offloads bulky tool results so the session fits the active model's window | `context_manager="auto"` |
| Long-term memory | `MemoryManager` over a `MemoryStore`: injection before each user turn, `search_memory` tool, background extraction on a small model, flushed at `agent.shutdown()` | `memory={"stores": [...]}` keeps the harness policy |

| Variable | Values | Default |
|---|---|---|
| `SESSION_STORE` | `memory` · `file` · `s3` · `dynamodb` · `agentcore` | `memory` (`SnapshotSessionManager` on `InMemoryStorage`; lives in the process, lost on restart) |
| `MEMORY_STORE` | `none` · `memory` · `file` · `s3` · `dynamodb` · `agentcore` · `mem0` | `memory` (`FileMemoryStore` on `InMemoryStorage`; ephemeral) |
| `MEMORY_EXTRACTOR_MODEL` | any `provider/model` from the registry | harness default (small model aligned with credentials) |
| `SESSION_DIR`, `MEMORY_DIR` | path | `./.agent/sessions`, `./.agent/memory` (only for `file`) |
| `SESSION_S3_BUCKET`, `MEMORY_S3_BUCKET`, `DYNAMODB_TABLE`, `AGENTCORE_MEMORY_ID`, `MEM0_API_KEY` / `MEM0_BASE_URL` | per backend | read only when the backend needs them; a missing value fails startup with a clear message |

The two axes are independent. `MEMORY_STORE=none` disables long-term memory and keeps the
session. The UI shows the active backend per axis and marks `memory` as ephemeral.

### Model switching on the harness

`create_harness(model=<Model>)` returns a plain `strands.Agent`; the event loop reads
`agent.model` on every model call. Three mechanisms, all exposed in `core/swap.py`:

1. `set_model(agent, spec)`: reassignment between turns (what the UI selector does).
2. `EscalationMiddleware` on `InvokeModelStage.Input`: `ctx.replace(model=...)` per call,
   inside a turn, driven by a policy (tool-call count or projected tokens).
3. `make_router(specs, strategy)`: the SDK `ModelRouter` with `FallbackStrategy`,
   `ClassifierStrategy` or a custom `RoutingStrategy`.

When a `Model` instance is passed, the harness leaves `effort` and `caching` to the model, so
the registry builds each model with effort and cache settings already applied.

Model registry (`core/registry.py`), `provider/name` strings, same list in every target:
`openai/…`, `anthropic/…`, `gemini/…`, `openrouter/…`, `groq/…`, `mistral/…`,
`openai-compatible/<base_url>|<model>`, `ollama/<model>` (local open-weights), `lambda-vllm/<name>`
(self-hosted open-weights on AWS Lambda GPU), `bedrock/<id>` (labeled "managed", never
"open source"). The registry reports provider availability as booleans; it never returns keys.

### Tokens, latency and cost per turn

Each assistant message carries model id, input/output tokens, latency and, through the SDK
plugin `GenAIPricesEstimator` (`strands.vended_plugins.cost_estimator`), an estimated USD cost
from list prices. Open-weights models that run on your own hardware (Ollama, self-hosted vLLM)
show latency only: there is no per-token price to compare. Bedrock models show tokens and cost.
The panel accumulates per model inside the conversation and shows a "Context" tile with the
message count, which does not drop when the model changes. A divider in the chat marks each
switch: `gpt-5.1 → qwen3 · 14 messages of context kept`.

## Hosting targets

```
                     web/   React + Vite, Strands palette and the frog mascot
                     AWS: S3 + CloudFront + Cognito | OSS: same build served by nginx
                              │                                   │
                 AppSync Events + Cognito                  WebSocket on localhost
                              │                                   │
   aws/00-base: Cognito · AppSync Events · dispatcher ·      open-source/: Docker Compose
                Secrets Manager · SSM                        FastAPI + harness, Ollama,
   aws/01-lambda: agent inside Lambda, DynamoDB sessions     agentgateway (MCP tool pool),
   aws/02-agentcore: Runtime + Memory + Gateway              mem0 self-host or file memory,
   aws/03-self-hosted-model: Lambda GPU + vLLM + Qwen3       Jaeger (OTLP)
```

- **Open source track** uses only open-source software, plus hosted APIs with a free tier
  (Gemini, Groq, OpenRouter, Mistral). Open-weights models run in Ollama. Four run levels,
  all on the same code:
  - **Level 0, native + Strands Box (default, no Docker):** `uv run` for the app, the Ollama,
    agentgateway and Jaeger binaries, and the agent process under `box run` with a `box.toml`
    and a Dogwood `policy.dw` that allow only the pack files, the Ollama and gateway ports and
    the API hosts. Box brokers credentials: the agent sees a placeholder key and Box injects
    the real one at egress, so the process never holds a secret. Box is a developer preview;
    the README says so.
  - Level 1, Docker Compose, for machines with Docker (Docker secrets).
  - Level 2, Kubernetes manifests with Kustomize overlays (`local` for kind/k3s, `cluster`).
  - Level 3, OpenTofu module (Terraform is BUSL-licensed, not open source): a VM on Oracle
    Cloud Always Free whose cloud-init runs level 0; variables marked `sensitive`.
- **AWS track** uses only AWS services for infrastructure: no FastAPI, no Docker, code-based
  deploys (zip built with `uv`, Python 3.13). Models: hosted APIs through Secrets Manager,
  Bedrock managed models, and the self-hosted open-weights model from stack 03. Bedrock
  open-weights are not presented as "open source".
- The chat API in AWS is AppSync Events with a dispatcher Lambda (proven pattern from
  `strands-agents-demo-sample-for-aws`): API Gateway HTTP has a 30-second integration timeout
  and no streaming; a turn with tools exceeds it.
- Tool pool is a third swappable axis: `TOOL_POOL=local | agentgateway | agentcore-gateway`.
  All three are one `MCPClient` in Strands; only URL and auth differ. AgentCore Gateway adds
  the `AgentCoreToolSearchPlugin` for large pools.

## Security rules (apply to every target)

| | Local | Open source (Compose) | AWS |
|---|---|---|---|
| Where keys live | `.env` (gitignored); `.env.example` has names only | Docker `secrets:` mounted under `/run/secrets/`, not environment variables; optional: agentgateway holds LLM keys and the app never sees them | Secrets Manager, read at init with IAM scoped to the secret ARN; never in Lambda or runtime environment variables |
| Who sees them | the server process only | only containers that need them | only the agent's role |
| Browser | `{provider: available}` booleans, never values | same | same |
| Logs and traces | keys masked; OTEL does not capture auth headers | same | same |
| Input | server-side model allowlist, prompt length cap, per-session rate limit | same | same, plus Cognito on AppSync and CloudFront, dispatcher IAM-only |
| Harness tools | Cedar policy: allow `read`, `web_fetch`, pack tools; approval for `shell`, `write`, `edit`; `programmatic_tool_caller` with `allowed_tools`; SDK sandbox where supported | same | same |
| Repository | `.gitleaks.toml`, `.dockerignore` excludes `.env`, pre-commit gitleaks | same | same, plus `cdk-nag` (AwsSolutions) on every stack |

## Observability and evals

- OpenTelemetry through `OTEL_TRACES_EXPORTER` (the harness wires the exporter from the
  standard variables). Spans carry `gen_ai.request.model` per call, so a trace shows the switch.
  Open source: Jaeger. AWS: ADOT to CloudWatch GenAI Observability.
- Evals with `strands-agents-evals`: context-retention experiment (scripted conversation,
  switch at turn N, `Contains` on the final answer plus `OutputEvaluator` judge; N ≥ 4 runs per
  model pair, mean and spread reported) and a trajectory case (`ToolCalled`) across model and
  tool-pool switches. Judge on Bedrock in AWS, on Ollama or Gemini free tier in open source.
  Numbers go to `METHODOLOGY.md`; the narrative is written after the numbers.

## Phases

Each phase lists deliverables and its gate. A phase is done when the gate passes and
`AGENTS.md` reflects the change.

### Phase 0: repository skeleton

- `README.md` placeholder, `AGENTS.md`, `LICENSE` (MIT-0), `CONTRIBUTING.md`,
  `CODE_OF_CONDUCT.md`, `.gitignore`, `.gitleaks.toml`, `.pre-commit-config.yaml`,
  `.editorconfig`.
- Folder layout: `agent/`, `core/`, `web/`, `open-source/`, `aws/`, `evals/`, `images/`.
- Gate: `gitleaks detect` clean; tree matches this plan.

### Phase 1: the agent

- `agent/agent.json` (harness portable definition) and `agent/build_agent.py`.
- Travel pack: `packs/travel/instructions.md`, `tools/travel.py` (five tools),
  `skills/trip-itinerary/`, `skills/budget-check/`.
- Three factories: Toolbox, Builder, SDK Agent, sharing the pack.
- `core/registry.py` (models, availability booleans, effort and caching per model),
  `core/swap.py` (the three mechanisms), `core/state.py` (session and memory backends from
  environment variables, `memory` default), `core/metrics.py` (per-turn tokens, latency,
  cost through `GenAIPricesEstimator`), `core/security.py` (allowlist, caps, Cedar policy).
- `tests/`: `FakeModel` that records which model received which messages; tests for the
  three switch mechanisms, backend selection, allowlist, and that `agent.messages` is intact
  after a switch. No network.
- Gate: `pytest` green; a terminal run with two real OpenAI models (the only key available in
  the build sandbox) shows the switch, the preserved context, and the per-model token lines.

### Phase 2: open-source track

- `open-source/server.py`: FastAPI, WebSocket with the typed event protocol (`token`,
  `tool_call`, `tool_result`, `model_switched`, `memory_injected`, `metrics`), endpoints for
  model allowlist, agent mode, tools and skills listing.
- Level 0: `open-source/native/` with a `Procfile`-style runner (`uv run`, Ollama, agentgateway,
  Jaeger binaries), `box.toml` and `policy.dw` for Strands Box, credentials brokered by Box.
- Level 1: `open-source/docker-compose.yml` with profiles `ollama`, `gateway`, `mem0`, `otel`;
  Docker secrets; `Dockerfile` (python:3.13-slim, non-root, multi-arch).
- Level 2: `open-source/k8s/` Kustomize base and overlays, validated with `kubeconform`.
- Level 3: `open-source/tofu/` OpenTofu module for an Oracle Cloud Always Free VM; `tofu validate`.
- `open-source/gateway/agentgateway.yaml`: three MCP servers multiplexed, one policy per tool.
- Gate: level 0 runs end to end in the build sandbox (no Docker there): chat over WebSocket,
  switch between an OpenAI model and Qwen3 on Ollama (CPU), tools and skills listed from the
  live agent, Box decision log shows the denied egress, Jaeger trace with two
  `gen_ai.request.model` values. Compose files validated by schema and run by the owner on a
  Docker host; `kubeconform` and `tofu validate` clean.

### Phase 3: web

- `web/`: React + Vite, Strands palette (`#0e0e0e`, `#00cc5f`, `#00ff77`, `#3d50f5`), frog
  mascot in topbar and favicon, chat left, "under the hood" panel right.
- Visuals: model selector (allowlist from backend), switch divider with kept-message count,
  per-message footer (model · tokens · latency · est. cost, or latency only for self-hosted
  open-weights), per-model accumulation bars, Context tile, Memory panel (injected and
  extracted this turn), Tools/Skills panel, agent-mode selector (Toolbox, Builder, SDK Agent).
- Transport adapter: WebSocket (open source) and AppSync Events (AWS); same event protocol.
- Gate: UI runs against the Phase 2 backend; screenshots captured for the README; no key or
  token other than the Cognito session ever reaches the browser.

### Phase 4: AWS base and Lambda version

- `aws/00-base`: Cognito, AppSync Events, dispatcher Lambda, Secrets Manager secret with
  `REPLACE_ME` values, SSM parameters.
- `aws/01-lambda`: agent inside a Python 3.13 Lambda (zip via `uv`), DynamoDB table for
  sessions and memory (`strands-dynamodb-storage`), streaming of events to AppSync.
- `web/` hosting stack: S3 + CloudFront (OAC), config generated from stack outputs.
- Gate: `cdk synth` clean for every stack without credentials; `cdk-nag` without findings or
  with justified suppressions; unit tests of the stacks; smoke test script ready for the
  owner's first deploy.

### Phase 5: AgentCore version

- `aws/02-agentcore`: AgentCore Runtime (code-based, next-gen), AgentCore Memory (STM session
  manager and LTM store), AgentCore Gateway with a tools Lambda and an MCP target, Tool Search
  plugin, ADOT to CloudWatch.
- Dispatcher routes by `backend`.
- Gate: same as Phase 4.

### Phase 6: self-hosted open-weights model on AWS

- `aws/03-self-hosted-model`: Lambda Managed Instances GPU capacity provider, Lambda with the
  official vLLM image, `MODEL_ID` pointing to Qwen3 in S3 (copied from Hugging Face at
  deploy), `VLLM_SERVER_ARGS=--enable-auto-tool-choice --tool-call-parser hermes`.
- `core/registry.py` provider `lambda-vllm/<name>`: formats a chat-completion request, calls
  `lambda:Invoke`, reads `usage`. Stacks 01 and 02 pick it up from SSM.
- README states the hourly GPU cost prominently and ends with `cdk destroy`.
- Gate: `cdk synth` clean; provider unit-tested against a recorded response; live latency and
  token figures measured by the owner after the first deploy.

### Phase 7: evals and observability

- `evals/`: context-retention experiment and trajectory case, runnable in both tracks;
  `METHODOLOGY.md` with real numbers from the open-source track (OpenAI pair in the sandbox;
  Ollama pair added by the owner).
- Gate: experiment runs end to end; numbers in `METHODOLOGY.md` match the report output.

### Phase 8: documentation and images

- Root `README.md` in the style of `agent-semantic-cache-sample-for-aws`: cover, problem-led
  title, "Which track should I pick?", "What is the agent?", "How does the context survive the
  switch?", measured results, prerequisites, costs and cleanup, security, FAQ, references,
  Contributing/Security/License; TRK tracking on AWS and Strands links.
- Per-track READMEs. `images/`: cover, architecture (draw.io with AWS4 icons, AgentCore icons
  embedded), switch-mechanisms diagram, UI screenshots. Every image inspected before use.
- Gate: all links resolve; gitleaks clean; `AGENTS.md` current; pull request opened.

## Decisions taken

- The agent is a Strands harness from a portable JSON definition; not a hand-written loop.
- Three agent modes: Toolbox (tools), Builder (skills), SDK Agent (contrast).
- Travel assistant is the default pack.
- Memory and session backends are environment variables; default is in-process (`memory`).
- Two clean tracks: fully open source (or free-tier APIs) and fully AWS. No FastAPI or Docker
  in the AWS track.
- AWS has two versions: agent in Lambda, agent in AgentCore Runtime. Chat transport is
  AppSync Events, not API Gateway.
- "Open source model" means open weights running on infrastructure you control: Ollama
  locally, vLLM on Lambda GPU in AWS. Bedrock open-weights are labeled "managed".
- Self-hosted model stack (03) is part of the deliverable, not optional.
- Web uses the Strands palette and the frog mascot; one web app, two transport adapters.
- Tokens, latency and estimated cost are shown per turn; self-hosted open-weights show
  latency only.
- Lambda Web Functions are out of scope (Python runtime in preview; AgentCore covers the
  need). Mentioned in the README in one line.
- Repository language: English. Conversation with the owner: Spanish.

## Open points

- The names "builder" and "toolbox" do not appear in the harness code or docs as agent
  types; they are used here as UI labels for the `tools` and `skills` extension axes. Align
  if the owner has a source for them.
- Default open-weights model: Qwen3; the size tested in the build sandbox is the one the CPU
  there can run (`qwen3:1.7b` or `qwen3:4b`), 8B on vLLM in AWS.
- Verified live in the build sandbox: OpenAI only (the other API providers are declared in the
  registry and marked unverified), Ollama on CPU. Not verifiable there: Docker, AWS deploys
  until the owner provides `MODEL_SWAP_AWS_*` secrets, GPU inference.
