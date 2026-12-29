# AGENTS.md (03-open-source)

The open-source stack: the agent of `01-agent` behind FastAPI next to Ollama (`qwen3:4b`), one container image
that runs on any container platform. This folder deploys it on AWS Lambda MicroVMs (one per signed-in user, started
by a broker Lambda) with OpenTofu. `server/app.py` is also the laptop server.
Design, security table and troubleshooting are in `README.md`.

```mermaid
flowchart LR
  B["Browser"] -->|"page"| CF["CloudFront + S3"]
  B -->|"managed login"| CG["Cognito"]
  CG -->|"email code"| SES["SES sender"]
  B -->|"POST /session, access token"| AG["API Gateway HTTP API (JWT)"]
  AG --> BR["Broker Lambda"]
  BR --> DB["DynamoDB: sub to MicroVM id"]
  BR -->|"RunMicrovm"| MV
  BR -.->|"endpoint + 30-min token, port 8080"| B
  B -->|"POST /mvm/id/invocations, MicroVM token"| CF
  CF -->|"CloudFront Function picks the MicroVM host"| MV
  subgraph MV["MicroVM (hooks on port 9000, never in a token)"]
    F["FastAPI :8080"] --> A["agent"]
    A -->|"loopback"| O["Ollama qwen3:4b"]
  end
  A --> P["OpenAI / Anthropic / Bedrock"]
  A --> SM["Secrets Manager: provider keys"]
  A --> D["session and memory files on the MicroVM disk"]
```

## Key files

- `server/app.py`: only calls `model_swap.api.handle`. Owner is `local` on a laptop; in a MicroVM `AGENT_OWNER=""` and the `run` hook sets it once (turns get 503 until then).
- `gateway/`: the tools service, the agent's only source of tools in a deployment (optional on a laptop). `config.yaml` for agentgateway v1.8.1: a `pack` stdio target (`pack_server.py`, FastMCP serving the pack's `@tool` objects as is) and the three remote MCP servers, the AWS Knowledge two-tool allow-list as an `mcpAuthorization` rule, loopback, admin UI off. `mcp.json`: the agent's entry on a laptop. `Dockerfile`, `start.sh`, `hooks.py`: the tools image (any platform; `hooks.py` only for the MicroVM build). `scripts/gateway.sh` runs it on a laptop.
- `opentofu/tools.tf`: the tools image, its role (logs only), and the extra permissions of the execution role (`#tools` item, tokens for the tools image) and the broker (run, get, terminate the tools MicroVM).
- `microvm/`: `Dockerfile` (Lambda builds it in AWS from a zip), `start.sh` (Ollama on loopback, then `main.py`), `main.py` (app on 8080, hooks on 9000, one process; the tools MicroVM token loop), `mcp.json` (the tools MicroVM entry with `X-aws-proxy-auth` and `X-aws-proxy-port: 3000`).
- `broker/handler.py`: user = the token's `sub`; one DynamoDB item per `sub` (conditional put). Keeps the shared tools MicroVM under `#tools`. Replaces a MicroVM on an older image version (`IMAGE_VERSION`, `TOOLS_IMAGE_VERSION` from the stacks' `LatestVersion`).
- `opentofu/` (own `README.md` with the steps by hand): `auth.tf` Cognito, `ses.tf` sender, `image.tf` image via CloudFormation, `iam.tf` roles, `web.tf` page, `config.json`, the response headers policy (the page's CSP as a header, `local.page_csp`, on the page and `/mvm/*`) and the `/mvm/*` behavior whose CloudFront Function sends a call to the user's MicroVM (same origin, so no CORS preflight: the MicroVM endpoint rejects preflights).

## Commands

```bash
# Deploy (one at a time; waits for you to click the SES verification link)
AWS_PROFILE=<your-profile> EMAIL_SENDER=<you@example.com> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... [PACK=coding] 03-open-source/scripts/deploy-microvm.sh
AWS_PROFILE=<your-profile> 03-open-source/scripts/state-bucket.sh    # once per account: S3 state bucket + opentofu/backend.hcl
03-open-source/scripts/package.sh                                   # zips only; tofu reads .build/ even for destroy
AWS_PROFILE=<your-profile> 03-open-source/scripts/check-denials.sh  # 10 checks
03-open-source/scripts/users.sh add|delete <email>                  # no password, emailed code
03-open-source/scripts/users.sh test-token <name>                   # prints an access token; never paste it
uv run --project 01-agent uvicorn --env-file .env --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080
03-open-source/scripts/gateway.sh   # the tools service on a laptop; then start the server with AGENT_PACK_TOOLS=off
                                    # AGENT_MCP_CONFIG=03-open-source/gateway/mcp.json MCP_GATEWAY_URL=http://127.0.0.1:3000/mcp
cd 03-open-source/opentofu && tofu fmt -check && tofu validate
```

Needs tofu >= 1.11, aws CLI v2, jq, python3, zip, rsync, curl, shasum (uv only for the laptop run). No Docker. Destroy steps: README, "How do I remove the MicroVM deployment?".

## Environment

- `AWS_PROFILE`, `AWS_REGION` (default `us-east-1`, passed to OpenTofu as `TF_VAR_region`), `EMAIL_SENDER` (becomes `TF_VAR_email_sender`), `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` (sent as the ephemeral `TF_VAR_provider_keys` into a write-only secret attribute), `PACK`, `NAME` (users.sh, default `model-swap-mvm`).
- `TF_VAR_image_tag` is set by `deploy-microvm.sh` from `.build/image.tag`; set `TF_VAR_email_sender`, `TF_VAR_image_tag` and `TF_VAR_provider_keys` by hand for `tofu plan` and `tofu destroy`.
- `CORS_ORIGIN` (optional, `server/app.py`): allow one cross-origin page (`content-type`, `x-aws-proxy-auth`). Not set in the MicroVM image, where the page and the agent share the CloudFront origin.

## Gotchas

- `OLLAMA_HOST` is Ollama's bind address (no scheme), set only in `start.sh`. `main.py` reads `OLLAMA_URL`. One image-wide `OLLAMA_HOST` made `/ready` never return 200.
- The broker role needs `lambda:PassNetworkConnector` on both connectors for `RunMicrovm`; the MicroVMs guide's table omits it.
- Tokens never include port 9000. Do not add it.
- `main.py` flushes agents through `runner._CACHE` and `runner.reset_cache()`; change both together if `runner` gains a public shutdown.
- `AdditionalOsCapabilities = []` in `image.tf` is accepted by CloudFormation but the docs list only `["ALL"]`. If a service version rejects `[]`, use `["ALL"]` and say so in the README.
- Hook timeouts: ready and validate 600 s, run/resume/suspend/terminate 30 s.
- State: S3 bucket from `scripts/state-bucket.sh` (versioned, encrypted, TLS only), `backend.hcl` gitignored, native S3 lock file. Never delete the state bucket while resources exist.
- Provider keys: `TF_VAR_provider_keys` (ephemeral) into `secret_string_wo`; raise `provider_keys_version` (`PROVIDER_KEYS_VERSION`) to write new ones. No `-target` in the deploy: the SES wait is a precondition on the pool.
- A user created before the passwordless change keeps a password: delete and re-add it.
- `users.sh test-token` keeps the `<name>/test-users` secret outside OpenTofu; delete it by hand on teardown.
- agentgateway target names: letters and digits only. A `-` ends up in the tool name (`tools_<target>_<tool>`), and code from `programmatic_tool_caller` cannot call it.
- `gateway/mcp.json` and `microvm/mcp.json` set `"continue_on_error": false`: an unset variable or a gateway that is down fails the turn (the harness default would drop the tools silently). Do not add a check for it in `agent.py`; `MCPClient.load_servers` does it.
- The tools config stays loopback; only `gateway/Dockerfile` changes `bindAddress` to 0.0.0.0 (agentgateway documents no env substitution in its config). A MicroVM token is at most 60 minutes: `main.py` renews at 45 and rebuilds idle agents only (a busy one goes at the next 5-minute check).
- `AWS::Lambda::MicrovmImage` requires `EnvironmentVariables` even when empty (CloudFormation rejected the tools stack without it).
- `deploy-microvm.sh` stops if it cannot read the state: treating that as a first deploy would apply `publish_web=false` and delete the page.
- Open conversations keep their tool list after a gateway reload; `runner.describe_agent` (the page's side panel) is cached per process.
- `local.page_csp` in `web.tf` repeats the `<meta>` CSP of `02-web/index.html` and `compare.html` plus `frame-ancestors 'none'`. The browser enforces both, so a host added to one must be added to the other.
- Conversations live on the MicroVM disk (`SESSION_STORE=file`, `MEMORY_STORE=file`) and end with the MicroVM (at most 8 h).

## Boundaries

- Always: run `bash -n scripts/*.sh` and `tofu fmt -check && tofu validate` after editing scripts or `.tf` files; keep this file and `README.md` in step with `deploy-microvm.sh`.
- Ask first: `tofu apply` or `destroy`, `deploy-microvm.sh`, anything that sends an email or starts a MicroVM.
- Never: add `--workers` to uvicorn (in-memory sessions); put provider keys in code, plan or state; commit account ids or the sender email; expose port 9000 in a token.

## State

- Verified on 2026-12-28 with the current code: the CloudFront page and `/mvm/*` send the full CSP header, HSTS, `X-Frame-Options`, `nosniff` and `no-referrer`; headless Chrome loads the page and the compare page with no CSP error, and the signed-in page lists the 7 models; both images build, the ten checks of `check-denials.sh` (with the tools MicroVM: 403 without a token and with a user's token, the user's agent lists `tools_pack_check_python_syntax`), and a toolbox turn in a user MicroVM where GPT-6 Luna called `tools_pack_check_python_syntax` through the tools MicroVM and Claude Haiku then recalled it (4 messages kept).
- Cognito: Essentials tier, `EMAIL_OTP` (and `PASSWORD` for scripted test users only), managed login v2, email through the verified SES sender, no MFA, admin-only users.
- Not verified: browser sign-in with a received code by script, SES sandbox behavior for recipients, a scripted `live_swap.py --url` against a MicroVM endpoint, regions other than `us-east-1`, the cost of a suspended MicroVM.
