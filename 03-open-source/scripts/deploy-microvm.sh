#!/usr/bin/env bash
# Deploy the open-source track on AWS Lambda MicroVMs with OpenTofu.
#
#   AWS_PROFILE=<your-profile> EMAIL_SENDER=<you@example.com> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... \
#     [PACK=coding] [PROVIDER_KEYS_VERSION=1] 03-open-source/scripts/deploy-microvm.sh
#
# Order: (1) zips, (2) the state bucket and `tofu init` (state in S3, scripts/state-bucket.sh), (3) one apply of
# everything but the page. On the first run it stops at the Cognito pool until SES verifies EMAIL_SENDER: the
# script waits for the click on the link SES emails, then applies again. (4) the denial checks
# (scripts/check-denials.sh): the broker must answer 401 without a token and a MicroVM 403 without one, (5) the
# page. The provider keys reach Secrets Manager as a write-only attribute, never in the plan or the state; raise
# PROVIDER_KEYS_VERSION to write new keys. Run one deployment at a time (the S3 lock file stops a second one).
# Needs tofu >= 1.11, aws CLI v2, jq, python3, zip, rsync, curl. No Docker.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="$ROOT/03-open-source/opentofu"
export AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_DEFAULT_REGION="$AWS_REGION"
export TF_VAR_region="$AWS_REGION"   # OpenTofu's provider region follows the shell; only us-east-1 is verified
# EMAIL_SENDER: the address Cognito sends sign-in codes from (SES mails it a verification link on the first run).
: "${AWS_PROFILE:?set AWS_PROFILE}" "${OPENAI_API_KEY:?set OPENAI_API_KEY}" "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY}"
: "${EMAIL_SENDER:?set EMAIL_SENDER}"
export TF_VAR_email_sender="$EMAIL_SENDER"
mask() { sed -E 's/[0-9]{12}/****MASKED****/g'; }
say() { printf '\n== %s\n' "$*"; }
tofu_() { (cd "$TF" && tofu "$@") 2>&1 | mask; test "${PIPESTATUS[0]}" -eq 0; }

say "1/5 zips"
PACK="${PACK:-coding}" bash "$ROOT/03-open-source/scripts/package.sh"
TF_VAR_image_tag="$(cat "$ROOT/03-open-source/.build/image.tag")"
TF_VAR_tools_tag="$(cat "$ROOT/03-open-source/.build/tools.tag")"
export TF_VAR_image_tag TF_VAR_tools_tag TF_VAR_pack="${PACK:-coding}"
# Ephemeral and write-only (variables.tf): read from the environment, never written to disk or argv.
TF_VAR_provider_keys="$(jq -nc '{OPENAI_API_KEY: env.OPENAI_API_KEY, ANTHROPIC_API_KEY: env.ANTHROPIC_API_KEY}')"
export TF_VAR_provider_keys TF_VAR_provider_keys_version="${PROVIDER_KEYS_VERSION:-1}"

say "2/5 state in S3"
[ -f "$TF/backend.hcl" ] || bash "$ROOT/03-open-source/scripts/state-bucket.sh"
tofu_ init -input=false -lockfile=readonly -backend-config=backend.hcl

# The page stays up on a re-run: only the first deployment applies without it and checks the denials first.
# A state that cannot be read stops here: treating it as a first deployment would delete the live page.
STATE="$(cd "$TF" && tofu state list)" || { echo "could not read the OpenTofu state; nothing changed" >&2; exit 1; }
PUBLISHED=false
grep -q '^aws_s3_object.config' <<<"$STATE" && PUBLISHED=true

say "3/5 infrastructure and MicroVM image (publish_web=$PUBLISHED)"
if ! tofu_ apply -input=false -auto-approve -var publish_web=$PUBLISHED; then
  # The only expected stop is the SES precondition on the Cognito pool (auth.tf).
  for _ in $(seq 1 120); do
    [ "$(aws sesv2 get-email-identity --email-identity "$EMAIL_SENDER" --query VerifiedForSendingStatus --output text 2>/dev/null)" = True ] && break
    echo "  waiting: open the email from no-reply-aws@amazon.com at $EMAIL_SENDER (check spam) and click the link"
    sleep 15
  done
  tofu_ apply -input=false -auto-approve -var publish_web=$PUBLISHED
fi

say "4/5 denial checks"
bash "$ROOT/03-open-source/scripts/check-denials.sh"

say "5/5 page"
tofu_ apply -input=false -auto-approve -var publish_web=true
echo "Page: $(cd "$TF" && tofu output -raw web_url)"
echo "Add a user: 03-open-source/scripts/users.sh add <email>  (no password: they sign in with an emailed code)"
