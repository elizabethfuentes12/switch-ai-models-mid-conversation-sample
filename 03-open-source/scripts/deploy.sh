#!/usr/bin/env bash
# Build, push and deploy the open-source track to Amazon ECS on AWS Fargate with OpenTofu.
#
#   [PACK=<folder under 01-agent/packs, default travel>] AWS_PROFILE=<your-profile> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... 03-open-source/scripts/deploy.sh
#
# Needs: podman (with a running machine), opentofu, aws CLI v2, jq, htpasswd, openssl.
# The provider keys are read from the shell environment and written to AWS Secrets Manager through
# stdin: they are not printed, not in argv, not in a file, not in the image and not in OpenTofu state.
# Every line printed is passed through mask() so a 12-digit account id never reaches the terminal.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="$ROOT/03-open-source/04-opentofu"
export AWS_REGION="${AWS_REGION:-us-east-1}" AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
NAME="${NAME:-model-swap-oss}"

mask() { sed -E 's/[0-9]{12}/****MASKED****/g'; }
say() { printf '\n== %s\n' "$*"; }
: "${AWS_PROFILE:?set AWS_PROFILE}" "${OPENAI_API_KEY:?set OPENAI_API_KEY}" "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY}"
export OPENAI_API_KEY ANTHROPIC_API_KEY

tofu_() { (cd "$TF" && tofu "$@") 2>&1 | mask; test "${PIPESTATUS[0]}" -eq 0; }

say "1/5 OpenTofu init and the parts the images and secrets need first"
tofu_ init -input=false
# Placeholder tags: only the repository and the two secrets are created in this step.
export TF_VAR_app_tag=pending TF_VAR_ollama_tag=pending TF_VAR_proxy_tag=pending TF_VAR_jaeger_tag=pending
tofu_ apply -input=false -auto-approve \
  -target=aws_ecr_repository.this -target=aws_secretsmanager_secret.provider_keys -target=aws_secretsmanager_secret.auth

say "2/5 Secrets (values never printed)"
jq -n '{OPENAI_API_KEY: env.OPENAI_API_KEY, ANTHROPIC_API_KEY: env.ANTHROPIC_API_KEY}' |
  aws secretsmanager put-secret-value --secret-id "$NAME/provider-keys" --secret-string file:///dev/stdin >/dev/null
if aws secretsmanager get-secret-value --secret-id "$NAME/auth" >/dev/null 2>&1; then
  echo "auth secret already has a value; kept"
else
  PASSWORD="$(openssl rand -base64 48 | tr -d '/+=\n' | cut -c1-40)"
  HASH="$(htpasswd -niBC 10 agent <<<"$PASSWORD" | cut -d: -f2)"
  PASSWORD="$PASSWORD" HASH="$HASH" jq -n '{AGENT_USER: "agent", AGENT_PASSWORD: env.PASSWORD, AUTH_HASH: env.HASH}' |
    aws secretsmanager put-secret-value --secret-id "$NAME/auth" --secret-string file:///dev/stdin >/dev/null
  unset PASSWORD HASH
  echo "auth secret created"
fi

say "3/5 Images (Podman, linux/arm64) pushed to Amazon ECR"
REPO="$(cd "$TF" && tofu output -raw repository_url)"
REG="${REPO%%/*}"
aws ecr get-login-password | podman login --username AWS --password-stdin "$REG" 2>&1 | mask

have() { aws ecr describe-images --repository-name "$NAME" --image-ids imageTag="$1" >/dev/null 2>&1; }
push() { # push <local image> <tag>
  if have "$2"; then echo "ecr already has $2"; else podman push "$1" "$REPO:$2" 2>&1 | tail -1 | mask; fi
}

cd "$ROOT"
podman build --platform linux/arm64 -q --build-arg "PACK=${PACK:-travel}" -f 03-open-source/Containerfile -t model-swap-app . >/dev/null
APP_TAG="app-$(podman image inspect model-swap-app --format '{{.Id}}' | cut -c1-12)"
push model-swap-app "$APP_TAG"

podman build --platform linux/arm64 -q -f 03-open-source/proxy/Containerfile -t model-swap-proxy 03-open-source/proxy >/dev/null
PROXY_TAG="proxy-$(podman image inspect model-swap-proxy --format '{{.Id}}' | cut -c1-12)"
push model-swap-proxy "$PROXY_TAG"

OLLAMA_TAG="ollama-0.40.25-qwen3-4b-r2" # tags are immutable: bump the suffix when ollama/Containerfile changes
if ! have "$OLLAMA_TAG"; then
  podman build --platform linux/arm64 -q -f 03-open-source/ollama/Containerfile -t model-swap-ollama 03-open-source/ollama >/dev/null
fi
push model-swap-ollama "$OLLAMA_TAG"

# Jaeger is copied into ECR so the task does not pull from Docker Hub (anonymous pull limits).
JAEGER_TAG="jaeger-2.23.0"
if ! have "$JAEGER_TAG"; then
  podman pull -q --platform linux/arm64 docker.io/jaegertracing/jaeger@sha256:3823829974ccfc2485d2e48b165579091f32295022ae80ca49704e2f4834116e >/dev/null
  podman tag docker.io/jaegertracing/jaeger@sha256:3823829974ccfc2485d2e48b165579091f32295022ae80ca49704e2f4834116e model-swap-jaeger
fi
push model-swap-jaeger "$JAEGER_TAG"

say "4/5 OpenTofu apply"
export TF_VAR_app_tag="$APP_TAG" TF_VAR_ollama_tag="$OLLAMA_TAG" TF_VAR_proxy_tag="$PROXY_TAG" TF_VAR_jaeger_tag="$JAEGER_TAG"
tofu_ apply -input=false -auto-approve

say "5/5 Result"
echo "URL: $(cd "$TF" && tofu output -raw url)"
echo "Password: aws secretsmanager get-secret-value --secret-id $NAME/auth --query SecretString --output text | jq -r .AGENT_PASSWORD"
