# Run Ollama in a Per-User AWS Lambda MicroVM (OpenTofu)

Open-weights inference and OpenAI, Anthropic and Amazon Bedrock models need one shared conversation, and each user needs an isolated VM for it. This folder gives every signed-in user an AWS Lambda MicroVM that runs a Strands Agents harness agent (called "the agent" below) next to an Ollama server with `qwen3:4b`, built with OpenTofu, with passwordless sign-in by emailed code.

![Architecture of the MicroVM deployment: the browser loads the page from Amazon CloudFront and S3, signs in with Amazon Cognito (email code sent by Amazon SES), asks the broker Lambda behind an API Gateway HTTP API for its MicroVM, then talks through CloudFront `/mvm/*` to FastAPI, the Strands agent and Ollama inside that MicroVM, which calls OpenAI, Anthropic and Amazon Bedrock](images/architecture.png)

This is the "open-source" track because every part of the app stack is open source: Strands Agents, FastAPI, Ollama, the Model Context Protocol (MCP) servers of the pack, OpenTelemetry and OpenTofu. The app stack is not tied to AWS. It runs in any container platform that can run an OCI image (see [Can it run on another container platform?](#can-it-run-on-another-container-platform)). This folder deploys it on [AWS Lambda MicroVMs](https://docs.aws.amazon.com/lambda/latest/dg/microvms-images.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), which give each user an isolated VM with the model kept in memory. Below, "MicroVM" means one AWS Lambda MicroVM.

## What is in this folder?

| Path | What it is |
|---|---|
| `server/app.py` | FastAPI adapter: `POST /invocations` (server-sent events, SSE) and `GET /ping`. Used inside the MicroVM and for the laptop run. |
| `microvm/` | The MicroVM image: `Dockerfile`, `start.sh` (Ollama, then the agent), `main.py` (app on port 8080, lifecycle hooks on port 9000). |
| `broker/handler.py` | The AWS Lambda function that finds or starts the caller's MicroVM and issues a token. |
| `04-opentofu-microvm/` | OpenTofu: Cognito, Amazon SES identity, API Gateway HTTP API, broker, DynamoDB, MicroVM image, CloudFront and S3. Its own [README](04-opentofu-microvm/README.md) lists each file and the steps by hand. |
| `scripts/` | `package.sh`, `deploy-microvm.sh`, `check-denials.sh`, `users.sh`. |

## Can it run on another container platform?

Yes. The app stack is portable, and only the hosting around it is specific to Lambda MicroVMs.

| Piece | Portable | What it needs |
|---|---|---|
| `server/app.py` with the agent (`01-agent`) and the pack | yes, any container | Python 3.13, `uv sync --extra server`, `AGENT_PACK_DIR`, the provider keys as environment variables |
| Ollama with `qwen3:4b` | yes, any container (the official `ollama/ollama` image) | enough memory for the model, `OLLAMA_NUM_CTX` 16384 on the agent side |
| Sessions and memory (`SESSION_STORE=file`, `MEMORY_STORE=file`) | yes | a writable volume at `AGENT_STATE_DIR` |
| `microvm/main.py` (lifecycle hooks on port 9000), the AL2023 MicroVM base image, `broker/`, `04-opentofu-microvm/` | no | Lambda MicroVMs, Cognito and the rest of this OpenTofu module |

On another platform the agent container runs the same command as on a laptop, and Ollama runs as a second container or a sidecar:

```bash
uvicorn --app-dir server app:app --host 0.0.0.0 --port 8080
# environment: AGENT_PACK_DIR=<pack folder>  OLLAMA_HOST=http://<ollama-host>:11434
#              SESSION_STORE=file  MEMORY_STORE=file  AGENT_STATE_DIR=<volume>  OPENAI_API_KEY  ANTHROPIC_API_KEY
```

`server/app.py` has no sign-in of its own: every request belongs to the single user `local`. Before you expose it, put an authenticating proxy or gateway in front of it, and run one container per user if users must not share conversations. Here the broker, the per-user MicroVM and the port-scoped token do that job.

Not verified: this repository has run the app stack only on a laptop and inside Lambda MicroVMs (the MicroVM image is an OCI image built from `microvm/Dockerfile`). No other container platform has been tested.

## What has been verified?

| Check | Result | Evidence |
|---|---|---|
| Image build | Builds in about 9 minutes | [`all-tracks`](../05-evals/runs/2026-12-27-all-tracks.md) |
| Denial checks | 7 of 7 pass, also after the sign-in change | [`microvm-signin-modes`](../05-evals/runs/2026-12-28-microvm-signin-modes.md) |
| Model switch in one MicroVM | OpenAI, then Anthropic, then `ollama/qwen3:4b`, context kept, in toolbox, builder and sdk modes | [`microvm-signin-modes`](../05-evals/runs/2026-12-28-microvm-signin-modes.md) |
| `ollama/qwen3:4b` turn latency | 23 to 40 s in the MicroVM | [`microvm-signin-modes`](../05-evals/runs/2026-12-28-microvm-signin-modes.md) |
| Email-code sign-in | Pool settings and a user with no password checked by script | [`microvm-signin-modes`](../05-evals/runs/2026-12-28-microvm-signin-modes.md) |

Not verified: a scripted `live_swap.py --url` run against a MicroVM endpoint, a browser sign-in with a received code (done by hand only), SES sandbox behavior for recipients, and regions other than `us-east-1`.

## What are the prerequisites?

- An AWS account and a CLI profile with rights to create Lambda, IAM, Cognito, SES, API Gateway, DynamoDB, CloudFront, S3, Secrets Manager and CloudFormation resources. Export it as `AWS_PROFILE`.
- Lambda MicroVMs in `us-east-1`, the only region verified. `variables.tf` defaults `region` to `us-east-1`, and `deploy-microvm.sh` passes `AWS_REGION` on as `TF_VAR_region`; other regions are not verified.
- OpenTofu 1.11 or newer, AWS CLI v2, `jq`, `python3`, `zip`, `rsync`, `curl` and [`uv`](https://docs.astral.sh/uv/).
- An email address you control to send sign-in codes from (`EMAIL_SENDER`). Amazon SES mails it a verification link.
- An OpenAI key and an Anthropic key. Bedrock models need no key: the MicroVM's execution role may call `amazon.nova-2-lite-v1:0` and `openai.gpt-oss-120b-1:0`.
- No Docker or Podman. Lambda builds the image in AWS from a zip.

## How do I deploy it?

One script runs the whole order. It prints no key and masks 12-digit numbers.

```bash
export AWS_PROFILE=<your-profile>
export EMAIL_SENDER=<you@example.com>
export OPENAI_API_KEY=...        # stored in AWS Secrets Manager, never in the state
export ANTHROPIC_API_KEY=...
03-open-source/scripts/deploy-microvm.sh        # PACK=travel to use the other pack
```

A pack is the folder of instructions, tools and skills the agent loads (`01-agent/packs/`). Steps of `deploy-microvm.sh`:

1. `package.sh` builds `.build/image.zip` (Dockerfile, `model_swap`, the pack, `server/app.py`, `microvm/`), `.build/image.tag` and `.build/broker.zip` (handler plus the `boto3` version pinned in `uv.lock`).
2. `tofu apply -target` creates the provider-keys secret, then the script writes the keys into it through stdin.
3. `tofu apply -target` creates the SES identity of `EMAIL_SENDER`. SES emails a verification link to that address (sender `no-reply-aws@amazon.com`; check spam). **Click that link.** The script waits up to 30 minutes, because Cognito can send codes only from a verified address. If you click later, run the script again.
4. `tofu apply -var publish_web=false` creates everything except the page: Cognito with the email-code sign-in, the broker and the MicroVM image.
5. `check-denials.sh` runs the seven checks below. The page is not published if one fails.
6. `tofu apply -var publish_web=true` uploads `index.html`, `app.js`, `style.css` and a `config.json` with the broker URL and the sign-in settings (nothing secret). The script prints the page URL.

Run one deployment at a time: two applies on the same local state fail with "Error acquiring the state lock". The ready hook times out after 600 s, so a broken image fails early.

### How do I sign in?

1. An administrator adds you with `users.sh add <you@example.com>`. No password is created and no email is sent.
2. Open the page URL and choose sign in. Cognito's managed login asks for your email.
3. Cognito emails you a one-time code. Type it. Every later sign-in sends a new code.

The pool uses `EMAIL_OTP` as its sign-in factor (`PASSWORD` stays on only for the scripted test users of `users.sh test-token`), managed login version 2, email through SES, no MFA and admin-only user creation.

## How do I add or remove a person?

```bash
AWS_PROFILE=<your-profile> 03-open-source/scripts/users.sh add <person@example.com>
AWS_PROFILE=<your-profile> 03-open-source/scripts/users.sh delete <person@example.com>
```

- The user has no password. On the sign-in page they type their email and Cognito emails a one-time code each time ([Cognito sign-in methods](https://docs.aws.amazon.com/cognito/latest/developerguide/amazon-cognito-user-pools-authentication-flow-methods.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)).
- Only an administrator creates users (`allow_admin_create_user_only`). There is no self sign-up.
- There is no multi-factor authentication (MFA). The pool is a demo, and email-code sign-in does not combine with required MFA.
- A new Amazon SES account is in the SES sandbox, which sends only to verified addresses ([SES sandbox and production access](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). Verify each person's address in SES, or request production access, before they can receive a code.
- A user created before the passwordless change keeps a password. Delete and re-add that user.
- `users.sh` reads `AWS_REGION` (default `us-east-1`) and `NAME` (default `model-swap-mvm`, the OpenTofu variable `name`). Set `NAME` only if you changed that variable.

## How is access secured?

| Layer | What it does |
|---|---|
| Amazon API Gateway HTTP API | A JSON Web Token (JWT) authorizer checks the Cognito access token on `POST /session`. No token or a forged one gets 401. Throttle: 2 requests per second, burst 5. |
| Broker Lambda | Reads the user id (`sub`) from the verified claims and ignores the body. One DynamoDB item per user holds that user's MicroVM id, written with a conditional put, so a user can only name their own MicroVM. Reserved concurrency 5 bounds how many MicroVMs a burst can start. |
| CloudFront `/mvm/*` | The page calls `/mvm/<microvm-id>/invocations` on its own origin. A CloudFront Function sends the call to `<microvm-id>.lambda-microvm.<region>.on.aws` and to no other host. Same origin means the browser sends no CORS preflight, which the MicroVM endpoint would reject because a preflight carries no token ([AWS Compute blog](https://aws.amazon.com/blogs/compute/adding-custom-domains-to-aws-lambda-microvms-with-application-load-balancer/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)). No caching. |
| MicroVM endpoint | Needs the `X-aws-proxy-auth` token. The broker issues it for 30 minutes and for port 8080 only. |
| Hooks port 9000 | Lifecycle hooks (`ready`, `validate`, `run`, `resume`, `suspend`, `terminate`) are never in a token, so no user can call them. |
| Owner | The `run` hook sets the MicroVM's owner once from the broker's payload. A second assignment gets 409, and turns get 503 until an owner exists. The request body never picks the user. |
| Snapshot hygiene | The `run` hook reseeds Python's `random` and deletes Ollama's build-time identity key, because every MicroVM of an image starts from the same snapshot. |
| IAM | Three roles: build (read the zip, write logs), execution (logs, the provider-keys secret, two Bedrock models), broker (run, get, terminate and issue tokens on this image only, `iam:PassRole` for the execution role only). |

Conversations live on each MicroVM's disk. They survive a suspend and are lost when the MicroVM ends, after at most 8 hours (`max_duration_seconds`).

## How do I test it?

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

To try a model switch, open the page URL that `deploy-microvm.sh` prints, sign in, and change the model between turns. The page sends the broker's token to the MicroVM.

### How do I run the agent on a laptop?

The agent runs on a laptop without any AWS resource and with Ollama left off. Bedrock models also need AWS credentials and `BEDROCK_ENABLED=true` in `.env`.

```bash
uv sync --extra dev --extra aws --extra server
uv run uvicorn --app-dir 03-open-source/server app:app --host 127.0.0.1 --port 8080 --env-file .env
```

The server follows the `POST /invocations` and `GET /ping` contract of the [Strands deployment guide](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_kubernetes/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el). Run one uvicorn process only: sessions are in memory.

## What does it cost to run?

The numbers change, so read the official pages: [AWS Lambda pricing](https://aws.amazon.com/lambda/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Amazon Cognito pricing](https://aws.amazon.com/cognito/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el), [Amazon SES pricing](https://aws.amazon.com/ses/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el) and [AWS Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el).

- A MicroVM is billed while it runs. The idle policy suspends it after 900 s without traffic. The MicroVM rate and the cost of a suspended MicroVM are not verified.
- The Cognito pool uses the Essentials tier, which email-code sign-in requires. The monthly-active-user cost is not verified.
- No total in USD was measured for this stack. The always-on parts are the Secrets Manager secret, the DynamoDB table and the S3 buckets.
- Model calls to OpenAI, Anthropic and Bedrock bill separately.

## How do I remove it?

Back up the OpenTofu state first. It is local and gitignored, and losing it leaves resources that you must delete by hand.

```bash
cp 03-open-source/04-opentofu-microvm/terraform.tfstate ~/model-swap-mvm-state.backup
export AWS_PROFILE=<your-profile>
aws lambda-microvms list-microvms        # terminate any that run before the image is deleted
03-open-source/scripts/package.sh        # destroy still reads the two zips
cd 03-open-source/04-opentofu-microvm
TF_VAR_email_sender=<you@example.com> TF_VAR_image_tag="$(cat ../.build/image.tag)" tofu destroy
# users.sh test-token created this secret outside OpenTofu:
aws secretsmanager delete-secret --secret-id model-swap-mvm/test-users --force-delete-without-recovery
```

Both S3 buckets use `force_destroy`, and the provider-keys secret has no recovery window, so the keys are deleted at once. If the destroy fails on the image stack while a build is still running, wait for the build to end and run it again.

## Troubleshooting

| Symptom | Resolution |
|---|---|
| The image build ends in `NotStabilized` and the ready hook never returns 200 | `OLLAMA_HOST` was set for the whole image, and `main.py` read it as a URL. Set `OLLAMA_HOST` (bind address, no scheme) only in `start.sh`; `main.py` reads `OLLAMA_URL`. |
| Rollback of the image stack fails with `GeneralServiceException` | Delete was refused while a build ran. Wait until the image build ends, then run `aws cloudformation delete-stack` again, or delete the image with `aws lambda-microvms delete-microvm-image`. |
| Broker log shows `AccessDeniedException` on `RunMicrovm` | The broker role needs `lambda:PassNetworkConnector` on the `HTTP_INGRESS` and `INTERNET_EGRESS` connectors. It is in `iam.tf` ([Service Authorization Reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_awslambda.html?trk=87c4c426-cddf-4799-a299-273337552ad8&sc_channel=el)); the MicroVMs guide's permission table does not list it. |
| The sign-in page asks for email and password | The pool still allows only `PASSWORD`: the passwordless apply did not run, usually because the SES sender was not verified. Verify the sender, run `deploy-microvm.sh` again, then delete and re-add the user with `users.sh`. |
| `Error acquiring the state lock` | Another `tofu apply` runs on the same state. Wait for it to finish. |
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

MIT-0. See [LICENSE](../LICENSE).
