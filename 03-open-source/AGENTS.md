# AGENTS.md (03-open-source)

The agent of `01-agent` on AWS Lambda MicroVMs: one MicroVM per signed-in user (FastAPI, the agent and Ollama
with `qwen3:4b`), started by a broker Lambda, built with OpenTofu. `server/app.py` is also the laptop server.
Design and trade-offs in `README.md`.

## Layout

- `server/app.py`: FastAPI adapter (`POST /invocations` SSE, `GET`/`HEAD /ping`, the page through `app.frontend()`). It
  only calls `model_swap.api.handle`. The owner is `local` on a laptop; in a MicroVM `AGENT_OWNER=""` and the `run`
  hook sets it once (turns get 503 until then).
- `microvm/`: `Dockerfile` (Lambda builds it in AWS from a zip), `start.sh` (Ollama on loopback, then `main.py`),
  `main.py` (app on port 8080, lifecycle hooks on port 9000, one process).
- `broker/handler.py`: Lambda behind an API Gateway HTTP API with a Cognito JWT authorizer. User = the token's `sub`.
  Runs or finds the user's MicroVM (DynamoDB item per `sub`, conditional put) and returns its endpoint and a
  30-minute token for port 8080 only.
- `04-opentofu-microvm/`: all infrastructure. `auth.tf` Cognito (email-code sign-in), `ses.tf` sender identity,
  `image.tf` the MicroVM image through a CloudFormation stack, `iam.tf` build/execution/broker roles, `web.tf` page
  and `config.json`.
- `scripts/`: `package.sh`, `deploy-microvm.sh`, `check-denials.sh`, `users.sh`.

## Commands

- Deploy: `AWS_PROFILE=<your-profile> EMAIL_SENDER=<you@example.com> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... [PACK=coding] 03-open-source/scripts/deploy-microvm.sh`.
  Needs tofu >= 1.11, aws CLI v2, jq, python3, zip, rsync, curl. No Docker. Order: zips, provider-keys secret, apply with
  `publish_web=false`, `check-denials.sh`, apply with `publish_web=true`.
- Zips only: `03-open-source/scripts/package.sh` (tofu reads `.build/image.zip`, `.build/broker.zip` and `image.tag` even for `destroy`).
- Denial checks: `AWS_PROFILE=<your-profile> 03-open-source/scripts/check-denials.sh` (7 checks).
- Users: `users.sh add|delete <email>`, `users.sh test-token <name>` (prints an access token; never paste it anywhere).
- Local run: `uv run uvicorn --env-file .env --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080`.
- Destroy: back up `04-opentofu-microvm/terraform.tfstate`, terminate running MicroVMs, then `tofu destroy` with
  `TF_VAR_email_sender` and `TF_VAR_image_tag` set.

## Conventions and gotchas

- `OLLAMA_HOST` is the Ollama server's bind address (no scheme) and is set only in `start.sh`. `main.py` reads
  `OLLAMA_URL`. One image-wide `OLLAMA_HOST` once made `/ready` never return 200.
- The broker role needs `lambda:PassNetworkConnector` on both connectors for `RunMicrovm`; the MicroVMs guide's table omits it.
- Tokens never include port 9000 (hooks). Do not add it.
- `main.py` flushes agents through `runner._CACHE` and `runner.reset_cache()` because `runner` has no public
  "shut down every agent". Change both together if `runner` gains one.
- `AdditionalOsCapabilities = []` in `image.tf` is accepted by CloudFormation but the docs list only `["ALL"]`. If a service
  version rejects `[]`, use `["ALL"]` and say so in the README.
- Image hook timeouts: ready and validate 600 s (shorter than CloudFormation's own wait), run/resume/suspend/terminate 30 s.
- Never add `--workers` to uvicorn (in-memory sessions). Provider keys go from the shell to Secrets Manager through
  stdin only; the value is never in the plan or the state. Never commit account ids or the sender email.
- The OpenTofu state is local and gitignored: never delete or move it.
- Conversations live on the MicroVM disk (`SESSION_STORE=file`, `MEMORY_STORE=file`) and end with the MicroVM (at most 8 h).

## State

- Verified live: image build, the seven denial checks, and a switch OpenAI, Anthropic, `ollama/qwen3:4b` inside one
  MicroVM with the context kept (`05-evals/runs/2026-12-27-all-tracks.md`).
- Configured in code, not applied: passwordless Cognito sign-in (`EMAIL_OTP` plus `PASSWORD` for test users, Essentials
  tier, managed login v2) and the SES identity. It waits for the sender address to be verified in SES. Until applied,
  the deployed pool asks for a password, and the last echo line of `deploy-microvm.sh` still mentions a temporary password.
- Not verified: browser sign-in against the new flow, SES sandbox behavior for recipients, a scripted `live_swap.py --url`
  against a MicroVM endpoint.
