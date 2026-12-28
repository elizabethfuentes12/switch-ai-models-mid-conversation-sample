#!/usr/bin/env bash
# Users of the MicroVM deployment (Amazon Cognito; only an administrator can create them).
#
#   users.sh add <email>          add a person: no password; they sign in with their email and an emailed one-time code
#   users.sh test-token <name>    access token of the test user <name>@example.invalid (created on first use,
#                                 password random and kept only in Secrets Manager <name-prefix>/test-users).
#                                 Prints the token on stdout for AGENT_TOKEN; never paste it anywhere.
#   users.sh delete <email>
#
# Environment: AWS_PROFILE, AWS_REGION (default us-east-1), NAME (resource prefix, default model-swap-mvm; must match
# the OpenTofu variable "name").
# test-token signs in with AdminInitiateAuth on the "ops" client, which needs IAM credentials of the account.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="$ROOT/03-open-source/04-opentofu-microvm"
export AWS_REGION="${AWS_REGION:-us-east-1}"
out() { (cd "$TF" && tofu output -raw "$1"); }
POOL="$(out user_pool_id)"
NAME="${NAME:-model-swap-mvm}"
case "${1:-}" in
  add)
    # No password and no invitation email: the person signs in with their email and the code Cognito sends.
    aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$2" --message-action SUPPRESS \
      --user-attributes Name=email,Value="$2" Name=email_verified,Value=true >/dev/null
    echo "added $2: sign in with this email; Cognito emails a code each time" ;;
  delete)
    aws cognito-idp admin-delete-user --user-pool-id "$POOL" --username "$2"; echo "deleted $2" ;;
  test-token)
    [[ "$2" =~ ^[a-z0-9-]{1,32}$ ]] || { echo "name: a-z 0-9 -" >&2; exit 1; }
    EMAIL="$2@example.invalid" SID="$NAME/test-users"
    umask 077; TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
    aws secretsmanager describe-secret --secret-id "$SID" >/dev/null 2>&1 ||
      aws secretsmanager create-secret --name "$SID" --secret-string '{}' >/dev/null
    BLOB="$(aws secretsmanager get-secret-value --secret-id "$SID" --query SecretString --output text)"
    PW="$(jq -r --arg u "$EMAIL" '.[$u] | if type == "object" then .password else . end // empty' <<<"$BLOB")"
    if [ -z "$PW" ]; then
      PW="$(python3 -c 'import secrets,string; a=string.ascii_letters+string.digits; print(secrets.choice("ABCDEFGH")+secrets.choice("abcdefgh")+secrets.choice("23456789")+"#"+"".join(secrets.choice(a) for _ in range(36)))')"
      aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$EMAIL" --message-action SUPPRESS \
        --user-attributes Name=email,Value="$EMAIL" Name=email_verified,Value=true >/dev/null
      # Passwords go through a private temporary file, never argv (other processes can read argv).
      jq -n --arg pool "$POOL" --arg u "$EMAIL" --arg p "$PW" '{UserPoolId:$pool, Username:$u, Password:$p, Permanent:true}' >"$TMP"
      aws cognito-idp admin-set-user-password --cli-input-json "file://$TMP" >/dev/null
      jq --arg u "$EMAIL" --arg p "$PW" '.[$u]=$p' <<<"$BLOB" |
        aws secretsmanager put-secret-value --secret-id "$SID" --secret-string file:///dev/stdin >/dev/null
    fi
    jq -n --arg u "$EMAIL" --arg p "$PW" '{USERNAME:$u, PASSWORD:$p}' >"$TMP"
    aws cognito-idp admin-initiate-auth --user-pool-id "$POOL" --client-id "$(out ops_client_id)" \
      --auth-flow ADMIN_USER_PASSWORD_AUTH --auth-parameters "file://$TMP" \
      --query AuthenticationResult.AccessToken --output text ;;
  *) sed -n '2,13p' "$0"; exit 1 ;;
esac
