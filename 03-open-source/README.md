# Plan 3: open source

The agent of [`../01-agent`](../01-agent) served by open-source software only, deployed on Amazon ECS
on AWS Fargate with OpenTofu. "Open source" applies to the application stack: Strands Agents, FastAPI,
uvicorn, Ollama with an open-weights model, Caddy, OpenTelemetry, Jaeger, OpenTofu. AWS provides the
hosting (ECS, ECR, an internal load balancer, CloudFront for HTTPS, Secrets Manager) and the hosted
models you choose to call (OpenAI, Anthropic and Amazon Bedrock are APIs, not part of the stack).

Only this version is built. Earlier plans for Strands Box, Docker Compose and Kubernetes folders are
not part of this delivery.

```text
browser / live_swap.py
        │ HTTPS (the *.cloudfront.net certificate)
   Amazon CloudFront ── VPC origin (private) ──▶ internal ALB (HTTP, port 80)
                                                      │ port 8080, security group: ALB only
 ┌────────────────────── one Fargate task (4 containers, one network namespace) ───────────────────┐
 │ proxy  Caddy :8080  ── checks the password, forwards ──▶ app  FastAPI/uvicorn 127.0.0.1:8000   │
 │                                                              │ OLLAMA_HOST          │ OTLP      │
 │                                          ollama 127.0.0.1:11434 (qwen3:4b baked)  jaeger 127.0.0.1:4318 / :16686 │
 └─────────────────────────────────────────────────────────────────────────────────────────────────┘
   egress: HTTPS only (OpenAI, Anthropic, Bedrock, the MCP servers of a pack, ECR, Secrets Manager)
```

![The web UI on Fargate with the coding pack: three models, one context, MCP tools listed](screenshots/coding-pack-fargate.png)

## What each file is and why it exists

| File | What it is | Why it is there |
|---|---|---|
| `server/app.py` | FastAPI adapter: `POST /invocations` (SSE) and `GET /ping`, serves the web UI | The deploy shape of the Strands Fargate guide; the contract is [docs/API.md](../docs/API.md) |
| `Containerfile` | App image: Python 3.13 slim by digest, `uv sync --frozen` with the `server` extra, the pack, the web UI, uid 10001 | Reproducible build from `uv.lock`; the pack folder is chosen with `--build-arg PACK=<folder>` and `AGENT_PACK_DIR` points to it |
| `ollama/Containerfile` | Official Ollama image by digest with `qwen3:4b` pulled at build time, uid 10002 | See "How the model gets in" |
| `proxy/Containerfile`, `proxy/Caddyfile` | Caddy with the authentication config | See "Authentication" |
| `04-opentofu/` | The whole infrastructure, AWS provider pinned to 6.75.0 | The only infrastructure tool for this track |
| `04-opentofu/codebuild.tf`, `buildspec.yml`, `scripts/build-images.sh` | An S3 bucket for the source zip, a CodeBuild project on an ARM64 container, and the script it runs | The images are built in AWS, not on the laptop: the Ollama image is about 5 GB and does not fit on a nearly full disk. See "Image builds" |
| `scripts/deploy.sh` | Stages the deploy: repository, secrets and build project, secret values, zip and CodeBuild build, full apply | OpenTofu cannot hold the secret values (they would land in state), and the images must exist before the service starts |
| `scripts/jaeger.sh` | Opens the Jaeger UI on a local port | Jaeger is not exposed; see "View the traces" |
| `scripts/destroy.sh` | `tofu destroy` with account ids masked | One command to remove everything |

OpenTofu files: `network.tf` (VPC, two public and two private subnets, security groups), `ecr.tf`
(one repository, immutable tags, scan on push), `secrets.tf` (two secret containers, no values),
`iam.tf` (execution role, task role), `ecs.tf` (cluster, task definition, service, log group),
`alb.tf` (internal ALB), `cloudfront.tf` (VPC origin and distribution), `variables.tf`, `outputs.tf`,
`versions.tf`.

## Decisions and trade-offs

### Hosting: ECS on Fargate, one task, four containers

Strands documents Fargate for agents that need streaming and long requests
([deploy to Fargate](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_fargate/)).
The task uses `awsvpc` networking, so its containers share `127.0.0.1`. That is how Ollama and Jaeger stay
private without any network rule: they listen on loopback, and the only port the security group admits is
8080 from the ALB. `desired_count` is 1 because sessions live in the process memory
(`SESSION_STORE=memory`); a restart or a new deployment starts empty sessions.

All containers run as non-root with a read-only root file system. Fargate creates volumes owned by
root, so a short `init-tmp` container makes the three `/tmp` volumes writable before the others start.

### HTTPS without a domain: CloudFront in front of an internal ALB

CloudFront gives an HTTPS URL with the `*.cloudfront.net` certificate. It reaches the load balancer through a
[VPC origin](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html),
so the ALB has only private addresses and sits in subnets with no route to the internet; the older pattern
(a public ALB restricted to CloudFront by a prefix list and a secret header) is not needed. The hop
CloudFront to ALB is HTTP inside AWS's private connection because an ALB certificate needs a domain name.
Viewers get a 301 to HTTPS. Caching is off, every header including `Authorization` reaches the origin, and
compression is off so server-sent events are not buffered. The task has a public IP only so it can reach the
model APIs and ECR without a NAT gateway (about 1 USD per day more); nobody can connect to it.

### Authentication: Caddy with a bcrypt password (HTTP Basic)

Every path except `GET /ping` (the load balancer's health check, which answers `{"status":"healthy"}`)
needs the password, so the UI and `/invocations` are closed.

| Option | Verdict |
|---|---|
| oauth2-proxy (open source) | Needs an OIDC issuer. The open-source issuers (Keycloak, Dex) are one more service to run and secure; Cognito and the other hosted ones are not open source. Too much for one user |
| Bearer token checked in the proxy | The static page cannot send a header on first load, so the UI would be outside the protection or need its own login |
| **Caddy `basic_auth` with a bcrypt hash** | One small proxy, the browser asks for the password once and reuses it for the same-origin calls, `httpx` and `curl` accept `https://agent:PASSWORD@host`, and the `live_swap.py` check needs no change. [Caddy docs](https://caddyserver.com/docs/caddyfile/directives/basic_auth) |

Limits: one shared password and user (`agent`), no per-user identity, no sign-out, no rate limiting (bcrypt cost
10 slows guessing; the password is 40 random characters). A hosted OIDC login would be the next step if
several people use it. The password is generated by `deploy.sh`, stored with its hash in the secret
`model-swap-oss/auth`; only the hash is injected into the proxy container.

```bash
aws secretsmanager get-secret-value --secret-id model-swap-oss/auth \
  --query SecretString --output text | jq -r .AGENT_PASSWORD
```

### How the model gets in: baked into the Ollama image

Pulling at task start would download 2.5 GB from `registry.ollama.ai` on every start, needs egress to a
third party at runtime, and gives a different model if the tag moves. Baking the model makes a task start a
pull from ECR inside AWS (about 5 GB image, 3 to 5 minutes), keeps the model version fixed by the image tag,
and needs no Ollama egress rule. The cost is a large image and a rebuild to change the model
(`ollama/Containerfile` has `ARG MODEL`). Ollama binds to `127.0.0.1:11434`, so only containers of the task
reach it. The build removes the identity key `ollama serve` generates (`/tmp/.ollama/id_ed25519`); a secret
scan of the first image found it.

### Task size: 8 vCPU and 16 GB, measured

Ollama runs `qwen3:4b` on the CPU. Measured on Fargate ARM64 with a 1,698-token prompt
(one-off tasks, `05-evals/runs/2026-12-24-oss-fargate.md`):

| Task | Prompt processing | Generation | Cost per day |
|---|---|---|---|
| 4 vCPU, 16 GB | 16 tokens/s | 11 tokens/s | about 4.5 USD |
| **8 vCPU, 16 GB** (default) | 32 tokens/s | 18 to 21 tokens/s | about 7.6 USD |

Both scale with the vCPU count. A turn with a 2,000-token prompt takes about 1 minute on the default size, and
a first turn with 6,000 tokens of tool schemas about 3 minutes. Ollama reuses the cached prefix on later
turns. Change the size with `TF_VAR_task_cpu` and `TF_VAR_task_memory` (Fargate allows 16 vCPU with 32 GB).
Memory: about 2.5 GB of weights plus about 2.4 GB of KV cache at a 16,384-token context, plus the app.
A smaller model was not chosen: the model is a build argument (`--build-arg MODEL=`, one of the Ollama entries of `models.json`).
CloudFront waits 60 seconds for data from the origin; FastAPI's SSE keep-alive comment every 15 seconds keeps
a slow Ollama turn open (verified: turns of 158 to 313 seconds completed).

### Image builds: AWS CodeBuild

`deploy.sh` zips the files the images need (`git ls-files`, without `04-opentofu/` because it holds the state), uploads
the zip to a private S3 bucket (TLS only, encrypted, objects expire after 7 days) and starts one build.
[`buildspec.yml`](buildspec.yml) runs [`scripts/build-images.sh`](scripts/build-images.sh) on an
`ARM_CONTAINER` (`BUILD_GENERAL1_LARGE`, 8 vCPU) with privileged mode, which CodeBuild requires to run the
Docker daemon ([sample](https://docs.aws.amazon.com/codebuild/latest/userguide/sample-docker.html)). The
build host is ARM64 like the Fargate task, so nothing is emulated. The script skips a tag that is already
in ECR, retries pulls (Docker Hub throttles anonymous pulls from shared hosts) and copies the Jaeger image
into ECR. Tags: `app-<hash of its inputs>-<pack>`, `proxy-<hash>`, `ollama-0.40.25-qwen3-4b-rN` (bump `N`
by hand when `ollama/Containerfile` changes), `jaeger-2.23.0`. A full build took 3 minutes. The CodeBuild
role may read the source bucket, write its log group and push to this one repository; it has no other access.

### Secrets

`OPENAI_API_KEY` and `ANTHROPIC_API_KEY` live in the Secrets Manager secret `model-swap-oss/provider-keys`
and are injected by ECS as environment variables of the app container only. `deploy.sh` writes them from the
shell through stdin, so they are not in argv, files, images, OpenTofu code or state. Bedrock needs no key:
the task role may call only the models in `bedrock_models` and `bedrock_inference_profiles` (the Bedrock
entries of `models.json`).

### Traces

The app exports OpenTelemetry (OTLP over HTTP) to Jaeger v2 in the same task. Jaeger keeps traces in memory
(they disappear when the task restarts) and listens on loopback. Each model call is a `chat` span with
`gen_ai.request.model`, token counts and duration.

## Commands

Needs OpenTofu (`brew install opentofu`), the AWS CLI, `jq`, `htpasswd`, `zip`, `git` and, for traces, the
[Session Manager plugin](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-install-plugin.html).

```bash
# Deploy (CodeBuild builds and pushes the four images, then OpenTofu). The default pack is `coding`.
# First run: about 20 minutes, most of it CloudFront and the task start.
export AWS_PROFILE=<your-profile> AWS_REGION=us-east-1
export OPENAI_API_KEY=... ANTHROPIC_API_KEY=...          # read from the shell, never printed
[PACK=<folder under 01-agent/packs, default coding>] 03-open-source/scripts/deploy.sh

# Test (from the repository root; the URL carries the password, keep it out of shell history)
PW=$(aws secretsmanager get-secret-value --secret-id model-swap-oss/auth --query SecretString --output text | jq -r .AGENT_PASSWORD)
.venv/bin/python 01-agent/tests/live_swap.py --url "https://agent:$PW@<cloudfront-domain>"

# View the traces: opens http://127.0.0.1:16687 (ECS Exec + SSM port forwarding to the Jaeger container)
LOCAL_PORT=16687 03-open-source/scripts/jaeger.sh

# Destroy
03-open-source/scripts/destroy.sh
```

Static checks of the infrastructure: `tofu validate`, `trivy config 03-open-source`,
`checkov -d 03-open-source/04-opentofu`. Every skipped rule has its reason next to the resource.

## Cost of leaving it running

About 8.3 USD per day: Fargate 8 vCPU and 16 GB ARM64 about 7.6, internal ALB about 0.5, CloudWatch Logs,
ECR (5 GB) and Secrets Manager under 0.2. A build is a few minutes of CodeBuild, cents, and only when you deploy. CloudFront and the VPC origin have no fixed fee at this traffic.
OpenAI, Anthropic and Bedrock calls are billed by those providers. Set `desired_count` to 0 (a one-line
change) or run `destroy.sh` to stop paying.

## Known limits

- One task, in-memory sessions: a restart loses conversations and traces.
- Shared password, no rate limit, no WAF.
- ECS Exec does not start on a read-only root file system, so only the Jaeger container (no shell, uid 10001)
  is writable; you cannot open a shell in the other containers.
- The `coding` pack opens HTTPS connections to three public MCP servers (AWS Knowledge, DeepWiki, Context7). The
  security group already allows outbound 443; a pack with `continue_on_error` keeps working if one is down.
- Ollama on 8 vCPU is slow with a coding prompt: the first builder turn (about 5,500 tokens of prompt) took
  6 minutes 40 seconds and one turn that thought at length took 17 minutes 30 seconds (7 to 8 tokens/s
  generating). The SSE keep-alive holds the connection, but a live demo should use the hosted models and
  keep Ollama for the last turn. A smaller model or a larger task changes this. Numbers in
  `05-evals/runs/2026-12-24-oss-fargate.md`.
- Strands Box cannot run inside Fargate: see "Strands Box on Fargate" below.

## Strands Box on Fargate

Not possible today, and nothing here implements it. Box needs to create user, mount, process, IPC and UTS
namespaces, mount a fresh `/proc`, and call `unshare`, `mount`, `umount2` and `pivot_root`; inside a container
the container's own seccomp and AppArmor profiles apply first and must permit those calls, and nothing may
hide or mask `/proc`
([Linux requirements](https://github.com/strands-agents/box/blob/main/docs/user/linux-requirements.md)).
The tested EKS example sets pod user namespaces, `procMount: Unmasked` and an outer
`seccompProfile: Unconfined`
([EKS example](https://github.com/strands-agents/box/blob/main/examples/cloud-deployments/eks/README.md)).
ECS on Fargate exposes none of these: `privileged` and `dockerSecurityOptions` are not valid, and in
`linuxParameters` the only capability you can add is `SYS_PTRACE`
([Fargate task definition differences](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-tasks-services.html)).
So the profile Box documents cannot be requested on Fargate. The documented open-source path is Kubernetes: Amazon
EKS with Amazon Linux 2023 ARM64 managed nodes (EC2, not Fargate), the Pod settings above, Box Core ARM64 and
the three Box executables in the image, then the checks of the
[cloud deployment guide](https://github.com/strands-agents/box/blob/main/docs/user/cloud-deployments.md).
Whether ECS on EC2 (which allows `dockerSecurityOptions`) would work is not documented by Box and was not tested.
Until then the sample keeps `AGENT_SANDBOX` unset here, so builder mode has the Monty sandbox only.

## Documentation followed (read on 2026-12-24)

- [Strands: deploy to AWS Fargate](https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_fargate/)
- [Strands: traces](https://strandsagents.com/docs/user-guide/sdk/observability-evaluation/traces/)
- [CloudFront: restrict access with VPC origins](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html)
- [Amazon ECS: task definition parameters](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_definition_parameters.html) (secrets, `readonlyRootFilesystem`, Fargate capabilities)
- [Amazon ECS Exec](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-exec.html) (not supported with a read-only root file system)
- [Caddy: basic_auth](https://caddyserver.com/docs/caddyfile/directives/basic_auth)
- [FastAPI: server-sent events](https://fastapi.tiangolo.com/tutorial/server-sent-events/)
- [Strands Box: Linux requirements](https://github.com/strands-agents/box/blob/main/docs/user/linux-requirements.md) and [cloud deployments](https://github.com/strands-agents/box/blob/main/docs/user/cloud-deployments.md)
- Image and provider versions checked on 2026-12-24: AWS provider 6.75.0, OpenTofu 1.13.13, Ollama 0.40.25,
  Jaeger 2.23.0, Caddy 2.11.9, Python 3.13.18.
