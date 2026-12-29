# Open-Source Agent Stack: Strands Agents, FastAPI and Ollama in One Container

This folder holds the open-source stack: the Strands Agents harness agent (called "the agent" below) behind FastAPI and an Ollama server with the open-weights model `qwen3:4b`, in one container image. The stack's own components (Strands Agents, FastAPI, Ollama, OpenTofu) are open source; the hosted models (OpenAI, Anthropic, Amazon Bedrock) are not. The same conversation moves between those models and the local one.


## Where can I run it?

| Option | What runs | In this folder |
|---|---|---|
| Your laptop | `server/app.py` with uvicorn | [How do I run the agent on a laptop?](#how-do-i-run-the-agent-on-a-laptop) |
| Another container platform (Kubernetes, Podman, Docker Compose, a managed container service) | the agent container plus Ollama as a second container or sidecar | [Can it run on another container platform?](#can-it-run-on-another-container-platform), not tested |
| AWS Lambda MicroVMs, one per signed-in user | the image of `microvm/`, deployed with OpenTofu, with Cognito sign-in and a broker | [How do I deploy it on AWS Lambda MicroVMs?](#how-do-i-deploy-it-on-aws-lambda-microvms) |


## What is in this folder?

| Path | What it is |
|---|---|
| `server/app.py` | FastAPI adapter: `POST /invocations` (server-sent events, SSE) and `GET /ping`. Used inside the MicroVM and for the laptop run. |
| `microvm/` | The agent MicroVM image: `Dockerfile`, `start.sh` (Ollama, then the agent), `main.py` (app on port 8080, lifecycle hooks on port 9000, the tools MicroVM token), `mcp.json` (the agent's entry for the tools MicroVM). |
| `broker/handler.py` | The AWS Lambda function that finds or starts the caller's MicroVM and issues a token, and keeps the shared tools MicroVM alive. |
| `opentofu/` | OpenTofu: Cognito, Amazon SES identity, API Gateway HTTP API, broker, DynamoDB, the agent and tools MicroVM images, CloudFront and S3. Its own [README](opentofu/README.md) lists each file and the steps by hand. |
| `gateway/` | The tools service: `config.yaml` for agentgateway, `pack_server.py` (the pack's `@tool` functions as an MCP server), `mcp.json` (the agent's entry on a laptop), and its container image (`Dockerfile`, `start.sh`, `hooks.py` for the MicroVM build). |
| `scripts/` | `gateway.sh`, `state-bucket.sh`, `package.sh`, `deploy-microvm.sh`, `check-denials.sh`, `users.sh`. |


## How do I run the agent on a laptop?

The laptop run needs no AWS resource. Ollama is optional. Bedrock models also need AWS credentials and `BEDROCK_ENABLED=true` in `.env`.

```bash
uv sync --project 01-agent --extra dev --extra aws --extra server
uv run --project 01-agent uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080 --env-file .env
```

The server follows the `POST /invocations` and `GET /ping` contract of the [Strands deployment guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_kubernetes/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). Run one uvicorn process only: sessions are in memory.


## How do the tools reach the agent?

[agentgateway](https://agentgateway.dev/docs/standalone/latest/) (Apache-2.0, [Agentic AI Foundation](https://aaif.io/about/)) is the agent's only source of tools in a deployment (optional on a laptop). It serves several MCP servers as one MCP endpoint ([virtual MCP](https://agentgateway.dev/docs/standalone/latest/integrations/mcp/servers/virtual/)): the pack's `@tool` functions, which it starts as a local MCP server over [stdio](https://agentgateway.dev/docs/standalone/latest/integrations/mcp/servers/stdio/) (`gateway/pack_server.py`, the official MCP Python SDK), and the pack's three remote MCP servers. The AWS Knowledge allow-list of two tools is an [`mcpAuthorization`](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authorization/mcp-authz/) rule. The agent runs with `AGENT_PACK_TOOLS=off` and `AGENT_MCP_CONFIG` pointing at one server entry, the gateway; Strands fills its `${VAR}` values from the environment ([MCP transports](https://strandsagents.com/docs/user-guide/sdk/tools/mcp-transports/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). The agent sees eight tools named `tools_<target>_<tool>`, for example `tools_pack_check_python_syntax`. The entry sets `"continue_on_error": false`, so a gateway that is down fails the turn instead of running without tools.

| Where | How the gateway runs | How the agent reaches it |
|---|---|---|
| Laptop | `scripts/gateway.sh` (pinned v1.8.1, sha256 checked), `127.0.0.1:3000`, no sign-in | `gateway/mcp.json` with `MCP_GATEWAY_URL=http://127.0.0.1:3000/mcp` |
| Any container platform | the image of `gateway/Dockerfile` on port 3000; keep it on a private network or add [agentgateway JWT auth](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authentication/jwt-authn/) | `gateway/mcp.json` with `MCP_GATEWAY_URL` set to it (not tested outside the two rows below) |
| AWS Lambda MicroVMs | one shared tools MicroVM of the same image, run by the broker (`opentofu/tools.tf`) | `microvm/mcp.json`: the tools MicroVM endpoint and a token that each agent MicroVM mints for port 3000 (`microvm/main.py`) |

```bash
03-open-source/scripts/gateway.sh      # laptop: the gateway, with the pack target
# second terminal
AGENT_PACK_TOOLS=off AGENT_MCP_CONFIG=03-open-source/gateway/mcp.json MCP_GATEWAY_URL=http://127.0.0.1:3000/mcp \
  uv run --project 01-agent uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080
```

### How do I add a tool or an MCP server?

- **A tool:** a `.py` file with a `@tool` function in the pack's `tools/` folder. `pack_server.py` serves every public file there, with the same rules as the agent.
- **An MCP server:** a target in `gateway/config.yaml`:

  ```yaml
    - name: myserver          # letters and digits only: a `-` in a tool name breaks programmatic_tool_caller code
      mcp:
        host: https://example.com/mcp
  ```

On a laptop, agentgateway reloads `config.yaml` while it runs; after adding a pack tool, restart `gateway.sh`. New conversations get the change; an open conversation keeps its tool list. On Lambda MicroVMs, run `deploy-microvm.sh`: it builds a new tools image version, and the broker replaces the tools MicroVM at the next sign-in. The agent image does not change.

### How does a MicroVM reach the tools MicroVM?

Each MicroVM has its own HTTPS endpoint, and MicroVMs reach the internet by default ([Networking](https://docs.aws.amazon.com/lambda/latest/dg/microvms-networking.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)), so an agent MicroVM calls the tools MicroVM's endpoint like any remote MCP server.

1. The broker keeps one tools MicroVM alive and records its id and endpoint in the users table under `#tools` (a Cognito `sub` never has a `#`). It starts a new one when the image has a new version or when less than an hour of the 8-hour maximum remains; the old one ends on its own.
2. From its `run` hook on, each agent MicroVM reads that item and mints a token with `lambda:CreateMicrovmAuthToken` (its role may do that for the tools image only), for port 3000, valid 60 minutes, the API maximum. It renews the token after 45 minutes and checks the item every 5 minutes; idle cached agents are rebuilt with the new token, and a conversation keeps its history.
3. The tools MicroVM is 0.5 GB / 0.25 vCPU, suspends when idle and resumes on the next request (`idlePolicy`). Its role writes logs only.

## Can it run on another container platform?

The MicroVM image is a standard OCI image built from `microvm/Dockerfile`, and `server/app.py` and Ollama have no AWS dependency. This repository has run the app stack only on a laptop and inside Lambda MicroVMs; no other container platform is tested.

| Piece | AWS dependency | What it needs |
|---|---|---|
| `server/app.py` with the agent (`01-agent`) and the pack | none | Python 3.13, `uv sync --project 01-agent --extra server`, `AGENT_PACK_DIR`, the provider keys as environment variables |
| Ollama with `qwen3:4b` | none | enough memory for the model, `OLLAMA_NUM_CTX` 16384 on the agent side |
| Sessions and memory (`SESSION_STORE=file`, `MEMORY_STORE=file`) | none | a writable volume at `AGENT_STATE_DIR` |
| The tools container (`gateway/Dockerfile`) | none (`hooks.py` is for MicroVMs only) | port 3000 reachable by the agent, `MCP_GATEWAY_URL` on the agent |
| `microvm/main.py` (lifecycle hooks on port 9000), the AL2023 MicroVM base image, `broker/`, `opentofu/` | Lambda MicroVMs | Lambda MicroVMs, Cognito and the rest of this OpenTofu module |

On another platform the agent container runs the laptop command bound to `0.0.0.0` (the usual bind inside a container), and Ollama runs as a second container or a sidecar:

```bash
uvicorn --app-dir server app:app --host 0.0.0.0 --port 8080
# environment: AGENT_PACK_DIR=<pack folder>  OLLAMA_HOST=http://<ollama-host>:11434
#              SESSION_STORE=file  MEMORY_STORE=file  AGENT_STATE_DIR=<volume>  OPENAI_API_KEY  ANTHROPIC_API_KEY
```

`server/app.py` has no sign-in of its own: every request belongs to the single user `local`. Before you expose it, put an authenticating proxy or gateway in front of it, and run one container per user if users must not share conversations. Here the broker, the per-user MicroVM and the port-scoped token do that job.


## How do I deploy it on AWS Lambda MicroVMs?

This section covers the deployment that this folder ships: one isolated MicroVM per user, with the model kept in memory.

![Open-source container image on AWS Lambda MicroVMs: the browser loads the page from Amazon CloudFront and S3, signs in with Amazon Cognito (email code sent by Amazon SES), and asks the broker Lambda behind an API Gateway HTTP API for its MicroVM. The broker starts one MicroVM per user and one shared tools MicroVM. The user's agent calls the tools MicroVM, which runs agentgateway and the pack's tools and calls the AWS Knowledge, DeepWiki and Context7 MCP servers; the agent reads the tools MicroVM's address from DynamoDB and mints its token](images/architecture.png)


### What does the Lambda MicroVMs deployment need?

- An AWS account and a CLI profile with rights to create Lambda, IAM, Cognito, SES, API Gateway, DynamoDB, CloudFront, S3, Secrets Manager and CloudFormation resources. Export it as `AWS_PROFILE`.
- Lambda MicroVMs in `us-east-1`, the only region tested. `AWS_REGION` sets `TF_VAR_region` (default `us-east-1`).
- OpenTofu 1.11 or newer, AWS CLI v2, `jq`, `python3`, `zip`, `rsync`, `curl` and `shasum`. [`uv`](https://docs.astral.sh/uv/) only for the laptop run.
- An email address you control to send sign-in codes from (`EMAIL_SENDER`). Amazon SES mails it a verification link.
- An OpenAI key and an Anthropic key. Bedrock models need no key: the MicroVM's execution role may call `amazon.nova-2-lite-v1:0` and `openai.gpt-oss-120b-1:0`.
- No Docker or Podman. Lambda builds the image in AWS from a zip.


### How do I run the deployment script?

One script runs the whole order. It prints no key and masks 12-digit numbers.

```bash
export AWS_PROFILE=<your-profile>
export EMAIL_SENDER=<you@example.com>
export OPENAI_API_KEY=...        # sent to AWS Secrets Manager, never in the plan or the state
export ANTHROPIC_API_KEY=...
03-open-source/scripts/deploy-microvm.sh        # PACK=travel to use the other pack
```

A pack is the folder of instructions, tools and skills the agent loads (`01-agent/packs/`). Steps of `deploy-microvm.sh`:

1. `package.sh` builds `.build/image.zip` (Dockerfile, `model_swap`, the pack, `server/app.py`, `microvm/`), `.build/image.tag` and `.build/broker.zip` (handler plus the `boto3` version pinned in `01-agent/uv.lock`).
2. `state-bucket.sh` creates the S3 bucket for the OpenTofu state once per account, then `tofu init` uses it ([details](opentofu/README.md#where-is-the-state)).
3. `tofu apply` creates everything except the page: the provider-keys secret, the SES identity of `EMAIL_SENDER`, Cognito, the broker and the MicroVM image.
4. `check-denials.sh` runs the ten access checks. The page is not published if one fails.
5. `tofu apply -var publish_web=true` uploads the page files (`index.html`, `compare.html`, their scripts and `style.css`) and a `config.json` with the broker URL and the sign-in settings (nothing secret). The script prints the page URL. On a re-run the page stays up during the whole deployment.

On the first run, SES emails a verification link to `EMAIL_SENDER` (check spam) and the apply stops at the Cognito pool until you click it. **Click that link.** The script waits up to 30 minutes and applies again.

To write new provider keys, run the script again with `PROVIDER_KEYS_VERSION=2` (then 3, and so on). The ready hook times out after 600 s, so a broken image fails early. The steps by hand, the state lock and the provider-key mechanics are in [`opentofu/README.md`](opentofu/README.md).


### How do I sign in?

1. An administrator adds you with `users.sh add <you@example.com>`. No password is created and no email is sent.
2. Open the page URL and choose sign in. Cognito's managed login asks for your email.
3. Cognito emails you a one-time code. Type it. Every later sign-in sends a new code.

The pool uses `EMAIL_OTP` as its sign-in factor (`PASSWORD` stays on only for the scripted test users of `users.sh test-token`), managed login version 2, email through SES, no MFA and admin-only user creation.


### How do I add or remove a person?

```bash
AWS_PROFILE=<your-profile> 03-open-source/scripts/users.sh add <person@example.com>
AWS_PROFILE=<your-profile> 03-open-source/scripts/users.sh delete <person@example.com>
```

- The user has no password. On the sign-in page they type their email and Cognito emails a one-time code each time ([Cognito sign-in methods](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).
- Only an administrator creates users (`allow_admin_create_user_only`). There is no self sign-up.
- There is no multi-factor authentication (MFA); email-code sign-in does not combine with required MFA.
- A new Amazon SES account is in the SES sandbox, which sends only to verified addresses ([SES sandbox and production access](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). Verify each person's address in SES, or request production access, before they can receive a code.
- `users.sh` reads `AWS_REGION` (default `us-east-1`) and `NAME` (default `model-swap-mvm`, the OpenTofu variable `name`). Set `NAME` only if you changed that variable.


### How is access to the MicroVMs secured?

| Layer | What it does |
|---|---|
| Amazon API Gateway HTTP API | A JSON Web Token (JWT) authorizer checks the Cognito access token on `POST /session`. No token or a forged one gets 401. Throttle: 2 requests per second, burst 5. |
| Broker Lambda | Reads the user id (`sub`) from the verified claims and ignores the body. One DynamoDB item per user holds that user's MicroVM id, written with a conditional put, so a user can only name their own MicroVM. Reserved concurrency 5 bounds how many MicroVMs a burst can start. |
| CloudFront `/mvm/*` | The page calls `/mvm/<microvm-id>/invocations` on its own origin. A CloudFront Function sends the call to `<microvm-id>.lambda-microvm.<region>.on.aws` and to no other host. Same origin means the browser sends no CORS preflight, which the MicroVM endpoint would reject because a preflight carries no token ([AWS Compute blog](https://aws.amazon.com/blogs/compute/adding-custom-domains-to-aws-lambda-microvms-with-application-load-balancer/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). No caching. |
| CloudFront response headers | The page and the `/mvm/*` answers carry the page's Content-Security-Policy as an HTTP header (the `<meta>` policy of `02-web/index.html` and `compare.html` plus `frame-ancestors 'none'`), HSTS, `X-Frame-Options: DENY`, `nosniff` and `Referrer-Policy: no-referrer`. The header and the `<meta>` must allow the same hosts: change `local.page_csp` in `opentofu/web.tf` with the page ([response headers policies](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/understanding-response-headers-policies.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). |
| MicroVM endpoint | Needs the `X-aws-proxy-auth` token. The broker issues it for 30 minutes and for port 8080 only. |
| Hooks port 9000 | Lifecycle hooks (`ready`, `validate`, `run`, `resume`, `suspend`, `terminate`) are never in a token, so no user can call them. |
| Tools MicroVM | Reachable only with a token for its port 3000. Only agent MicroVMs mint one; a user's token is scoped to that user's MicroVM and gets 403. |
| IAM | Four roles: build (read the zips, write logs), execution (logs, the provider-keys secret, two Bedrock models, the `#tools` item and tokens for the tools image), tools (logs only), broker (run, get, terminate and issue tokens on the two images only, `iam:PassRole` for the execution and tools roles only). |

Conversations live on each MicroVM's disk. They survive a suspend and are lost when the MicroVM ends, after at most 8 hours (`max_duration_seconds`).


### How do I test the MicroVM deployment?

Run the denial checks any time after the infrastructure exists. The test users `check-a` and `check-b` are created on first use with random passwords kept in Secrets Manager.

```bash
AWS_PROFILE=<your-profile> 03-open-source/scripts/check-denials.sh
```

| Check | Expected |
|---|---|
| Broker without a token | 401 |
| Broker with a forged token | 401 |
| Two users | Two different MicroVM endpoints |
| MicroVM without a token | 403 |
| Hooks port 9000 with a user token | 403 |
| MicroVM of user A with user B's token | 403 |
| MicroVM of user A with A's token, `GET /ping` | 200 |
| Tools MicroVM without a token, and with user A's token | 403 |
| The agent of user A lists `tools_pack_check_python_syntax` | from the tools MicroVM, no model call |

To try a model switch, open the page URL that `deploy-microvm.sh` prints, sign in, and change the model between turns.


### What does the MicroVM deployment cost?

The numbers change, so read the official pages: [AWS Lambda pricing](https://aws.amazon.com/lambda/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Amazon Cognito pricing](https://aws.amazon.com/cognito/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Amazon SES pricing](https://aws.amazon.com/ses/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and [AWS Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

- A MicroVM is billed while it runs; the idle policy suspends it after 900 s without traffic. See the Lambda pricing page for the rates. The shared tools MicroVM is the smallest size (0.5 GB) and follows the same idle policy.
- The Cognito pool uses the Essentials tier, which email-code sign-in requires.
- Always-on resources: the Secrets Manager secret, the DynamoDB table and the S3 buckets. No total in USD was measured.
- Model calls to OpenAI, Anthropic and Bedrock bill separately.


### How do I remove the MicroVM deployment?

The state is in the S3 bucket that `state-bucket.sh` made, with versioning, so every earlier state can be restored.

```bash
export AWS_PROFILE=<your-profile>
aws lambda-microvms list-microvms        # terminate any that run before the image is deleted
03-open-source/scripts/package.sh        # destroy still reads the zips
cd 03-open-source/opentofu
tofu init -lockfile=readonly -backend-config=backend.hcl
export TF_VAR_provider_keys="$(jq -nc '{OPENAI_API_KEY: env.OPENAI_API_KEY, ANTHROPIC_API_KEY: env.ANTHROPIC_API_KEY}')"
TF_VAR_email_sender=<you@example.com> TF_VAR_image_tag="$(cat ../.build/image.tag)" TF_VAR_tools_tag="$(cat ../.build/tools.tag)" tofu destroy
# users.sh test-token created this secret outside OpenTofu:
aws secretsmanager delete-secret --secret-id "${NAME:-model-swap-mvm}/test-users" --force-delete-without-recovery
```

Both S3 buckets of the module use `force_destroy`, and the provider-keys secret has no recovery window, so the keys are deleted at once. The state bucket stays: delete it by hand (all versions first) when nothing else uses it. If the destroy fails on the image stack while a build is still running, wait for the build to end and run it again.


## Troubleshooting

These rows apply to the Lambda MicroVMs deployment.

| Symptom | Resolution |
|---|---|
| The image build ends in `NotStabilized` and the ready hook never returns 200 | `OLLAMA_HOST` was set for the whole image, and `main.py` read it as a URL. Set `OLLAMA_HOST` (bind address, no scheme) only in `start.sh`; `main.py` reads `OLLAMA_URL`. |
| Rollback of the image stack fails with `GeneralServiceException` | Delete was refused while a build ran. Wait until the image build ends, then run `aws cloudformation delete-stack` again, or delete the image with `aws lambda-microvms delete-microvm-image`. |
| Broker log shows `AccessDeniedException` on `RunMicrovm` | The broker role needs `lambda:PassNetworkConnector` on the `HTTP_INGRESS` and `INTERNET_EGRESS` connectors. It is in `iam.tf` ([Service Authorization Reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_awslambda.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)); the MicroVMs guide's permission table does not list it. |
| The sign-in page asks for email and password | The pool still allows only `PASSWORD`: the passwordless apply did not run, usually because the SES sender was not verified. Verify the sender, run `deploy-microvm.sh` again, then delete and re-add the user with `users.sh`. |
| `Error acquiring the state lock` | Another `tofu apply` runs on the same state (the S3 lock file). Wait for it to finish. |
| "The SES sender is not verified yet" | Click the link SES emailed to `EMAIL_SENDER`, then run the apply or the script again. |
| No sign-in code arrives | The sender address is not verified in SES, or the recipient is not verified while SES is in the sandbox. Check the SES console and the spam folder. |
| `502 could not reach your MicroVM` | The broker log group `/aws/lambda/model-swap-mvm-broker` names the failed call and AWS's message. |
| `503 your MicroVM is not ready` | The MicroVM is still `PENDING`. Retry in a few seconds. |
| Turns return 503 `not assigned to a user yet` | The `run` hook did not set an owner. Check the MicroVM log group `/aws/lambda-microvms/model-swap-mvm`. |
| The page shows a CORS error on `POST /session` | The page origin must be the broker's allowed origin. To test from a laptop, set `extra_callback_urls`. |
| "Could not load the model list" after sign-in | The `/mvm/*` call failed. Check that `config.json` has `broker.proxyPath` `/mvm` and that the distribution has the `/mvm/*` behavior (`tofu apply -var publish_web=true`). A page that calls the MicroVM endpoint directly fails: its CORS preflight gets 403. |
| `tofu apply` cannot find `../.build/broker.zip` | Run `scripts/package.sh` first. |


## FAQ


### Why does the broker exist?

The MicroVM endpoint accepts only its own tokens, not Cognito tokens. The broker turns a verified Cognito identity into a MicroVM id and a 30-minute token for port 8080.


### Does the model stay loaded between turns?

Yes. `keep_alive` is `-1` and the image snapshot is taken with the model in memory. After a resume, the hook reloads the model if it is gone.


### Can I use another model or pack?

Yes. The Ollama model is `qwen3:4b` in the `Dockerfile` (`MODEL`) and `PRELOAD_MODEL`. The cloud models come from the allowlist in `01-agent/model_swap/models.json`. Choose the pack with `PACK=travel`.


### Can two people share a MicroVM?

No. The DynamoDB key is the Cognito `sub`.


### Is there a GPU option?

No. MicroVMs are CPU only, so `qwen3:4b` is the model size this sample is tuned for.

---


## Security

See [Security](../README.md#security) in the root README.

---


## License
