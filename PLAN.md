# Implementation plan

Design, justifications and diagrams live in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); the pack
(tools and skills) is detailed in [docs/TOOLS-AND-SKILLS.md](docs/TOOLS-AND-SKILLS.md). This
file is the ordered work list with a verification gate per phase. A phase is done when its gate
passes, the README or docs say what changed, and `AGENTS.md` is current.

## Thesis

A Strands agent keeps its conversation, memory and tools independent of the model that runs it.
Switch models mid-conversation, across providers, between a hosted API and an open-weights
model you host, and the context stays. The same agent runs on a laptop, in a fully open-source
stack, in AWS Lambda and in Amazon Bedrock AgentCore; only a thin adapter changes.

## Rules for every phase

- Strands or AWS already provides it: use it, write nothing. Each file added must appear in the
  justification table of `docs/ARCHITECTURE.md`.
- Credentials only through `model_swap/secrets.py`; never in code, logs, traces or the browser.
- "Open source model" means open weights on infrastructure you control. Bedrock is "managed".
- Only claim what was run. Unverified items are marked as such in the docs.

## Phases

Phase numbers follow the work order; folder numbers follow the reading and deploy order
(see the layout in the architecture doc).

### 0. Skeleton (done)
Governance files, `.gitignore`, `.gitleaks.toml`, pre-commit, `AGENTS.md`.
Gate: gitleaks clean.

### 1. The agent and its core (`01-agent/`) (done)
- `packs/travel/`: `instructions.md`, `tools/travel.py` (flight search, weather, currency,
  hotels; deterministic stand-ins for real APIs), `skills/trip-itinerary/`, `skills/budget-check/`.
- `model_swap/agent.py`: the three modes (Toolbox, Builder, SDK Agent) as `create_harness(...)` and
  `Agent(...)` calls.
- `model_swap/registry.py` (done), `secrets.py` (done), `state.py` (session and memory backends
  from environment variables, in-process default), `runner.py` (`run_turn`,
  `get_agent`, wire events, metrics).
- Tests without network (`FakeModel`) and real runs against OpenAI (and Anthropic when its key
  is present in the session).
- Gate: `pytest` green; real run shows a switch between two models with the same
  `agent.messages`, per-model tokens and cost, tools called in Toolbox mode, a skill loaded in
  Builder mode; adding a new tool file and a new skill folder changes behavior without code
  changes. This gate is backed by [docs/TOOLS-AND-SKILLS.md](docs/TOOLS-AND-SKILLS.md) section 6 (worked
  examples with real output).

### 2. Open-source plan and its server (`03-open-source/`)
- `server/`: FastAPI adapter (`/invocations` SSE, `/ping`, model and agent
  listings, static UI).
- `01-native-box/`: native run with Strands Box (`box.toml`, `policy.dw`), Ollama for the
  open-weights model.
- `02-docker-compose/`: app + Ollama, Docker secrets.
- Packaging the pack: it is not inside the wheel, so each image copies the pack folder and sets
  `AGENT_PACK_DIR` ([design](docs/TOOLS-AND-SKILLS.md#5-the-pack-per-architecture)).
- Gate: server runs; switch between an OpenAI model and a local Ollama model; tools and skills
  listed from the live agent; no key visible to the browser or in the process listing.

### 3. Web UI (`02-web/`)
- `index.html`, `app.js`, `style.css`: no build step. Strands palette and frog mascot. Owner
  request: the frog jumps somewhere visible, on session start and when the model or mode is
  switched (CSS animation only, no library).
  Chat, model selector from the allowlist, switch divider with kept-message count, per-message
  tokens/latency/cost (hidden for `local` models), per-model totals, context tile, memory
  panel, tools and skills panel, mode selector.
- Gate: UI against the Phase 2 server; screenshots captured and inspected.

### 4. AWS plan (`04-aws/`): base and version A (Lambda)
- `01-base`: S3 + CloudFront (UI), Cognito.
- `02-lambda`: HTTP API with JWT authorizer, Lambda (zip built with `uv`), DynamoDB,
  Secrets Manager.
- Packaging the pack: the pack folder goes inside the Lambda zip with `AGENT_PACK_DIR` set; size
  limits to check at build are in [docs/TOOLS-AND-SKILLS.md](docs/TOOLS-AND-SKILLS.md#5-the-pack-per-architecture).
- Gate: `cdk synth` and `cdk-nag` clean; stack unit tests; smoke test script.

### 5. AWS version B (AgentCore)
- `03-agentcore`: Runtime (code deploy) with `customJwtAuthorizer`, AgentCore Memory,
  CloudFront origin for the runtime (hypothesis H1 in the architecture doc).
- Packaging the pack: inside the code zip or image; a pack change is a new runtime version.
- Gate: as phase 4. H1 verified or its fallback applied at first deploy.

### 6. Evals and observability (`05-evals/`)
-  context-retention experiment (scripted conversation, switch at turn N, deterministic
  `Contains` check plus an LLM judge, N ≥ 4 runs per model pair) and a trajectory check.
- OpenTelemetry through `OTEL_TRACES_EXPORTER`; Jaeger locally, CloudWatch on AWS.
- `METHODOLOGY.md` with the real numbers.
- Gate: numbers in the file match the report output.

### 7. Optional pieces, each behind an environment variable and off by default
- `03-open-source/03-kubernetes`, `04-opentofu`.
- agentgateway tool pool (per-invocation tool selection: pattern and evidence in
  [docs/TOOLS-AND-SKILLS.md](docs/TOOLS-AND-SKILLS.md#8b-tool-pool-showing-the-model-fewer-tools)); mem0 store; `04-aws/04-extras`: AgentCore Gateway and the
  self-hosted open-weights model on Lambda GPU + vLLM.

### 8. Documentation
Root `README.md` in the style of the owner's reference repos, diagrams exported to `images/`,
costs and cleanup, FAQ.
Gate: links resolve; gitleaks clean; PR ready.

## Decisions taken

- The agent is a Strands harness. Three modes: Toolbox (tools), Builder (skills, no shell),
  SDK Agent (contrast). Travel assistant is the default pack.
- Memory and session backends are environment variables; the default is in-process.
- Two clean tracks: open source (or free-tier APIs) and AWS. No FastAPI or Docker in the AWS
  track. AWS has Lambda and AgentCore versions.
- Streaming is SSE where the target supports it (FastAPI, AgentCore); the Lambda version
  returns one JSON document, as the Strands Lambda guide documents.
- Repository text in English; conversation with the owner in Spanish.

## Open points

- H1: CloudFront in front of the AgentCore Runtime endpoint is not documented; verify at first
  deploy.
- Anthropic models: key not present in the build session yet; provider written, untested.
- Not verifiable in the build sandbox: Docker, Ollama beyond CPU-size models, AWS deploys
  until `MODEL_SWAP_AWS_*` credentials exist, GPU inference.
