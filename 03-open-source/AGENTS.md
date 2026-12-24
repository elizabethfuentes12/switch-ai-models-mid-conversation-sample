# AGENTS.md (03-open-source)

The open-source track: the agent of `01-agent` served by FastAPI behind Caddy basic auth, with Ollama and
Jaeger, on ECS Fargate (ARM64) behind CloudFront, built with OpenTofu. Design and trade-offs in `README.md`.

## Layout

- `server/app.py`: FastAPI adapter (`/invocations` SSE, `/ping`). `Containerfile`, `proxy/`, `ollama/`: the images.
- `04-opentofu/`: infrastructure. `codebuild.tf` = source bucket + CodeBuild project that builds the images.
  State is local (`terraform.tfstate`, gitignored): never delete it.
- `buildspec.yml`, `scripts/build-images.sh`: what CodeBuild runs. `scripts/deploy.sh`, `destroy.sh`, `jaeger.sh`.

## Commands

- Deploy: `AWS_PROFILE=<your-profile> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... [PACK=coding] 03-open-source/scripts/deploy.sh`
  (needs tofu, aws, jq, htpasswd, zip, git; no Docker or Podman: images are built in CodeBuild).
- Test: `live_swap.py --url "https://agent:$PW@<cloudfront-domain>"`; password in Secrets Manager `model-swap-oss/auth`.
- Traces: `LOCAL_PORT=16687 03-open-source/scripts/jaeger.sh`. Destroy: `03-open-source/scripts/destroy.sh`.

## Conventions

- Image tags are immutable. The app tag hashes its inputs; the Ollama tag is bumped by hand (`-rN`) when
  `ollama/Containerfile` changes. Never commit account ids; the CodeBuild bucket name is computed from the account.
- Keys go from the shell to Secrets Manager through stdin only. Ollama and Jaeger bind to loopback.

## State

Deployed 2026-12-24 with the `coding` pack, images from CodeBuild, Ollama image without the identity key.
Gate green: see `05-evals/runs/2026-12-24-oss-fargate.md`. Strands Box is not possible on Fargate (README).
