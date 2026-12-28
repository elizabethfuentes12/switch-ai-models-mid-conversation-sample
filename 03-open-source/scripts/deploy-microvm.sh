#!/usr/bin/env bash
# Deploy the open-source track on AWS Lambda MicroVMs with OpenTofu.
#
#   AWS_PROFILE=<your-profile> EMAIL_SENDER=<you@example.com> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... [PACK=coding] 03-open-source/scripts/deploy-microvm.sh
#
# Order: (1) zips, (2) the provider-keys secret and its value (stdin only), (3) the SES sender identity, then a
# wait until the address is verified (the person clicks the link SES emails), (4) everything but the page,
# including Cognito and the MicroVM image build (Lambda runs the Dockerfile in AWS, about 10 min), (5) the denial
# checks (scripts/check-denials.sh): the broker must answer 401 without a token and a MicroVM 403 without one,
# (6) only then the page. Run one deployment at a time: two applies on the same state fail on the state lock. Needs tofu, aws CLI v2, jq, python3, zip, rsync, curl. No Docker.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="$ROOT/03-open-source/04-opentofu-microvm"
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

say "1/6 zips"
PACK="${PACK:-coding}" bash "$ROOT/03-open-source/scripts/package.sh"
TF_VAR_image_tag="$(cat "$ROOT/03-open-source/.build/image.tag")"
export TF_VAR_image_tag TF_VAR_pack="${PACK:-coding}"

say "2/6 provider keys (values never printed)"
tofu_ init -input=false
tofu_ apply -input=false -auto-approve -target=aws_secretsmanager_secret.provider_keys
SECRET="$(cd "$TF" && tofu output -raw provider_keys_secret)"
jq -n '{OPENAI_API_KEY: env.OPENAI_API_KEY, ANTHROPIC_API_KEY: env.ANTHROPIC_API_KEY}' |
  aws secretsmanager put-secret-value --secret-id "$SECRET" --secret-string file:///dev/stdin >/dev/null

say "3/6 sign-in sender: SES must verify EMAIL_SENDER before Cognito can send codes from it"
# Cognito's email-code sign-in needs a verified SES sender (Cognito "Email settings"). SES mails a link to the
# address the first time; this step waits for that click (up to 30 minutes) instead of failing later.
tofu_ apply -input=false -auto-approve -target=aws_sesv2_email_identity.sender
for _ in $(seq 1 120); do
  [ "$(aws sesv2 get-email-identity --email-identity "$EMAIL_SENDER" --query VerifiedForSendingStatus --output text)" = True ] && break
  echo "  waiting: open the email from no-reply-aws@amazon.com in that inbox (check spam) and click the link"
  sleep 15
done
[ "$(aws sesv2 get-email-identity --email-identity "$EMAIL_SENDER" --query VerifiedForSendingStatus --output text)" = True ] ||
  { echo "the sender is not verified yet: click the SES link, then run this script again" >&2; exit 1; }

say "4/6 infrastructure and MicroVM image, without the page"
tofu_ apply -input=false -auto-approve -var publish_web=false

say "5/6 denial checks"
bash "$ROOT/03-open-source/scripts/check-denials.sh"

say "6/6 page"
tofu_ apply -input=false -auto-approve -var publish_web=true
echo "Page: $(cd "$TF" && tofu output -raw web_url)"
echo "Add a user: 03-open-source/scripts/users.sh add <email>  (no password: they sign in with an emailed code)"
