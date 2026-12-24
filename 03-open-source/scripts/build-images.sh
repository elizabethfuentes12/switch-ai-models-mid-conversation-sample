#!/usr/bin/env bash
# Runs inside CodeBuild (buildspec.yml): builds the four images and pushes them to ECR.
# Needs REPOSITORY_URI, APP_TAG, PROXY_TAG, OLLAMA_TAG, JAEGER_TAG and PACK in the environment.
# An image whose tag is already in ECR is not built again (the repository has immutable tags).
set -euo pipefail

REPO_NAME="${REPOSITORY_URI#*/}"
have() { aws ecr describe-images --repository-name "$REPO_NAME" --image-ids imageTag="$1" >/dev/null 2>&1; }
# Docker Hub throttles anonymous pulls from shared build hosts: retry with a growing pause.
retry() { for i in 1 2 3 4 5; do "$@" && return 0; echo "retry $i: $1 $2"; sleep $((i * 20)); done; return 1; }

build_push() { # build_push <tag> <Containerfile> <context> [extra docker build args]
  local tag="$1" file="$2" ctx="$3"; shift 3
  if have "$tag"; then echo "ecr already has $tag"; return; fi
  retry docker build -q "$@" -f "$file" -t "$REPOSITORY_URI:$tag" "$ctx"
  docker push -q "$REPOSITORY_URI:$tag"
}

build_push "$APP_TAG" 03-open-source/Containerfile . --build-arg "PACK=$PACK"
build_push "$PROXY_TAG" 03-open-source/proxy/Containerfile 03-open-source/proxy
build_push "$OLLAMA_TAG" 03-open-source/ollama/Containerfile 03-open-source/ollama

# Jaeger is copied into ECR so the task does not pull from Docker Hub at start.
JAEGER_SRC=docker.io/jaegertracing/jaeger@sha256:3823829974ccfc2485d2e48b165579091f32295022ae80ca49704e2f4834116e
if have "$JAEGER_TAG"; then
  echo "ecr already has $JAEGER_TAG"
else
  retry docker pull -q "$JAEGER_SRC"
  docker tag "$JAEGER_SRC" "$REPOSITORY_URI:$JAEGER_TAG"
  docker push -q "$REPOSITORY_URI:$JAEGER_TAG"
fi
