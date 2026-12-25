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

### 1. The agent and its core (`01-agent/`) (done, re-verified 2026-12-24)
- `packs/travel/`: `instructions.md`, `tools/travel.py`, `skills/trip-itinerary/`, `skills/budget-check/`.
- `model_swap/`: `agent.py` (three modes), `registry.py` (four providers: OpenAI, Anthropic,
  Bedrock, Ollama), `secrets.py`, `state.py`, `runner.py` (`run_turn`, `describe_agent`),
  `api.py` (the contract in [docs/API.md](docs/API.md)), `telemetry.py` (OTLP export).
- Gate (passed): `pytest` green offline; `01-agent/tests/live_swap.py` green against real
  OpenAI, Anthropic, Bedrock and Ollama in toolbox, builder and sdk; traces in Jaeger show
  `gen_ai.request.model` per model call and no key. Evidence:
  [05-evals/runs/2026-12-24-local.md](05-evals/runs/2026-12-24-local.md).

The phases below start after phase 1 and run in parallel where the "needs" line allows. Every
gate is `live_swap.py --url <deployment>` green with the four providers in the three modes, an
unauthenticated call rejected, and no key in events, logs or traces. Real models only.

### 2. Open-source track (`03-open-source/`), 100% open-source projects (done 2026-12-24 with the coding pack; Ollama on Fargate CPU is slow, Box not possible on Fargate)
- `server/`: FastAPI adapter over `model_swap.api` (SSE), serves `02-web/`. The only place
  FastAPI is used (`pip install ".[server]"`).
- Model servers and tools: Ollama for open weights; MCP (AAIF) for tools where a pack tool is
  served over MCP; AGENTS.md (AAIF) for repo guidance. OpenTelemetry to Jaeger.
- `04-opentofu/`: infrastructure as OpenTofu only. Test target: Amazon ECS on AWS Fargate, the
  container service Strands documents ([Fargate guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_fargate/)),
  with Ollama as a sidecar in the same task. Image built with Podman (CodeBuild if Podman fails),
  pushed to Amazon ECR. Not AgentCore: AgentCore Runtime is not a general container service.
- Needs: phase 1.

### 3. Web UI (`02-web/`) (done locally; frog and palette from strandsagents.com)
- `index.html`, `app.js`, `style.css`: no build step, talks only the [API contract](docs/API.md)
  (SSE or JSON). Strands palette and frog mascot (CSS animation on session start and on a model
  or mode switch). Chat, model selector, switch divider with kept-message count, per-message
  tokens/latency/cost (hidden for `local`), per-model totals, tools and skills panel, mode selector.
- Gate: tested in a real browser against every deployment; screenshots inspected.
- Needs: the contract (phase 1).

### 4. AWS track, base and version A (`04-aws/01-base`, `02-lambda`), AWS CDK only (done 2026-12-24, travel pack)
- `01-base`: Amazon Cognito, Amazon S3 + Amazon CloudFront for the UI.
- `02-lambda`: Amazon API Gateway (Cognito authorizer) to an AWS Lambda handler (zip, no Docker,
  no FastAPI), Amazon DynamoDB session store, AWS Secrets Manager for the provider keys, traces
  to CloudWatch.
- Gate: `cdk synth` and `cdk-nag` clean, then the common gate.
- Needs: phase 1.

### 5. AWS version B (`04-aws/03-agentcore`), AWS CDK only (done 2026-12-24, travel pack)
- Amazon Bedrock AgentCore Runtime (code deploy, JWT authorizer from the phase 4 Cognito),
  traces through the runtime's OpenTelemetry integration.
- Needs: phase 4 `01-base`.

### 6. Evals (`05-evals/`)
Reviewed with the owner after phases 2 to 5.

### 7. Later, out of this delivery
- AgentCore Gateway (AWS) and agentgateway (open source) for tools added by users.

### 8. Documentation
Root `README.md`, diagrams, costs and cleanup, FAQ. Gate: links resolve; gitleaks clean.

## Decisions taken

- The agent is a Strands harness. Three modes: Toolbox (tools), Builder (skills, no shell),
  SDK Agent (contrast). Travel assistant is the default pack.
- Memory and session backends are environment variables; the default is in-process.
- Two clean tracks. AWS: AWS CDK only, API Gateway + Lambda and AgentCore Runtime, no FastAPI,
  no Docker. Open source: open-source projects only (Strands, FastAPI, Ollama, MCP, OpenTelemetry,
  Jaeger), infrastructure in OpenTofu, tested on ECS Fargate.
- Streaming is SSE where the target supports it (FastAPI, AgentCore); the Lambda version
  returns one JSON document: managed Python Lambda runtimes cannot stream a response, and the
  Strands Lambda guide does not stream.
- One contract for every target ([docs/API.md](docs/API.md)): `POST /invocations` with an
  `action`, `GET /ping`, because AgentCore Runtime has only those two routes.
- Providers tested for real: OpenAI, Anthropic, Amazon Bedrock, Ollama. Others were removed
  from the registry rather than kept untested.
- Semantic tool selection is out of scope.
- Default pack: a coding assistant (skills per language and per task, MCP docs servers). Code runs
  in the harness shell only inside Strands Box; elsewhere in the Monty sandbox of
  `programmatic_tool_caller`. Lambda has no documented Box path (docs/ARCHITECTURE.md, Running code).
- Repository text in English; conversation with the owner in Spanish.

## Open points

- H1 resolved: CloudFront in front of the AgentCore Runtime endpoint is not documented, so the UI
  calls the runtime URL directly with the Cognito token (AgentCore answers CORS preflight with `*`;
  the token is still required).
- Phases 4 and 5 redeployed with the coding pack and Strands Box on AgentCore (2026-12-24). Open: Lambda
  29 s API Gateway timeout on turns that call several MCP servers.
