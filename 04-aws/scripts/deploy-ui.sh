#!/usr/bin/env bash
# Publish 02-web/ to the UI bucket and refresh CloudFront. One command, safe to repeat.
#   AWS_PROFILE=<profile> bash 04-aws/scripts/deploy-ui.sh [lambda|agentcore]   (default: lambda)
# It writes config.json (public values only: no keys, no passwords) for the chosen target, so the
# UI talks to one deployment at a time; run it again with the other target to switch.
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_REGION=us-east-1
TARGET=${1:-lambda}
case "$TARGET" in lambda|agentcore) ;; *) echo "usage: deploy-ui.sh [lambda|agentcore]" >&2; exit 2;; esac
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
# Only what the page loads: the README, the demo recorder and anything else in 02-web stay unpublished.
cp 02-web/{index.html,client.js,app.js,compare.html,compare.js,style.css} "$TMP/"
$PY - "$TMP/config.json" "$TARGET" <<'PYEOF'
import json, sys
sys.path.insert(0, "04-aws/scripts")
from urllib.parse import quote
from _stack import REGION, outputs

target = sys.argv[2]
base = outputs("ModelSwapBase")
if target == "lambda":
    api_base, path = outputs("ModelSwapLambda")["ApiUrl"], "/invocations"
else:
    arn = outputs("ModelSwapAgentCore")["RuntimeArn"]
    api_base = f"https://bedrock-agentcore.{REGION}.amazonaws.com"
    path = f"/runtimes/{quote(arn, safe='')}/invocations?qualifier=DEFAULT"
domain = base["CognitoDomain"]
cfg = {
    "apiBase": api_base,
    "invocationsPath": path,
    "auth": {
        "enabled": True,
        "issuer": f"https://cognito-idp.{REGION}.amazonaws.com/{base['UserPoolId']}",
        "clientId": base["WebClientId"],
        "scope": "openid aws.cognito.signin.user.admin",
        "redirectUri": base["UiUrl"] + "/",
        # The page finds the authorize and token endpoints through OIDC discovery on the issuer; Cognito's
        # discovery document has no end-session endpoint, so the logout endpoint is given here
        # (https://docs.aws.amazon.com/cognito/latest/developerguide/logout-endpoint.html).
        "logoutEndpoint": domain + "/logout",
    },
}
json.dump(cfg, open(sys.argv[1], "w"), indent=2)
PYEOF
aws s3 sync "$TMP/" "s3://$BUCKET/" --delete --only-show-errors
aws cloudfront create-invalidation --distribution-id "$DIST" --paths '/*' --query 'Invalidation.Status' --output text
echo "UI published: $(out ModelSwapBase UiUrl)"
