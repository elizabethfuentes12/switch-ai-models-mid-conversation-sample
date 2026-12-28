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

### 1. The agent and its core (`01-agent/`) (done; re-verified 2026-12-24 and 2026-12-27)
- `packs/coding/` (default: `check_python_syntax`, seven skills, `mcp.json`) and `packs/travel/` (`trip_dates`, two skills).
- `model_swap/`: `agent.py` (three modes), `registry.py` (four providers: OpenAI, Anthropic,
  Bedrock, Ollama; the model per turn through `ModelRouter` + `UserChoice`), `secrets.py`, `state.py`
  (storage scoped per user), `runner.py` (`run_turn` with turn limit and deadline, `describe_agent`),
  `api.py` (the contract in [docs/API.md](docs/API.md)), `telemetry.py` (OTLP export).
- Gate (passed): `pytest` green offline; `01-agent/tests/live_swap.py` green against real
  OpenAI, Anthropic, Bedrock and Ollama in toolbox, builder and sdk; traces in Jaeger show
  `gen_ai.request.model` per model call and no key. Evidence:
  [05-evals/runs/2026-12-24-local.md](05-evals/runs/2026-12-24-local.md) and, for the current core,
  [05-evals/runs/2026-12-27-core-local.md](05-evals/runs/2026-12-27-core-local.md).

The phases below start after phase 1 and run in parallel where the "needs" line allows. Every
gate is `live_swap.py --url <deployment>` green with the four providers in the three modes, an
unauthenticated call rejected, and no key in events, logs or traces. Real models only.

### 2. Open-source track (`03-open-source/`), open-source application stack on AWS Lambda MicroVMs (Fargate version done 2026-12-24 and removed 2026-12-27; MicroVMs verified 2026-12-27, email sign-in not applied yet)
- `server/`: FastAPI adapter over `model_swap.api` (SSE), serves `02-web/`. The only place
  FastAPI is used (`pip install ".[server]"`).
- Model servers and tools: Ollama for open weights; MCP (AAIF) for tools where a pack tool is
  served over MCP; AGENTS.md (AAIF) for repo guidance. OpenTelemetry to Jaeger.
- `04-opentofu-microvm/`, `broker/`, `microvm/`: infrastructure as OpenTofu only. One AWS Lambda MicroVM per user
  (FastAPI, the agent and Ollama `qwen3:4b` inside), started by a broker Lambda behind an API Gateway HTTP API with a
  Cognito JWT authorizer. Sign-in: Cognito, admin-created users, a code sent by email through Amazon SES, no MFA.
  The email code is configured in code and **not applied yet**: it waits for the SES sender address to be verified.
  The first host of this phase, ECS on AWS Fargate (shared password, about 8.3 USD per day, no per-user isolation,
  no Strands Box), was tested on 2026-12-24 and removed on 2026-12-27; its runs stay in `05-evals/runs/` as history.
- Gate (2026-12-27): broker and MicroVM denial checks green; OpenAI, then Anthropic, then Ollama inside one MicroVM keeps
  the context ([evidence](05-evals/runs/2026-12-27-all-tracks.md)). Not met yet: sign-in with the email code.
- Needs: phase 1.

### 3. Web UI (`02-web/`) (verified locally only; frog and palette from strandsagents.com)
- `index.html`, `app.js`, `style.css`: no build step, talks only the [API contract](docs/API.md)
  (SSE or JSON). Strands palette and frog mascot (CSS animation on session start and on a model
  or mode switch). Chat, model selector, switch divider with kept-message count, per-message
  tokens/latency/cost (hidden for `local`), per-model totals, tools and skills panel, mode selector.
- Gate: tested in a real browser against every deployment. **Met locally only** against a stub identity
  provider ([02-web/README.md](02-web/README.md)); not yet run against Cognito on the current AWS code or against
  the MicroVM sign-in.
- Needs: the contract (phase 1).

### 4. AWS track, base and version A (`04-aws/01-base`, `02-lambda`), AWS CDK only (deployed and gated 2026-12-24; redeployed and gated 2026-12-27)
- `01-base`: Amazon Cognito, Amazon S3 + Amazon CloudFront for the UI.
- `02-lambda`: Amazon API Gateway REST API (Cognito authorizer, Lambda proxy) to a plain buffered
  AWS Lambda handler (zip, no Docker, no FastAPI, no streaming), Amazon DynamoDB session and memory store
  (30-day expiry), AWS Secrets Manager for the provider keys, traces to CloudWatch.
- Gate: `cdk synth` and `cdk-nag` clean, then the common gate. Met on the current code on 2026-12-27
  ([evidence](05-evals/runs/2026-12-27-all-tracks.md)). The ADOT layer ARN is given at deploy time in `OTEL_LAYER_ARN`.
- Needs: phase 1.

### 5. AWS version B (`04-aws/03-agentcore`), AWS CDK only (deployed and gated 2026-12-24; redeployed and gated 2026-12-27)
- Amazon Bedrock AgentCore Runtime (code deploy, own execution role, JWT authorizer from the phase 4 Cognito),
  every turn inside Strands Box, traces through the runtime's OpenTelemetry integration.
- Gate: met on the current code on 2026-12-27 (401 without a token, `live_swap.py --url` green, history kept in a new
  runtime session). Box cancellation and forced-termination cleanup not checked.
- Needs: phase 4 `01-base`.

### 6. Evals (`05-evals/`)
`05-evals/runs/` holds the evidence of real runs, indexed in [05-evals/README.md](05-evals/README.md); the evals
themselves are not written. Reviewed with the owner after phases 2 to 5.

### 7. Later, out of this delivery
- AgentCore Gateway (AWS) and agentgateway (open source) for tools added by users.

### 8. Documentation
Root `README.md`, diagrams, costs and cleanup, FAQ. Gate: links resolve; gitleaks clean.

## Decisions taken

- The agent is a Strands harness. Three modes: Toolbox (tools), Builder (skills; `shell`, `read`, `write`, `edit`
  only inside Strands Box), SDK Agent (contrast). The coding assistant is the default pack.
- The model per turn is chosen with a `ModelRouter` and one `UserChoice` strategy
  ([model routing](https://strandsagents.com/docs/user-guide/sdk/model-providers/model-routing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)); `agent.model` is never assigned.
- Session and long-term memory backends are environment variables (`SESSION_STORE`, default in-process;
  `MEMORY_STORE`, default `none`). Every conversation and memory is scoped to the authenticated user; the adapter
  sets the user, never the body. Every turn has a turn limit and, on hosts with a deadline, a wall-clock one.
- Two clean tracks. AWS: AWS CDK only, API Gateway + Lambda and AgentCore Runtime, no FastAPI,
  no Docker. Open source: open-source projects only (Strands, FastAPI, Ollama, MCP, OpenTelemetry,
  Jaeger), infrastructure in OpenTofu, hosted on AWS Lambda MicroVMs (one per user). ECS Fargate was the first host and
  was removed: one shared password, a fixed cost of about 8.3 USD per day, no per-user isolation.
- Streaming is SSE where the target supports it (FastAPI, AgentCore). The Lambda version does not stream: the
  [Strands Lambda guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_lambda/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) does not and
  sends streaming workloads to Fargate. It answers one JSON document and cancels a turn at 25 s (the REST integration
  times out at 29 s). The streaming experiment of 2026-12-26 was removed.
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
- Phases 4 and 5 were deployed and gated with the coding pack and Strands Box on AgentCore (2026-12-24) and again on
  the current code (2026-12-27).
- MicroVM sign-in by email code: configured, not applied; waits for SES sender verification. Browser sign-in against
  the Cognito flows is not verified.
- Strands Box locally on macOS: not verified. Box cannot run on Fargate (no longer a target) and the MicroVM variant does not use it.
- AgentCore answers CORS preflight with `*` (service behavior, no CDK option); API Gateway `cloud_watch_role=True`
  changes an account-wide setting ([04-aws/README.md](04-aws/README.md)).
