#!/usr/bin/env bash
# Users of the AWS CDK track's Cognito pool (ModelSwapBase). Only an administrator can create them.
#
#   users.sh add <email>      add a person: no password; they sign in with their email and an emailed one-time code
#   users.sh delete <email>
#
# Environment: AWS_PROFILE, AWS_REGION (default us-east-1). Same behavior as 03-open-source/scripts/users.sh.
# The pool signs in by username, so the email is the username and also the verified email attribute.
# The scripted test user is separate: create-test-user.py and get-token.py.
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_REGION="${AWS_REGION:-us-east-1}"
POOL="$(04-aws/.venv/bin/python - <<'PYEOF'
import sys
sys.path.insert(0, "04-aws/scripts")
from _stack import outputs
print(outputs("ModelSwapBase")["UserPoolId"])
PYEOF
)"
case "${1:-}" in
  add)
    [[ "${2:-}" == *@* ]] || { echo "usage: users.sh add <email>" >&2; exit 1; }
    # No password and no invitation email: the person signs in with their email and the code Cognito sends.
    aws cognito-idp admin-create-user --user-pool-id "$POOL" --username "$2" --message-action SUPPRESS \
      --user-attributes Name=email,Value="$2" Name=email_verified,Value=true >/dev/null
    echo "added $2: sign in with this email; Cognito emails a code each time" ;;
  delete)
    [[ "${2:-}" == *@* ]] || { echo "usage: users.sh delete <email>" >&2; exit 1; }
    aws cognito-idp admin-delete-user --user-pool-id "$POOL" --username "$2"; echo "deleted $2" ;;
  *) sed -n '2,9p' "$0"; exit 1 ;;
esac
