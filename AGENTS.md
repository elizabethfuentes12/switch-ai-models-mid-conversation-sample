# AGENTS.md

One Strands Agents harness agent ("the agent") that switches model on every turn (OpenAI, Anthropic, Amazon
Bedrock, Ollama, and other providers through LiteLLM) and keeps the conversation. Open source first: it runs on a laptop or as one container image
(FastAPI, agent, Ollama) on any container platform; this repo deploys that image on AWS Lambda MicroVMs (OpenTofu).
AWS CDK deploys it two other ways, each on its own: AWS Lambda behind Amazon API Gateway, or Amazon Bedrock AgentCore Runtime. The
default pack makes it a coding assistant; other packs (tools, skills, MCP servers) make it another agent.
`05-evals` holds Strands Evals SDK experiments for users, not run records. Each app
folder has its own `README.md` and `images/architecture.png`; `01-agent`, `02-web`, `03-open-source` and `04-aws`
have their own `AGENTS.md`.

```mermaid
flowchart LR
  user["Browser or script"] --> web["02-web: static page"]
  user --> hosts
  web --> hosts
  subgraph hosts["Hosts: adapters call only api.handle"]
    laptop["Laptop: FastAPI (03-open-source/server)"]
    lambda["AWS Lambda + API Gateway (04-aws/02-lambda)"]
    agentcore["AgentCore Runtime + Strands Box (04-aws/03-agentcore)"]
    mvm["Container image: FastAPI + agent + Ollama (03-open-source); here on a Lambda MicroVM per user"]
  end
  hosts --> agent["01-agent: harness agent, ModelRouter + UserChoice"]
  agent --> models["OpenAI, Anthropic, Amazon Bedrock, Ollama; others through LiteLLM"]
  agent --> mcp["Tools: the pack on a laptop; agentgateway (laptop, tools MicroVM) or AgentCore Gateway (AWS)"]
  agent --> store["Session storage per user: memory, file, DynamoDB"]
```

## Commands

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server --extra evals  # Python 3.13; 01-agent/uv.lock pins every package
(cd 01-agent && .venv/bin/pytest)                                   # offline tests, FakeModel, no network
04-aws/.venv/bin/python 04-aws/scripts/check-synth.py               # offline CDK checks: AgentCore role, CLI client, Lambda concurrency
01-agent/.venv/bin/ruff check --fix --config 01-agent/pyproject.toml . && 01-agent/.venv/bin/ruff format --config 01-agent/pyproject.toml .  # from the root: inside 01-agent ruff sorts imports differently
gitleaks detect --source . --redact                # before every commit
uv run --project 01-agent uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080 --env-file .env   # chat at /, compare at /compare.html
03-open-source/scripts/gateway.sh   # optional: MCP servers behind agentgateway; add AGENT_MCP_CONFIG=03-open-source/gateway/mcp.json MCP_GATEWAY_URL=http://127.0.0.1:3000/mcp to the server
# real check: keys in the environment, Bedrock through AWS_PROFILE; skip a local Ollama with a closed port
AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 OLLAMA_HOST=http://127.0.0.1:9 01-agent/.venv/bin/python 01-agent/tests/live_swap.py \
  --models openai/gpt-6-luna,anthropic/claude-haiku-5-5,bedrock/us.amazon.nova-2-lite-v1:0,bedrock/openai.gpt-oss-120b-1:0
cd 05-evals && ../01-agent/.venv/bin/python context_after_switch.py   # also tools_per_mode.py
AWS_PROFILE=<your-profile> BEDROCK_ENABLED=true OLLAMA_HOST=http://127.0.0.1:9 01-agent/.venv/bin/python 05-evals/mode_tokens.py  # tokens per mode, README table
uv run --project 01-agent python images/diagrams.py                   # rebuild every architecture.drawio + .png (needs draw.io desktop)
.scratch/pw-venv/bin/python 02-web/demo/record_demo.py --modes toolbox,builder,sdk,tour,compare   # README GIFs, server running
```

Deploy, test and destroy: `04-aws/README.md` (CDK; `EMAIL_SENDER` names the SES sender) and `03-open-source/README.md` (OpenTofu; the module's own steps in `03-open-source/opentofu/README.md`).

## Conventions

- Model per turn: `ModelRouter` with `UserChoice` reading `invocation_state["model_spec"]` (`registry.INVOCATION_KEY`).
  Never the key `"model"`: the SDK tool executor overwrites it with `agent.model` before each tool call. Never assign
  `agent.model`. The last model that answered is recorded by an `AfterModelCallEvent` hook.
- Adapters call only `model_swap.api.handle(body, user_id)` and serialize its events (`docs/API.md`); the user id comes
  from authentication, never from the body. `POST /invocations` and `GET /ping` on every host.
- Tools in a deployment come only from a gateway (`AGENT_PACK_TOOLS=off` + `AGENT_MCP_CONFIG`): agentgateway in one
  shared tools MicroVM (`03-open-source/gateway`, `opentofu/tools.tf`) or AgentCore Gateway (`04-aws/04-gateway`, the
  pack tool as a Lambda target). A new tool or MCP server goes into the gateway, never into the agent image. Tool names
  differ per gateway (`tools_<target>_<tool>`, `gateway_<target>___<tool>`): skills must not hardcode them.
- Models only through the allowlist `01-agent/model_swap/models.json`. Builders: `openai`, `anthropic`, `bedrock`,
  `ollama`, and `litellm` for any other LiteLLM provider (the entry names its key in `key`; `litellm` extra, laptop only: the image and the AWS zips do not install it). A new
  builder needs a live `live_swap.py` run. "Open source model" = open weights you host (Ollama); Bedrock models are "managed".
- Every turn has `limits={"turns": AGENT_MAX_TURNS}` (25) and, where the host has a deadline,
  `TURN_DEADLINE_SECONDS` (Lambda 25, AgentCore 270). Errors reach the client as `<model> failed (<Type>)`; details
  go to the log. Logs, tool inputs, tool results and streamed text are redacted.
- Builder mode gets file and shell tools only with `AGENT_SANDBOX=box` (inside Strands Box). Never set it elsewhere.
- Credentials only from environment variables or AWS Secrets Manager. Never in code, logs, traces, the browser or
  any doc. No account ids, ARNs, domains, pool or client ids, emails or profile names in tracked files; use
  `<placeholders>`. The OpenTelemetry Lambda layer ARN comes from `OTEL_LAYER_ARN` at deploy time.
- Local services bind to `127.0.0.1`. Exception: the two MicroVM ports (8080 app, 9000 hooks), reachable only
  through the MicroVM endpoint with a token (the page reaches it through CloudFront `/mvm/*`).
- Do not run Ollama on a development laptop: test Ollama on the MicroVM deployment; locally use a closed
  `OLLAMA_HOST` as above.
- Every change cites the current documentation of Strands, AWS or the tool it uses (comment or `docs/`).
- Tests contain no literal key-shaped strings; build fake keys at runtime.
- Docs: English, question headings, TRK params on AWS/Strands links, rules in `~/.claude/commands/readme.md` and
  `~/.claude/skills/fision/references/ai-tells.md`. Each app folder keeps a README and an `images/architecture.png`
  generated by `images/diagrams.py` (official AWS4 icons, logos in `images/logos/`).
- The root README keeps one GIF per mode (`images/demo/demo-toolbox.gif`, `demo-builder.gif`, `demo-sdk.gif`), each
  showing a model switch that keeps the conversation, plus `demo-tour.gif` (the three modes and what each gives the
  model), `demo-compare.gif` and `demo-ollama.gif` (GPT-6 Luna, then Qwen3 in Ollama on the MicroVM deployment), with
  a short explanation of each. Re-record them with `record_demo.py` after a UI change (`--modes ollama` with `--url`
  and `AGENT_TOKEN` against the MicroVM page); recordings never start a local Ollama.
- All work goes to `main`. No new branches.

## Adding a provider through LiteLLM

Supported in code, not deployed: the repo has no Gemini or Mistral credentials, and only OpenAI and Anthropic
were run through LiteLLM. With the provider's API key:

1. Laptop: `uv sync --project 01-agent ... --extra litellm`; add an allowlist entry with `litellm/` before
   LiteLLM's model id and the key's name in `key` (`01-agent/README.md`, "Can I add another model provider?").
   Export the key. Check it with `live_swap.py --models` including the new spec, three modes.
2. Container image: add `--extra litellm` to the `uv sync` in `03-open-source/microvm/Dockerfile`. Add the key
   to the `jq` object that builds `TF_VAR_provider_keys` in `03-open-source/scripts/deploy-microvm.sh` (and the
   `provider_keys` description in `opentofu/variables.tf`), then deploy with a higher `PROVIDER_KEYS_VERSION`.
3. AWS Lambda or AgentCore: add `--extra litellm` to the `uv export` in `04-aws/scripts/build-lambda-zip.sh`
   (check the zip stays under the size limits in `04-aws/README.md`), add the key name to `NAMES` in
   `04-aws/scripts/set-provider-keys.py`, run it, rebuild and `cdk deploy`. Inside Strands Box the provider's
   host needs an egress route with the key (`04-aws/03-agentcore`).
4. Use a custom allowlist with `MODEL_ALLOWLIST_FILE`, or add the entry to `models.json` only after step 1 passed.

## Always / Ask first / Never

- Always: run `pytest`, `ruff` and `gitleaks` before a commit (and `check-synth.py` after a change in `04-aws`); update the README and AGENTS.md of the app you touch.
- Ask first: `git push`, any deploy or destroy, IAM or Cognito changes, DNS changes, deleting resources or branches.
- Never: commit credentials or identifiers, assign `agent.model`, add middleware or a second history store, run two
  `tofu apply` on the same state at once, set `AGENT_SANDBOX=box` outside Box.

## State

- Deployed in us-east-1: `ModelSwapBase`, `ModelSwapGateway`, `ModelSwapLambda`, `ModelSwapAgentCore` and the Lambda MicroVMs track
  (email-code sign-in through Amazon Cognito and SES, no MFA, admin-created users). Redeployed and checked on 2026-12-28:
  401 without a token, `live_swap.py --url` green on Lambda and AgentCore, the ten MicroVM checks and a switch to
  Ollama inside a MicroVM, every UI serves the compare page. Security fixes checked on 2026-12-28: AgentCore role without
  AgentCore Identity token actions, CLI app client without OAuth, reserved concurrency 5 on the agent Lambda, the CSP header
  on the MicroVM page, `04-aws/scripts/check-synth.py` green. Each deployment has its own page (Lambda and AgentCore one
  site each, `deploy-ui.sh lambda|agentcore`) and the same emailed-code sign-in; people are added with `users.sh add`
  (`03-open-source/scripts`, `04-aws/scripts`).
- Gateways checked on 2026-12-28: on Lambda and AgentCore every tool comes through `ModelSwapGateway` (`live_swap.py
  --url` green, `check_python_syntax` as a Lambda target, a builder `programmatic_tool_caller` call through it, 0
  secret hits in 22,237 log events); on MicroVMs through the tools MicroVM (ten checks of `check-denials.sh`, a model
  turn calling the pack tool there, then a switch that kept the context).
- Records of live runs: `.scratch/runs/`, local and gitignored (not published). Docs give the date of a check, never a link to a run.
- Not verified: an emailed code typed into a browser (the code email itself was checked), Strands Box on macOS, a scripted
  `live_swap.py --url` against a MicroVM endpoint, LiteLLM with a provider other than OpenAI and Anthropic (Gemini,
  Mistral), the compare page against a deployment with sign-in, the tools MicroVM's replacement at 7 h and its resume
  after a suspend, the Lambda gateway `auth` block refreshing an expired token in a warm environment.
