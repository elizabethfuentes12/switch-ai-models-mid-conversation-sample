#!/usr/bin/env bash
# Remove everything deploy.sh created (the task, ALB, CloudFront, ECR images, secrets).
set -euo pipefail
TF="$(cd "$(dirname "$0")/../04-opentofu" && pwd)"
: "${AWS_PROFILE:?set AWS_PROFILE}"
export AWS_REGION="${AWS_REGION:-us-east-1}"
export TF_VAR_app_tag=x TF_VAR_ollama_tag=x TF_VAR_proxy_tag=x TF_VAR_jaeger_tag=x
cd "$TF" && tofu destroy -input=false -auto-approve 2>&1 | sed -E 's/[0-9]{12}/****MASKED****/g'
