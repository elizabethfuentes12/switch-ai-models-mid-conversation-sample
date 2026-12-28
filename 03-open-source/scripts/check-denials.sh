#!/usr/bin/env bash
# Denial checks, run before the page is published (deploy-microvm.sh step 4) and any time after.
# Exits non-zero at the first check that does not get the expected status. Tokens are never printed.
#
#   broker, no token / a forged token             -> 401 (API Gateway JWT authorizer)
#   test users a and b each get their own MicroVM  -> two different endpoints
#   MicroVM, no token                              -> 403
#   MicroVM, a's token on port 9000 (the hooks)    -> 403
#   MicroVM of a, b's token                        -> 403
#   MicroVM of a, a's token, GET /ping             -> 200
#   tools MicroVM, no token / a's token            -> 403 (a's token is scoped to a's MicroVM)
#   MicroVM of a lists the tools MicroVM's tools   -> its agent reached the tools MicroVM (no model call)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="$ROOT/03-open-source/opentofu"
BROKER="$(cd "$TF" && tofu output -raw broker_url)"
fail=0
expect() { # name expected actual
  if [ "$2" = "$3" ]; then echo "ok   $1: $3"; else echo "FAIL $1: expected $2, got $3"; fail=1; fi
}
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 60 "$@"; }

expect "broker without a token" 401 "$(code -X POST "$BROKER")"
# A forged token with an empty payload and no signature, not a credential.
expect "broker with a forged token" 401 "$(code -X POST -H 'Authorization: Bearer eyJhbGciOiJSUzI1NiJ9.e30.x' "$BROKER")"  # gitleaks:allow

session() { # user -> JSON {endpoint, token}; retries while the MicroVM starts
  local tok out
  tok="$("$ROOT/03-open-source/scripts/users.sh" test-token "$1")"
  for _ in 1 2 3 4 5 6; do
    out="$(curl -s --max-time 60 -X POST -H "Authorization: Bearer $tok" "$BROKER")"
    jq -e .token >/dev/null 2>&1 <<<"$out" && { echo "$out"; return; }
    sleep 10
  done
  echo "broker gave no session for $1: $(jq -c 'del(.token)' <<<"$out" 2>/dev/null || echo "$out")" >&2; return 1
}
A="$(session check-a)"; B="$(session check-b)"
EA="$(jq -r .endpoint <<<"$A")"; EB="$(jq -r .endpoint <<<"$B")"
[ "$EA" != "$EB" ] && echo "ok   two users, two MicroVMs" || { echo "FAIL same MicroVM for two users"; fail=1; }
TA="$(jq -r .token <<<"$A")"; TB="$(jq -r .token <<<"$B")"

expect "MicroVM without a token" 403 "$(code "$EA/ping")"
expect "MicroVM hooks port with a user token" 403 "$(code -H "X-aws-proxy-auth: $TA" -H 'X-aws-proxy-port: 9000' -X POST "$EA/aws/lambda-microvms/runtime/v1/run")"
expect "MicroVM of user a with user b's token" 403 "$(code -H "X-aws-proxy-auth: $TB" "$EA/ping")"
expect "MicroVM of user a with a's token" 200 "$(code -H "X-aws-proxy-auth: $TA" "$EA/ping")"

# The shared tools MicroVM, recorded by the broker under #tools in the users table (read-only lookup).
ET="https://$(aws dynamodb get-item --table-name "${NAME:-model-swap-mvm}-users" --key '{"sub":{"S":"#tools"}}' \
  --query 'Item.endpoint.S' --output text)"
expect "tools MicroVM without a token" 403 "$(code -H 'X-aws-proxy-port: 3000' "$ET/mcp")"
expect "tools MicroVM with user a's token" 403 "$(code -H "X-aws-proxy-auth: $TA" -H 'X-aws-proxy-port: 3000' "$ET/mcp")"
for _ in 1 2 3 4 5 6; do # a MicroVM the broker just replaced may still be starting
  tools="$(curl -s --max-time 120 -H "X-aws-proxy-auth: $TA" -H 'content-type: application/json' -X POST "$EA/invocations" \
    -d '{"action":"agent","mode":"toolbox"}' | sed -n 's/^data: //p' | jq -r 'select(.type=="agent") | .tools[].name' 2>/dev/null)"
  [ -n "$tools" ] && break
  sleep 10
done
expect "agent of a gets check_python_syntax from the tools MicroVM" yes \
  "$(grep -q 'tools_pack_check_python_syntax' <<<"$tools" && echo yes || echo no)"
exit "$fail"
