# Architecture and justification

Rule for this repository: every component and every line must earn its place with a reason
and a documentation source. If Strands or AWS already provides it, we use it and write
nothing. This file lists what exists, why, where the documentation says so, and what was
deliberately **not** built.

Sources are linked inline. "Strands docs" is <https://strandsagents.com>, "AgentCore docs" is
the Amazon Bedrock AgentCore Developer Guide.

## 0. Repository layout

Folders are numbered in build and reading order. A plan is a numbered folder; its versions are
numbered folders inside it.

```
change-model-same-context-sample/
├── README.md              what this is, which plan to pick
├── PLAN.md                ordered work list with gates
├── AGENTS.md              guide for coding agents working in this repo
├── docs/                  ARCHITECTURE.md (this file), TOOLS-AND-SKILLS.md (the pack in detail),
│                          methodology, diagrams source
├── images/                exported diagrams and screenshots used by the READMEs
│
├── 01-agent/              PLAN 1: the agent, shared by every other plan
│   ├── model_swap/        registry, secrets, state, runner, agent builder (Python package)
│   ├── packs/coding/      default: instructions.md, tools/, skills/, mcp.json; not part of the wheel
│   ├── packs/travel/      second example pack (no mcp.json)
│   └── tests/
│
├── 02-web/                PLAN 2: static UI (index.html, app.js, style.css), no build step
│
├── 03-open-source/        PLAN 3: open-source projects only
│   ├── 01-native-box/     version 1: no Docker, sandboxed with Strands Box
│   ├── 02-docker-compose/ version 2
│   ├── 03-kubernetes/     version 3
│   └── 04-opentofu/       version 4
│
├── 04-aws/                PLAN 4: AWS services with the CDK
│   ├── 01-base/           S3 + CloudFront (UI), Cognito
│   ├── 02-lambda/         version A: agent in Lambda
│   ├── 03-agentcore/      version B: agent in AgentCore Runtime
│   └── 04-extras/         optional: AgentCore Gateway, self-hosted model on Lambda GPU
│
└── 05-evals/              PLAN 5: context-retention and trajectory experiments
```

Why numbered folders instead of a flat `core/`, `aws/`, `web/`: the order says what to read and
deploy first, and it matches the convention of the owner's other samples (`01-infra`,
`02-frontend`). Python cannot import a folder whose name starts with a digit, so the importable
code is the `model_swap` package inside `01-agent`; `pyproject.toml` points setuptools at it.

## 1. The agent

```mermaid
flowchart LR
    U[User turn] --> R[runner.run_turn]
    R -->|get or build| A
    subgraph A[One Strands harness agent per session]
        direction TB
        M[model<br/>agent.model]
        L[agent loop]
        T[tools]
        S[skills]
        MEM[memory manager]
        SES[session manager]
        M --- L
        L --- T
        L --- S
        L --- MEM
        L --- SES
    end
    A --> E[SSE or JSON events]
    SES -. messages survive .-> ST[(Storage<br/>memory / file / S3 / DynamoDB / AgentCore)]
    MEM -. facts survive .-> ST
```

The agent is `create_harness(...)` from `strands-harness`. It returns a plain `strands.Agent`
([harness docs](https://strandsagents.com/docs/user-guide/harness/)). We add configuration, not
behavior.

| What the agent needs | What provides it | Our code |
|---|---|---|
| Reason-act loop, reasoning on, tuned system prompt | harness defaults ([overview](https://strandsagents.com/docs/user-guide/harness/)) | none |
| Domain identity | `instructions=` ([tools and instructions](https://strandsagents.com/docs/user-guide/harness/configure/tools-and-instructions/)) | one markdown file per pack |
| Custom tools (Toolbox) | `@tool` functions passed in `tools=` ([using tools](https://strandsagents.com/docs/user-guide/sdk/tools/using-tools/index.md)); the SDK also offers `load_tools_from_directory` hot reload for `./tools/`, which this sample does not use | the travel tools themselves; `agent.py` loads each pack file as an object, section 1b |
| Arithmetic | harness built-in `programmatic_tool_caller` (runs Python in a sandbox); `calculator` and `current_time` no longer exist in `strands-agents-tools` 0.9.0 | none: name in `builtin_tools=` |
| Skills (Builder) | `skills=` pointing at a directory of `SKILL.md` folders ([skills](https://strandsagents.com/docs/user-guide/harness/configure/skills/), [agentskills.io](https://agentskills.io)) | the example skills themselves |
| Built-in file and web tools | `builtin_tools=` list ([tools](https://strandsagents.com/docs/user-guide/harness/configure/tools-and-instructions/)) | a list of names |
| Conversation survives model switch and restarts | `session=` a `SnapshotSessionManager` ([sessions](https://strandsagents.com/docs/user-guide/sdk/agents/session-management/)) | choose the storage backend from an env var |
| Facts across sessions | `memory={"stores": [...]}` keeps harness policy: inject, `search_memory`, background extraction ([memory](https://strandsagents.com/docs/user-guide/harness/configure/memory/)) | choose the store from an env var |
| Context fits the window after a switch | `context_manager="auto"` default | none |
| Tokens per model, cost | `result.invocation_context.usage_by_model`, `GenAIPricesEstimator` plugin | format the numbers |
| Gate dangerous calls | `interventions=` ([interventions](https://strandsagents.com/docs/user-guide/harness/configure/interventions/)) | none by default: the risky tools are off |
| Traces | `OTEL_TRACES_EXPORTER` env vars, spans carry `gen_ai.request.model` ([production](https://strandsagents.com/docs/user-guide/harness/production/)) | none |
| Switch model mid-conversation | `agent.model` is read on every model call; plain assignment | one line |

### Three modes

| Mode | Built with | Why it exists |
|---|---|---|
| **Toolbox** | harness + the pack's `@tool` functions + the pack's MCP servers, no skills, `builtin_tools=[]`; the harness still adds `retrieve_context` and `manage_background_task` (and `search_memory` when a memory store is set) | "I have ready capabilities" |
| **Builder** | harness + the pack's skills + MCP servers; built-ins `programmatic_tool_caller` only, or `read`, `write`, `edit`, `shell` too when the process runs inside Strands Box | "I have domain knowledge to teach"; skills load on demand, so the agent stays small until it needs them |
| **SDK Agent** | bare `strands.Agent` with the same tools and MCP servers: no harness tools, no date block | contrast: the same model and question without the harness shows what the harness adds |

The names Toolbox and Builder are UI labels for the two extension axes the harness documents
(`tools=` and `skills=`); they are not harness class names. MCP servers come from the pack's
`mcp.json` in the standard `mcpServers` format: `create_harness(mcp_servers=...)` in the harness
modes and `MCPClient.load_servers(...)` with the same options in SDK mode
([MCP servers](https://strandsagents.com/docs/user-guide/harness/configure/mcp-servers/)). The
default coding pack connects three remote, read-only servers that need no credential: AWS
Knowledge, DeepWiki and Context7. `AGENT_MCP=off` disables them (no egress, offline tests).

### Running code

A coding assistant is most useful when it runs what it writes, but the harness file and shell
tools act on the machine the agent runs on: `read` reaches any path except traversal
(`/proc/self/environ` holds the temporary AWS credentials of a Lambda function or a Fargate task),
`write` and `edit` change server files, `shell` runs commands next to the provider keys. So the
agent gets them only where an operating-system sandbox confines the whole process:
[Strands Box](https://github.com/strands-agents/box), open source, with Dogwood policies on every
file path, command, request and MCP call. The deployment says it runs in Box with
`AGENT_SANDBOX=box`; nothing else turns those tools on.

| Where | How code runs | State |
|---|---|---|
| Any target, no Box | `programmatic_tool_caller`: Python in a [Monty](https://github.com/pydantic/monty) sandbox with no filesystem, network or process access ([docs](https://strandsagents.com/docs/user-guide/harness/tools/programmatic-tool-calling/)); the pack tool `check_python_syntax` parses without executing | verified: Claude ran the fixed function and reported its result |
| Laptop (macOS) | the server inside Strands Box (`box.toml` + `policy.dw`), `AGENT_SANDBOX=box` | to verify |
| AgentCore Runtime | Strands Box v0.4.1 inside the per-session microVM, deployed with CDK; each request runs the agent as a Box workload with a default-deny `policy.dw` (workspace folder, model, Bedrock, DynamoDB and the pack's MCP hosts) and real `python3` as a Box tool ([announcement](https://aws.amazon.com/about-aws/whats-new/2026/12/agentcore-runtime-strands-box/), [sample](https://github.com/strands-agents/box/tree/main/examples/cloud-deployments/agentcore-runtime)) | verified 2026-12-24: a test written and run with `shell`; `/proc/self/environ`, `curl`, unlisted hosts denied |
| ECS Fargate (open source) | not possible: Box needs namespaces, a `/proc` mount and seccomp/AppArmor settings that Fargate does not allow (no `privileged`, only `SYS_PTRACE`). Monty only; for Box use the documented Kubernetes profile (EKS on EC2) | researched, see 03-open-source/README.md |
| AWS Lambda | no documented Box path. Options: keep Monty-only execution; or a custom `PosixShellSandbox` over a cloud code-execution API such as AgentCore Code Interpreter, the pattern the [custom sandbox guide](https://strandsagents.com/docs/user-guide/sdk/sandbox/custom-sandbox/) describes; or send code-running users to the AgentCore version | Monty-only today |

Skills are self-contained `SKILL.md` files, because the `skills` tool returns the body without
`read`; references next to a skill are only reachable inside Box.

### Model switching

```mermaid
sequenceDiagram
    participant UI
    participant Runner
    participant Agent as Agent (messages: 4)
    participant A as Model A
    participant B as Model B
    UI->>Runner: turn 1, model A
    Runner->>Agent: agent(prompt)
    Agent->>A: messages
    A-->>Agent: reply, usage_by_model = A
    UI->>Runner: turn 2, model B
    Runner->>Agent: agent.model = B (same messages)
    Runner-->>UI: model_switched, messages_kept = 4
    Agent->>B: same messages + new prompt
    B-->>Agent: reply, usage_by_model = B
```

`agent.model` is a plain attribute and the SDK's own plugins read it dynamically, so no
re-initialization is needed. History is stored in Strands' provider-neutral message format and
each provider translates it per request ([model providers](https://strandsagents.com/docs/user-guide/sdk/model-providers/)).

Not built, on purpose: a custom escalation middleware and a router. The SDK ships
[`ModelRouter`](https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/)
(failover, classifier) for that need; it is not required to show the switch and adds a second
concept to explain. The README links to it.

## 1b. Tools and skills: how the pack reaches the agent

Detail, worked examples and evidence: [TOOLS-AND-SKILLS.md](./TOOLS-AND-SKILLS.md). The short version:

```mermaid
flowchart LR
    P[Pack folder] --> B[build_agent]
    B --> TB[Toolbox: pack tools + 2 harness tools]
    B --> BU[Builder: skills, programmatic_tool_caller + 2 harness tools;<br/>read, write, edit, shell only inside Strands Box]
    B --> SD[SDK Agent: pack tools only]
    BU -. available_skills block added on first invocation .-> SP[System prompt]
    BU -. skills tool returns the SKILL.md body .-> M[Model]
```

| Question | Answer (each verified by a run) |
|---|---|
| How does a skill body reach the model? | The `skills` tool returns it, so skills are self-contained `SKILL.md` files; `read` exists only inside Strands Box. |
| When is `<available_skills>` in the system prompt? | After the first invocation, not after `build_agent`. |
| Which tools does the harness always add? | `retrieve_context` and `manage_background_task`; `search_memory` when memory is on. |
| How are pack tools loaded? | As objects with `load_tools_from_file_path`; files starting with `_` are private helpers; duplicate names fail at build. Path strings would mark tools dynamic and let duplicates replace each other silently. |
| What does the model get besides the pack? | Only `<date>...</date>` from a `ContextInjector`. The harness `environment` plugin (platform, working directory, the process's `AGENTS.md`) is switched off with `builtin_plugins=[]`: input tokens 3594 before, 2608 after on one `gpt-4.1-mini` run. |
| Is the pack inside the wheel? | No. The wheel has `model_swap/*.py` and `models.json`. Every image or zip copies the pack folder and sets `AGENT_PACK_DIR` (resolved to an absolute path). |
| Hot reload? | None. A new tool file or skill folder is seen by the next agent build, not by an existing agent. |
| Fewer tools per request? | Optional hook pattern, not built in, off by default (TOOLS-AND-SKILLS.md section 8b). |

## 2. The runner and its three adapters

One async generator, `run_turn(session_id, prompt, mode, model_spec)`, yields wire events.
`api.handle(body)` wraps it in the single request contract of [API.md](./API.md) (`POST
/invocations` with an `action`, because AgentCore Runtime has only `/invocations` and `/ping`).
Three thin adapters call `api.handle` and only serialize. This is the entire
"infrastructure-specific" code, and each adapter belongs to one track: FastAPI to the
open-source track only, the Lambda handler (behind API Gateway) and the AgentCore entrypoint to
the AWS track.

```mermaid
flowchart TB
    subgraph core
        RT[run_turn]
    end
    API[api.handle] --> RT
    FA[FastAPI, open-source track<br/>/invocations SSE, /ping] --> API
    LH[Lambda handler behind API Gateway, AWS track<br/>JSON] --> API
    AC[AgentCore entrypoint, AWS track<br/>SSE] --> API
    RT --> AG[Strands harness agent]
```

| Adapter | Used by | Why this shape |
|---|---|---|
| FastAPI with `/invocations` and `/ping` | open-source track only (ECS Fargate from OpenTofu, or any container host) | exactly the shape the Strands deploy guides use ([deploy overview](https://strandsagents.com/docs/user-guide/sdk/deploy/)); `stream_async` to SSE is the documented pattern ([async iterators](https://strandsagents.com/docs/user-guide/sdk/streaming/async-iterators/)) |
| Lambda handler | AWS version A | the Strands Lambda guide; **that guide states it does not implement streaming** ([Lambda deploy](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/)), so the response is one JSON document with the events collected |
| `BedrockAgentCoreApp` entrypoint | AWS version B | AgentCore Runtime contract: `/invocations` returns JSON or SSE, `/ping` for health ([HTTP protocol contract](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-http-protocol-contract.html)) |

The agent is cached per session inside a process and rebuilt from the session store when the
process is new (Lambda, a new AgentCore session). Both paths run the same `get_agent` function.

Wire events are the stream events the Strands docs list, filtered as the docs recommend
([event serialization](https://strandsagents.com/docs/user-guide/sdk/streaming/events/)):
`text`, `tool_use`, `tool_result`, `result`, plus three that this sample adds because the point
of the sample needs them: `model_switched`, `metrics`, `memory` (and `error`, so a stream always
ends with an event).

### Files of the agent package, and why each exists

| File | What it does | Why it earns its place |
|---|---|---|
| `model_swap/registry.py` | allowlist (`models.json`) and `spec -> Model` builders for OpenAI, Anthropic, Bedrock and Ollama, with the same classes and prompt-caching settings `create_harness` picks for a `provider/name` string | the browser must never name an arbitrary model id; a model switch needs a `Model` instance and the harness keeps its string resolver private. Providers not tested for real were removed |
| `model_swap/secrets.py` | one place that reads credentials, plus `redact` | credentials come from env, files, Docker secrets or Secrets Manager depending on the target; logs and events must not carry them |
| `model_swap/state.py` | `SESSION_STORE` / `MEMORY_STORE` env var to an SDK `Storage` | selects among SDK classes (`InMemoryStorage`, `LocalFileStorage`, `S3Storage`, DynamoDB); no storage logic of ours |
| `model_swap/agent.py` | `build_agent(mode, spec, session_id)`: one `create_harness(...)` call per mode, one `Agent(...)` for SDK mode | three modes are the demo; the pack directory is the only input, so new tools and skills need no code. Inside it: pack tools loaded as objects (private `_*.py` skipped, duplicate names raise), `builtin_plugins=[]` plus a date-only `ContextInjector`, `pack_dir()` resolved to an absolute path |
| `model_swap/runner.py` | `run_turn`: validate, get agent, switch model, stream, add metrics; `describe_agent(mode)`: the live agent's tools and the pack's skills | the part the SDK does not provide: trust-boundary checks, per-session cache, wire events and the numbers the UI shows |
| `model_swap/api.py` | `handle(body)`: the `action` dispatch of [API.md](./API.md) | one contract for three adapters, so none of them repeats input checks or routing |
| `model_swap/telemetry.py` | starts Strands' OTLP export when `OTEL_EXPORTER_OTLP_ENDPOINT` is set | the documented `StrandsTelemetry().setup_otlp_exporter()`; configuration stays in the standard `OTEL_*` variables |
| `02-web/config.json` | API base URL, invocations path and public OIDC settings | the same static files serve every deployment without a rebuild; it holds no secret (public client, PKCE) |
| `model_swap/models.json` | the allowlist data | data, not code, so a deployer edits a file instead of Python |
| `packs/coding/` | default pack: `instructions.md` (the personality), `tools/code.py` (`check_python_syntax`, parses without running), nine `skills/` (python, typescript, rust, code-review, write-tests, debug-error, security-review, explain-code, commit-message), `mcp.json` (AWS Knowledge, DeepWiki, Context7) | the domain people use most; any folder with the same shape works (`AGENT_PACK_DIR`). Not in the wheel: deployments copy it |
| `packs/travel/` | the first example pack, kept as a second one | shows that a different domain is a different folder, nothing else |
| `tests/show_agent.py` | opt-in script (not collected by pytest): prints the tool names, schema keys and system prompt of each mode, offline; live with one prompt it also prints the `<available_skills>` block, tool calls and usage | the documentation claims about what the model is given come from its output; it needs no dependency beyond the package |
| `pyproject.toml` package data | declares `models.json` for `model_swap` | the wheel lacked it, so a non-editable install failed at the first registry call |
| `builtin_plugins=[]` and `ContextInjector` (in `agent.py`) | replaces the harness `environment` plugin by the date only | that plugin sent the working directory and `AGENTS.md` of the server process to the model; a travel agent needs only the date ([Context Injector](https://strandsagents.com/docs/user-guide/sdk/plugins/context-injector/index.md)) |
| `tests/` | `FakeModel` tests, `live_swap.py`, `show_agent.py` | the guards are regression-tested without network; `live_swap.py` is the real proof: four providers, three modes, in process or against any deployment URL |

### Turn flow

```mermaid
flowchart TD
    IN[run_turn: session_id, prompt, mode, model_spec] --> V{valid?<br/>session id pattern, prompt length,<br/>mode, model in allowlist}
    V -- no --> ERR[error event, nothing built]
    V -- yes --> C{agent cached<br/>for session?}
    C -- no --> B[build_agent: harness + pack<br/>history restored from the session store]
    C -- yes, other mode --> ERR2[error: mode change needs a new session id]
    C -- yes --> S{same model?}
    S -- no --> SW[agent.model = build_model spec<br/>emit model_switched with messages_kept]
    S -- yes --> RUN
    B --> RUN[agent.stream_async prompt]
    SW --> RUN
    RUN --> EV[data to text<br/>message toolUse / toolResult to tool_use / tool_result]
    RUN --> RES[result to stop_reason]
    RES --> M[metrics: latency, messages, context_size,<br/>usage_by_model and cost_usd unless kind is local]
    M --> MEM[memory: backends and ephemeral flags]
```

Guards in `run_turn`, and the reason for each:

- `session_id` must match `[A-Za-z0-9_-]{1,64}`: the id becomes a storage key (a file path on
  the `file` backend).
- `MAX_PROMPT_CHARS` (default 4000): a public endpoint must bound what it forwards to a paid model.
- `MAX_CACHED_SESSIONS` (default 32, least recently used evicted): the cache is an optimization,
  not state, so bounding it is free and keeps a public process from growing without limit.
- A cached session in another mode is an error: a toolbox agent and an SDK agent hold different
  tools, so one id cannot mean both.
- `build_model` runs before `agent.model` is assigned: a missing credential leaves the old model.
- Tool results sent to the browser are cut at 2000 characters and pass through `redact`.
- Every exception becomes one `error` event with the message redacted.

### Measured behavior (this repository's own runs)

Latest: [05-evals/runs/2026-12-24-local.md](../05-evals/runs/2026-12-24-local.md), real OpenAI,
Anthropic, Bedrock and Ollama in one conversation per mode, all three modes green. The table
below is from the first build session (OpenAI only, models of that time).

| Check | Result |
|---|---|
| `gpt-4.1-mini` to `gpt-5.1` mid-conversation | `messages_kept: 4`, the second model answered with the name and city given to the first |
| Cache emptied between turns (simulated restart) | history rebuilt from the session store; 8 messages, name and city recalled |
| Tokens and cost | `result.invocation_context.usage_by_model` per model; cost from `GenAIPricesEstimator` (for example $0.0014 for a 3.4k-token `gpt-4.1-mini` turn) |
| Toolbox, new `tools/visa.py` in a copied pack | tool listed and called; the control run on the original pack answered from memory |
| Builder, new `skills/packing-list/` in a copied pack | listed in the system prompt after the first invocation (unit test); earlier session, environment plugin on: the model loaded it in 1/3 runs on `gpt-4.1-mini`, 1/3 on `gpt-4.1`, 3/3 on `gpt-5.1`. Re-run with the plugin off, N=3: skill called 3/3 on all three; reference read 2/3, 0/3, 3/3 ([table](./TOOLS-AND-SKILLS.md#8-known-limits)) |
| Builder, `budget-check` | `programmatic_tool_caller` did the arithmetic; the percentages followed the Mid tier table in 2 of 3 runs, and one run failed to find the reference file because the model dropped the skill folder from the path |

Reading: skills are loaded by the model's judgment (progressive disclosure), so how reliably a
skill triggers depends on the model. That is a property of skills, not a bug in the sample, and
it is worth showing when switching models.

## 3. Credentials

```mermaid
flowchart LR
    subgraph process[Server process]
        G[get_secret]
    end
    ENV[environment / .env] --> G
    FILE[NAME_FILE or /run/secrets/NAME] --> G
    SM[AWS Secrets Manager] --> G
    BOX[Strands Box placeholder + egress injection] --> ENV
    G --> MODEL[model client]
    BROWSER[Browser] -. only booleans .- G
```

One function reads credentials in a fixed order (`01-agent/model_swap/secrets.py`). Why each source exists:

| Source | Target | Source of the practice |
|---|---|---|
| `.env` / environment | local development | conventional; `.env` is git-ignored and in `.dockerignore` |
| `/run/secrets/NAME` and `NAME_FILE` | Docker Compose, Kubernetes | Docker and Kubernetes mount secrets as files, not environment variables, so they do not appear in `docker inspect` |
| Secrets Manager | Lambda, AgentCore | the AWS answer for secrets; read at init with an IAM policy scoped to one secret ARN; never in function environment variables |
| Strands Box | no-Docker open-source run | Box keeps the real key outside the process: the agent sees a placeholder and Box injects the key when the request leaves for an allowed host ([credentials](https://strandsagents.com/docs/user-guide/box/how-box-works/)) |

The browser receives only `{provider: available}` booleans. A log filter masks resolved
credentials and common key shapes because provider SDK exceptions sometimes echo key prefixes.

## 4. Open-source track

```mermaid
flowchart LR
    subgraph host[Your machine, no Docker needed]
        subgraph box[Strands Box: OS sandbox + Dogwood policy]
            APP[FastAPI + harness agent + web UI]
        end
        OLL[Ollama<br/>open-weights model]
        JAE[Jaeger<br/>optional]
    end
    BR[Browser] -->|SSE| APP
    APP -->|localhost:11434| OLL
    APP -->|HTTPS, key injected by Box| API[Hosted APIs]
    APP -. OTLP .-> JAE
```

| Piece | Why | Source |
|---|---|---|
| FastAPI app serving the UI and `/invocations` | one process, the documented Strands deploy shape; serving the static UI from it removes a web server | [deploy overview](https://strandsagents.com/docs/user-guide/sdk/deploy/) |
| Ollama | runs open-weights models on hardware you control; Strands has a first-class `OllamaModel` | [Ollama provider](https://strandsagents.com/docs/user-guide/sdk/model-providers/) |
| Strands Box | the no-Docker isolation and credential-broker option | [How Box works](https://strandsagents.com/docs/user-guide/box/how-box-works/) (developer preview) |
| Docker Compose | the same app and Ollama for people who have Docker | [Docker deploy](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_docker/) |
| Kubernetes manifests | the deploy guide exists upstream | [Kubernetes deploy](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_kubernetes/) |
| OpenTofu | Terraform is BUSL-licensed, not open source; OpenTofu is the Linux Foundation fork | [Terraform deploy guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_terraform/) applies unchanged |
| Jaeger | an OpenTelemetry backend you can run locally | [observability](https://strandsagents.com/docs/user-guide/sdk/observability-evaluation/observability/) |

Optional extras, built last and only if time remains: agentgateway as an open-source MCP tool
pool (Agentic AI Foundation project), mem0 as a memory store (`mem0-strands`). Each is behind an
environment variable and off by default.

## 5. AWS track

AWS CDK only, three Python CDK apps in `04-aws/` (deployed 2026-12-24, us-east-1). Commands,
costs and every page followed are in [04-aws/README.md](../04-aws/README.md).

### Base (`ModelSwapBase`)

Cognito user pool with a public PKCE client for the web UI and a password client for scripted
tokens; private S3 bucket behind CloudFront (OAC) for the UI; Secrets Manager secrets for the
provider keys (written from the shell by `set-provider-keys.py`) and the test user's generated
password.

### Version A: agent in Lambda (`ModelSwapLambda`)

```mermaid
flowchart LR
    BR[Browser] -->|static UI| CF[CloudFront] --> S3[(S3<br/>private, OAC)]
    BR -->|POST /invocations + Cognito token| APIGW[API Gateway REST API<br/>Cognito authorizer, CORS = UI origin]
    APIGW --> LAM[Lambda handler.py<br/>Python 3.13 arm64 zip, no FastAPI]
    LAM --> DDB[(DynamoDB<br/>session snapshots)]
    LAM --> SEC[Secrets Manager<br/>provider keys]
    LAM --> MOD[Bedrock or provider APIs]
    LAM --> XR[ADOT layer<br/>traces to CloudWatch]
```

| Piece | Why it is here | Source |
|---|---|---|
| API Gateway REST API + Cognito authorizer | validates the token with no code; 29 s integration timeout fits the measured turns (slowest 15 s) | [Cognito authorizer](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-integrate-with-cognito.html) |
| `handler.py` | parses the proxy event, calls `api.handle`, returns `{"events": [...]}`: managed Python runtimes cannot stream | [Strands Lambda guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/) |
| DynamoDB | Lambda keeps no state, so the session snapshot (history and the last model) is external | `strands-dynamodb-storage` |
| ADOT layer | OpenTelemetry to CloudWatch the documented way; the zip leaves those packages out | CloudWatch OpenTelemetry guide |

Code execution: no documented Strands Box path for a zip function, so builder runs code only in
the Monty sandbox ([Running code](#running-code)).

### Version B: agent in AgentCore Runtime (`ModelSwapAgentCore`)

```mermaid
flowchart LR
    BR[Browser] -->|static UI| CF[CloudFront] --> S3[(S3)]
    BR -->|POST runtime URL + Cognito token| RT[AgentCore Runtime<br/>code deploy, JWT authorizer = Cognito]
    RT --> DDB[(DynamoDB<br/>session snapshots)]
    RT --> SEC[Secrets Manager]
    RT --> MOD[Bedrock or provider APIs]
```

| Piece | Why | Source |
|---|---|---|
| `aws_bedrockagentcore.Runtime` (aws-cdk-lib) | code deploy of the zip, JWT inbound auth with no auth code, SSE | [runtime auth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html), [HTTP contract](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-http-protocol-contract.html) |
| `entrypoint.py` | `BedrockAgentCoreApp` around `api.handle` | Strands AgentCore guide |
| DynamoDB | a new runtime session (new microVM) rebuilds the conversation and the last model from it | same store as version A |

H1 is closed: CloudFront in front of the runtime is not documented, so the UI calls the runtime
URL directly with the token. AgentCore answers the CORS preflight itself with `*`; the token is
still required on every call. Code execution: Strands Box inside the runtime is documented and is
the planned way to give builder a confined `shell` here.

### Optional AWS stacks

| Stack | Why it exists | Default |
|---|---|---|
| AgentCore Gateway | a managed MCP tool pool with semantic tool search for large tool sets ([Tool Search plugin](https://strandsagents.com/docs/integrations/plugins/agentcore-tool-search/)); requested as an option | off |
| Self-hosted model | Lambda Managed Instances with a GPU and the official vLLM image serve an open-weights model you host ([GPU inference](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances-gpu-inference.html)); billed by the hour while it exists | off |

## 6. What was removed from the earlier plan, and why

| Removed | Reason |
|---|---|
| `agent.json` portable definition and its loader | A direct `create_harness(...)` call is documented, shorter and has no extra layer |
| Escalation middleware and `ModelRouter` wiring | Not needed to demonstrate the switch; SDK feature, linked instead |
| Custom rate limiter and input guard module | Cognito gates access; API throttling and reserved concurrency bound spend. One length cap stays |
| AppSync Events and a dispatcher Lambda | Not needed: API Gateway JWT authorizer (A) and Runtime JWT auth (B) cover auth and routing |
| WebSocket transport | The UI only receives a stream; SSE is simpler, one-directional, and what both documented contracts use |
| React and Vite build | A single static `index.html`, `app.js` and `style.css` need no build step and deploy to S3 as is |
| Hand-written calculator, clock | `strands-agents-tools` provides them |
| Custom `shell` in a public demo | Replaced by skills without `shell`, section 1 |
| Lambda Web Functions | Python runtime is in preview and AgentCore already covers streaming |
