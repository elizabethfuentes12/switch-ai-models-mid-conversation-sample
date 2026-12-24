#!/usr/bin/env bash
# Build, push and deploy the open-source track to Amazon ECS on AWS Fargate with OpenTofu.
#
#   [PACK=<folder under 01-agent/packs, default coding>] AWS_PROFILE=<your-profile> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... 03-open-source/scripts/deploy.sh
#
# Needs: opentofu, aws CLI v2, jq, htpasswd, openssl, zip, git. Images are built by AWS CodeBuild, not locally.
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
# Placeholder tags: only the repository, the two secrets and the image build project are created in this step.
export TF_VAR_app_tag=pending TF_VAR_ollama_tag=pending TF_VAR_proxy_tag=pending TF_VAR_jaeger_tag=pending
tofu_ apply -input=false -auto-approve \
  -target=aws_ecr_repository.this -target=aws_secretsmanager_secret.provider_keys -target=aws_secretsmanager_secret.auth \
  -target=aws_codebuild_project.images -target=aws_s3_bucket_policy.source_tls_only -target=aws_s3_bucket_lifecycle_configuration.source \
  -target=aws_s3_bucket_server_side_encryption_configuration.source -target=aws_s3_bucket_public_access_block.source \
  -target=aws_s3_bucket_versioning.source -target=aws_iam_role_policy.codebuild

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

say "3/5 Images: zip the sources, build on CodeBuild (ARM64), push to Amazon ECR"
cd "$ROOT"
PACK="${PACK:-coding}"
# Sources the images need. Never the OpenTofu folder (it holds the state), screenshots or the demo recorder.
FILES="$(git ls-files -co --exclude-standard -- pyproject.toml uv.lock 01-agent 02-web 03-open-source |
  grep -v -E '^(03-open-source/04-opentofu/|02-web/(screenshots|demo)/|01-agent/tests/)' | sort)"
hash_of() { grep -E "$1" <<<"$FILES" | xargs shasum -a 256 | shasum -a 256 | cut -c1-12; }
APP_TAG="app-$(hash_of "^(pyproject.toml|uv.lock|01-agent/model_swap/|01-agent/packs/$PACK/|02-web/|03-open-source/(Containerfile|server/))")-$PACK"
PROXY_TAG="proxy-$(hash_of '^03-open-source/proxy/')"
OLLAMA_TAG="ollama-0.40.25-qwen3-4b-r2" # tags are immutable: bump the suffix when ollama/Containerfile changes
JAEGER_TAG="jaeger-2.23.0"

ZIP="$(mktemp -d)/source.zip"
zip -q "$ZIP" -@ <<<"$FILES"
BUCKET="$(cd "$TF" && tofu output -raw source_bucket)"
aws s3 cp --only-show-errors "$ZIP" "s3://$BUCKET/source.zip"
rm -f "$ZIP"

BUILD_ID="$(aws codebuild start-build --project-name "$NAME" --query build.id --output text \
  --environment-variables-override \
    name=APP_TAG,value="$APP_TAG" name=PROXY_TAG,value="$PROXY_TAG" name=OLLAMA_TAG,value="$OLLAMA_TAG" \
    name=JAEGER_TAG,value="$JAEGER_TAG" name=PACK,value="$PACK")"
echo "build: ${BUILD_ID##*:} (logs in CloudWatch /codebuild/$NAME)"
while :; do
  STATUS="$(aws codebuild batch-get-builds --ids "$BUILD_ID" --query 'builds[0].[buildStatus,currentPhase]' --output text)"
  echo "  $STATUS"
  case "$STATUS" in SUCCEEDED*) break ;; IN_PROGRESS*) sleep 30 ;; *) echo "build failed"; exit 1 ;; esac
done

say "4/5 OpenTofu apply"
export TF_VAR_app_tag="$APP_TAG" TF_VAR_ollama_tag="$OLLAMA_TAG" TF_VAR_proxy_tag="$PROXY_TAG" TF_VAR_jaeger_tag="$JAEGER_TAG"
tofu_ apply -input=false -auto-approve

say "5/5 Result"
echo "URL: $(cd "$TF" && tofu output -raw url)"
echo "Password: aws secretsmanager get-secret-value --secret-id $NAME/auth --query SecretString --output text | jq -r .AGENT_PASSWORD"
