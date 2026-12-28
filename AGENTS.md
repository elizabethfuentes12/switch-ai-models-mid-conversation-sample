# AGENTS.md

Sample: one Strands harness agent that switches model mid-conversation (OpenAI, Anthropic,
Amazon Bedrock, Ollama) without losing the context, runnable on a laptop, in an open-source
stack (OpenTofu, AWS Lambda MicroVMs with Ollama inside) and on AWS (CDK: API Gateway + Lambda, AgentCore Runtime). Full design and phase order in `PLAN.md`; read it
before changing scope.

## Layout

Numbered folders in reading and deploy order; full tree and the reason for each piece in
`docs/ARCHITECTURE.md`.

- `01-agent/`: the agent. Python package `model_swap/` (`registry`, `secrets`, `state`, `agent`,
  `runner`, `api` = the request contract, `telemetry` = OTLP export), `packs/<name>/`
  (`instructions.md`, `tools/`, `skills/`, optional `mcp.json`), `tests/` (offline unit tests,
  `live_swap.py` real check, `live_core.py` memory and Ollama checks). Default pack `coding` (coding
  assistant: `check_python_syntax`, seven skills, MCP servers AWS Knowledge, DeepWiki, Context7);
  `travel` is a second example pack and the test fixture (one tool, `trip_dates`, two skills).
- `docs/`: `ARCHITECTURE.md` (design, file justification), `API.md` (the contract every
  deployment serves), `TOOLS-AND-SKILLS.md` (the pack: what the model receives, how to add a tool or skill).
- `02-web/`: static UI, no build step: `index.html`, `app.js`, `style.css`, `config.json` (API base and
  OIDC settings, no secrets). Open it through a server, not `file://`. The frog is the official
  Strands frog (strandsagents.com/favicon.svg, Apache-2.0) and the palette is the site's.
- `03-open-source/`: FastAPI `server/` (laptop and MicroVM adapter) and the AWS Lambda MicroVMs track
  (`04-opentofu-microvm/`, `broker/`, `microvm/`; own `03-open-source/AGENTS.md`). The ECS Fargate track was
  destroyed and deleted on 2026-12-27 (shared password, fixed cost, no per-user isolation).
- `images/`: `diagrams.py` builds every app's `images/architecture.drawio` + `.png` (draw.io AWS4 icons, logos from
  `images/logos/`: Simple Icons CC0, OpenAI from @lobehub/icons MIT, Strands frog Apache-2.0); `demo/` GIFs.
  Every app folder has its own `README.md` and `images/architecture.png`.
- `04-aws/`: CDK stacks `01-base`, `02-lambda`, `03-agentcore`.
- `05-evals/`: `runs/` (evidence of each real run), later the evals.

## Commands

- Setup: `uv sync --extra dev --extra aws --extra server` (from the repo root; `uv.lock` pins
  every package). Extras: `server` = FastAPI and uvicorn, open-source track only; `aws` =
  `strands-dynamodb-storage` (the dynamodb tests need it), `bedrock-agentcore` (AgentCore entrypoint),
  `pyjwt` (reads the caller's token there); `dev` = pytest, httpx, ruff, python-dotenv (the live checks
  read `.env`). The core install has no FastAPI and no python-dotenv; boto3 comes with strands-agents.
- Tests: `pytest` from the repo root (config in `pyproject.toml`; `01-agent/tests`). They use a
  `FakeModel` and open no network connection.
- Real check (opt-in, costs cents, the gate of every phase):
  `AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 .venv/bin/python 01-agent/tests/live_swap.py`
  needs `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, Bedrock access and, for the default chain, Ollama on
  `127.0.0.1:11434` with `qwen3:4b`. The owner asks NOT to run Ollama on the laptop: use
  `OLLAMA_HOST=http://127.0.0.1:9 --models openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,bedrock/openai.gpt-oss-120b-1:0`
  locally and test Ollama only on the cloud deployments. One conversation per mode, one provider per turn. Against a deployment:
  `--url <base-url>` with `AGENT_TOKEN` (a Cognito access token) set. `--models` and `--modes` override.
- Traces locally: run Jaeger v2 bound to localhost (`jaeger --set=extensions.jaeger_query.http.endpoint=127.0.0.1:16686
  --set=extensions.jaeger_query.grpc.endpoint=127.0.0.1:16685`) and set
  `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`; query `http://127.0.0.1:16686/api/v3/traces`.
- Lint and format: `ruff check --fix 01-agent && ruff format 01-agent`.
- Use another pack with no code change: `AGENT_PACK=travel`, or `AGENT_PACK_DIR=/path/to/pack` (same
  shape as `01-agent/packs/coding`: `instructions.md`, `tools/*.py`, `skills/<name>/SKILL.md`,
  `mcp.json`). The value is resolved to an absolute path. Files in `tools/` starting with `_` are
  private helpers and are not loaded. `AGENT_MCP=off` skips the pack's MCP servers.
- Record the README GIFs (real models, server running): `python 02-web/demo/record_demo.py` (needs
  Playwright with Chrome, ffmpeg, gifski, gifsicle); output `images/demo/demo-<mode>.gif`.
- See what the model is given in each mode: `python 01-agent/tests/show_agent.py` (offline, not
  collected by pytest).
- Secrets scan: `gitleaks detect --source . --redact` (runs in pre-commit too).
- Open-source server locally: `uv run uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080 --env-file .env`
  (serves the four page files of `02-web/` at `/`; `live_swap.py --url http://127.0.0.1:8080` passed on 2026-12-24).
- AWS track: deploy, test, token and destroy commands in `04-aws/README.md` (its own `04-aws/AGENTS.md`).
  The Lambda zip leaves out the OpenTelemetry packages (the ADOT layer ships them); the AgentCore zip
  takes OpenTelemetry, `protobuf` and `pyyaml` from `aws-opentelemetry-distro`, not from `uv.lock`.
- Open-source track commands: `03-open-source/README.md`.

## Conventions

- Python 3.13, pinned dependencies, `ruff` for lint and format.
- Credentials come only from environment variables (local shell or `uvicorn --env-file .env`, ECS
  secrets, Strands Box routes, AWS Secrets Manager). Never in code, logs, traces, the browser payload, or this file.
- Model ids reach the server only through the allowlist in `model_swap/registry.py`.
- "Open source model" means open weights running on infrastructure you control (Ollama).
  Bedrock models are labeled "managed", including open-weight ones such as `gpt-oss-120b`.
- Providers are the four tested for real (`openai`, `anthropic`, `bedrock`, `ollama`). Do not add
  a provider without a real `live_swap.py` run. Model ids are current ones (checked against each
  provider's model list on 2026-12-24); refresh them the same way.
- Switching the model uses the documented `ModelRouter` (model routing guide): `registry.build_router()`
  builds one over the usable allowlisted models and `UserChoice` serves the spec passed in
  `invocation_state["model_spec"]` (`registry.INVOCATION_KEY`) on each turn. Never use the key `"model"`:
  the SDK tool executor overwrites `invocation_state["model"]` with `agent.model` before every tool call.
  The last model that answered is recorded by an `AfterModelCallEvent` hook only on a successful call.
  Do not assign `agent.model` (not documented), and do not add middleware or a second history store. Adapters call only `api.handle(body)` (docs/API.md) and
  serialize its events; `POST /invocations` + `GET /ping` on every target.
- Tracks: AWS infrastructure only with AWS CDK, never FastAPI or Docker there (API Gateway +
  Lambda handler, AgentCore entrypoint). Open-source track only open-source projects,
  infrastructure only with OpenTofu, on AWS Lambda MicroVMs (not AgentCore).
- The registry builds each provider with the class and `CacheConfig` the harness would pick for a
  `provider/name` string; `create_harness(caching=None)` because caching is set on the instance.
- Every local service binds to `127.0.0.1` (Ollama, Jaeger). Never print or commit an account id;
  cost numbers are printed with 6 decimals so they never look like one to the secret scanner.
- Pack tools load as objects (`load_tools_from_file_path`), not path strings: duplicate tool names
  across files raise, a public file without a tool raises naming the file. Do not switch back to path
  strings (tools become dynamic and duplicates are replaced silently).
- The harness `environment` plugin is off (`builtin_plugins=[]`); only the date is injected with a
  `ContextInjector`. That plugin put the server's `AGENTS.md`, working directory and platform in the
  model input.
- The pack is not inside the wheel. Every image or zip copies the pack folder and sets
  `AGENT_PACK_DIR`. No hot reload: a new tool or skill is seen by the next agent build.
- Builder mode gets the harness `read`, `write`, `edit` and `shell` only with `AGENT_SANDBOX=box`,
  meaning the process runs inside Strands Box. Elsewhere it has `programmatic_tool_caller` (Monty)
  only: `read` alone could reach `/proc/self/environ` with temporary AWS credentials. Never set
  `AGENT_SANDBOX=box` outside Box. Skills are self-contained `SKILL.md` files for the same reason.
  Per-runtime state in `docs/ARCHITECTURE.md`, "Running code".
- Ollama gets `options={"num_ctx": OLLAMA_NUM_CTX}` (default 16384): without it Ollama's server
  truncates long prompts silently (seen in its log). Size Ollama hosts for that window.
- Every turn has execution limits (Strands production guide): `limits={"turns": AGENT_MAX_TURNS}` (25) and,
  where the host has a deadline, `TURN_DEADLINE_SECONDS` through `cancel_signal` (Lambda 25, AgentCore/Box
  270); a cancelled turn ends with `stop_reason: cancelled`.
- Errors: input errors carry our own message; anything else reaches the client only as
  `<model> failed (<ExceptionType>)` or a generic message, with the details in the server log. Tool inputs,
  tool results (redacted before the 2000-character cut) and streamed text (across chunks) are redacted; log
  redaction is a `logging` record factory (`secrets.install_log_redaction`).
- Every change must be backed by the current documentation of Strands, AWS or the tool in use, cited in a
  comment or in `docs/`. Audits with the doc behind each line are in `.scratch/audit/` (not tracked).
- Tests must not contain literal strings shaped like API keys (gitleaks flags them); build fake
  keys at runtime. Run `gitleaks detect --source . --redact` and read its exit code before committing.
- Repository text is English; the owner's conversation is Spanish.
- `.scratch/` and `.probe-venv/` at the workspace root are build-sandbox scratch, not part of
  the repository.

## State

- Phase 0 (skeleton, governance, gitleaks, pre-commit) done.
- Phase 1 (agent core) done and re-verified on 2026-12-24 (`pytest` then 54 passed offline, 68 on 2026-12-27);
  `live_swap.py` green with real `openai/gpt-6-luna`, `anthropic/claude-haiku-5-5`,
  `bedrock/us.amazon.nova-2-lite-v1:0` and `ollama/qwen3:4b` in toolbox, builder and sdk (codeword
  and an earlier tool result recalled across providers, builder loads a skill); Jaeger traces show
  every model in `gen_ai.request.model` and no key. Evidence: `05-evals/runs/2026-12-24-local.md`.
- Changes in that pass: registry reduced to the four tested providers (Gemini, Groq, OpenRouter,
  Mistral, generic OpenAI-compatible and the missing `lambda_vllm` module removed), current model
  ids, prompt caching configured on the instances, `api.py` contract, `describe_agent`,
  `telemetry.py`, `live_swap.py` replaces `smoke_openai.py`, dependencies pinned with `uv.lock`,
  FastAPI moved to the `server` extra.
- Skill loading is model-dependent (older table in `docs/TOOLS-AND-SKILLS.md` section 8).
- `03-open-source/server/app.py` (FastAPI SSE adapter) written and verified locally with the real
  four-provider check over HTTP; uses FastAPI's own `EventSourceResponse` and `max_body_size`.
- Phase 3 (web UI) verified locally on 2026-12-24 in Chrome with real models in the three modes
  (evidence `05-evals/runs/2026-12-24-web-local.md`). Sign-in tested only against a stub identity
  provider; not yet against Cognito, AWS or ECS.
- Coding pack is the default since 2026-12-24: `live_swap.py` green with MCP on in the three modes
  with real OpenAI, Anthropic, Bedrock and Ollama (evidence `05-evals/runs/2026-12-24-local-coding.md`,
  including the Ollama truncation finding). `runner` stores the last model in `agent.state`, so a new
  process (cold start, new AgentCore session) still reports `model_switched`.
- Phases 4 and 5 deployed on 2026-12-24 (stacks `ModelSwapBase`, `ModelSwapLambda`, `ModelSwapAgentCore`,
  us-east-1): 401 without a token, `live_swap.py --url` green on both, history across cold starts,
  traces with every model, no key in logs. Deployed with the travel pack, before the coding pack.
- Phase 2 redeployed on 2026-12-24 with the coding pack (`03-open-source/04-opentofu`, images built by
  AWS CodeBuild, ECS Fargate ARM64 8 vCPU / 16 GB behind CloudFront and an internal ALB; Caddy basic
  auth, password in Secrets Manager `model-swap-oss/auth`): 401 without or with a wrong password,
  `live_swap.py --url https://agent:<password>@<domain>` green in three modes, Ollama `truncated = 0`
  with `n_ctx` 16384, MCP tools present, no key in logs or traces. The old Ollama image with Ollama's
  identity key was deleted from ECR. Evidence `05-evals/runs/2026-12-24-oss-fargate.md`.
  Ollama on Fargate CPU is slow on coding prompts: 280 to 1,185 s per turn (`qwen3:4b` writes long
  reasoning; `think: false` did not shorten it in a local test). Cost left running: about 8.3 USD per day.
  The OpenTofu state is local and gitignored in `03-open-source/04-opentofu/`: do not delete it.
  Strands Box cannot run on Fargate (needs namespaces and seccomp/AppArmor settings Fargate does not allow);
  the documented alternative is EKS on EC2.
- All work is on `main`; no worktrees or folders outside the repository. Local tooling (Playwright
  venv, Jaeger binary, logs, frames) lives in `.scratch/` (gitignored).
- AWS stacks redeployed with the coding pack on 2026-12-24 (`05-evals/runs/2026-12-24-aws-coding.md`):
  401 without a token, `live_swap.py --url` green on both, cold start and new session keep the history,
  0 key hits in 120,709 log events. AgentCore runs every turn inside Strands Box v0.4.1
  (`AGENT_SANDBOX=box`, `04-aws/03-agentcore/box_runner.py`): builder wrote a Python test and ran it with
  `shell` (PASSED); Box denied `/proc/self/environ`, `curl`, an unlisted host and the app folder. The
  provider keys stay outside the box (egress routes add them). Box allows the MCP hosts listed in the
  pack's `mcp.json`. Box adds about 7 s per AgentCore request.
- Lambda streamed on 2026-12-26 (Lambda Web Adapter + `server.py`); reverted on 2026-12-27 to the buffered
  handler of the Strands Lambda guide (see the 2026-12-27 entry). MCP connections are per agent, as the
  Strands Lambda guide recommends (shared clients can leak state between users). The router refactor of
  2026-12-26 replaced `agent.model = ...` by `ModelRouter` + `UserChoice`, removed the S3
  session backend, the `_FILE` / `/run/secrets` credential lookups and the `_mcp_clients` cache, and added
  `tool_filters` to the coding pack's `aws_knowledge` server (two tools instead of five).
  Every conversation and memory is scoped to the authenticated user: `api.handle(body, user_id)` (the adapter
  sets it from its authentication, never from the body), sessions under `sessions/<user_id>/`, one memory store
  `user-<user_id>` per user (Strands: scoped store per tenant). Long-term memory is off until a storage is named:
  `MEMORY_STORE` (none by default; memory, file, dynamodb) gives the harness (and sdk mode, through
  `MemoryManager`) the user's `FileMemoryStore` with `extraction=True`; `aux_model` (`MEMORY_EXTRACTOR_MODEL`, default the default chat
  model) runs extraction, because with a router the SDK would use the first candidate (local Ollama). The
  runner calls `agent.shutdown()` when it evicts an agent so pending extraction is written. Real run: facts
  told to `openai/gpt-6-luna` in one session were recalled by `anthropic/claude-haiku-5-5` in another. 
  Deployed stacks still run the previous core until redeployed.
- The UI and `live_swap.py` send `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id` (session id padded to
  33 characters) to AgentCore so a conversation keeps its microVM and workspace.
- Not verified yet: Strands Box locally on macOS. See `PLAN.md`.
- 2026-12-27, doc-backed review of every app (owner's request: everything supported by current docs).
  Core: model key `model_spec` (a real tool turn broke with `"model"`; found by `live_swap.py`, covered by
  `test_model_choice_survives_a_tool_call_in_the_turn`), last model recorded by hook (the old xfail bug is
  fixed), execution limits, generic error messages, redaction fixed (record factory, tool input, chunks,
  redact-then-cut), harness gets `storage=` with the custom session manager (`save_latest_on="message"`),
  sdk mode gets the date injector, telemetry options 1/2 of the traces guide, registry caches, Ollama host
  127.0.0.1 via the `ollama` client, no Bedrock `region_name`, optional DynamoDB TTL `STATE_TTL_DAYS`.
  Packs: coding has seven trimmed skills, travel has one tool (`trip_dates`, no invented data).
  UI: OIDC discovery and access token only, narrower CSP, screenshots removed.
  AWS: Lambda is the buffered handler of the Strands Lambda guide (that guide does not stream; streaming
  needs Fargate per the guide), `{"events": [...]}`, 29 s; AgentCore has its own execution role (the
  "direct deploy execution role" page, no AgentCore Identity token actions), Box gets the request through
  `REQUEST_FILE`; table TTL `expireAt` (30 days); CSP `frame-ancestors 'none'`; UI publishes four files.
  Open-source: circuit breaker, no `init-tmp`, split auth secrets, Caddy headers and log, Ollama
  `OLLAMA_CONTEXT_LENGTH`, MicroVM image fix (`OLLAMA_URL` vs `OLLAMA_HOST`, the cause of its failed
  build). `pytest` 68 passed; local `live_swap.py` green in three modes with OpenAI, Anthropic, Bedrock
  Nova and Bedrock gpt-oss-120b (no Ollama, `.scratch/live-local-2026-12-27.log`); `cdk synth` with
  cdk-nag clean on the three stacks. Deployed the same day to us-east-1 (ModelSwapBase, ModelSwapLambda,
  ModelSwapAgentCore, UI, Fargate task definition 5, Lambda MicroVMs variant) and checked live: 401 without
  credentials everywhere, `live_swap.py --url` green on Lambda, AgentCore and Fargate (Fargate with Ollama in
  the task), cold start and new AgentCore session keep the history, MicroVM denial checks and an
  OpenAI -> Anthropic -> Ollama switch inside one MicroVM green, 0 credential hits in 22,495 log events.
  The runs found three more bugs, fixed: the `"model"` key (above), the MicroVM broker's missing
  `lambda:PassNetworkConnector`, and a codeword check that missed U+2011. Evidence:
  `05-evals/runs/2026-12-27-all-tracks.md`. The failed `model-swap-mvm-image` stack was deleted and rebuilt.
- 2026-12-27, later: Fargate destroyed (47 resources) and its code removed; the open-source track is the Lambda
  MicroVMs variant only. MicroVM sign-in: Cognito admin-created users, no MFA, passwordless email code (EMAIL_OTP,
  Essentials plan, email through SES with `TF_VAR_email_sender`, never committed): configured in `auth.tf`/`ses.tf`,
  applied only after the sender address is verified in SES. The OTel Lambda layer ARN comes from `OTEL_LAYER_ARN` at
  deploy time (no ARN in the repo). Architecture diagrams and one README per app folder added (`images/diagrams.py`).
