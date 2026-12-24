#!/usr/bin/env bash
# Open the Jaeger UI of the running task on http://127.0.0.1:16686 (ECS Exec + SSM port forwarding).
# Needs the Session Manager plugin: brew install session-manager-plugin
set -euo pipefail
: "${AWS_PROFILE:?set AWS_PROFILE}"
export AWS_REGION="${AWS_REGION:-us-east-1}"
NAME="${NAME:-model-swap-oss}"
TASK="$(aws ecs list-tasks --cluster "$NAME" --service-name "$NAME" --query 'taskArns[0]' --output text)"
TASK_ID="${TASK##*/}"
RUNTIME="$(aws ecs describe-tasks --cluster "$NAME" --tasks "$TASK" \
  --query 'tasks[0].containers[?name==`jaeger`].runtimeId | [0]' --output text)"
echo "Jaeger UI: http://127.0.0.1:${LOCAL_PORT:-16686}  (Ctrl-C to close)"
aws ssm start-session --target "ecs:${NAME}_${TASK_ID}_${RUNTIME}" \
  --document-name AWS-StartPortForwardingSession \
  --parameters "{\"portNumber\":[\"16686\"],\"localPortNumber\":[\"${LOCAL_PORT:-16686}\"]}"
