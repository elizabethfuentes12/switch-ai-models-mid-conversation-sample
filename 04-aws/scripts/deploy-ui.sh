#!/usr/bin/env bash
# Publish 02-web/ to the UI bucket and refresh CloudFront. One command, safe to repeat.
#   AWS_PROFILE=<profile> bash 04-aws/scripts/deploy-ui.sh
# It also writes config.json (public values only: no keys, no passwords) next to the UI files.
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_REGION=us-east-1
PY=04-aws/.venv/bin/python

out() { $PY - "$@" <<'PYEOF'
import sys
sys.path.insert(0, "04-aws/scripts")
from _stack import outputs
stack, key = sys.argv[1], sys.argv[2]
try:
    print(outputs(stack).get(key, ""))
except Exception:
    print("")
PYEOF
}

BUCKET=$(out ModelSwapBase BucketName)
DIST=$(out ModelSwapBase UiDistributionId)
[ -n "$BUCKET" ] || { echo "ModelSwapBase is not deployed" >&2; exit 1; }
[ -d 02-web ] && [ -f 02-web/index.html ] || { echo "02-web/index.html not found" >&2; exit 1; }

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
cp -R 02-web/. "$TMP/"
$PY - "$TMP/config.json" <<'PYEOF'
import json, sys
sys.path.insert(0, "04-aws/scripts")
from _stack import REGION, outputs

base = outputs("ModelSwapBase")
cfg = {
    "region": REGION,
    "cognitoDomain": base["CognitoDomain"],
    "clientId": base["WebClientId"],
    "scopes": ["openid", "aws.cognito.signin.user.admin"],
    "targets": [],
}
for label, stack in (("lambda", "ModelSwapLambda"), ("agentcore", "ModelSwapAgentCore")):
    try:
        url = outputs(stack).get("ApiUrl")
    except Exception:
        url = None
    if url:
        cfg["targets"].append({"id": label, "label": label, "url": url})
json.dump(cfg, open(sys.argv[1], "w"), indent=2)
PYEOF
aws s3 sync "$TMP/" "s3://$BUCKET/" --delete --only-show-errors
aws cloudfront create-invalidation --distribution-id "$DIST" --paths '/*' --query 'Invalidation.Status' --output text
echo "UI published: $(out ModelSwapBase UiUrl)"
