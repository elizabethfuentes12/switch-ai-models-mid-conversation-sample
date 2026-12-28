#!/usr/bin/env bash
# Deploy the open-source track on AWS Lambda MicroVMs with OpenTofu.
#
#   AWS_PROFILE=<your-profile> EMAIL_SENDER=<you@example.com> OPENAI_API_KEY=... ANTHROPIC_API_KEY=... [PACK=coding] 03-open-source/scripts/deploy-microvm.sh
#
# Order: (1) zips, (2) the provider-keys secret and its value (stdin only), (3) everything but the page,
# including the MicroVM image build (Lambda runs the Dockerfile in AWS, 15-30 min), (4) the denial checks
# (scripts/check-denials.sh): the broker must answer 401 without a token and a MicroVM 403 without one,
# (5) only then the page. Needs tofu, aws CLI v2, jq, python3, zip, rsync, curl. No Docker.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="$ROOT/03-open-source/04-opentofu-microvm"
export AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_DEFAULT_REGION="$AWS_REGION"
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
export TF_VAR_image_tag TF_VAR_pack="${PACK:-coding}"

say "2/5 provider keys (values never printed)"
tofu_ init -input=false
tofu_ apply -input=false -auto-approve -target=aws_secretsmanager_secret.provider_keys
SECRET="$(cd "$TF" && tofu output -raw provider_keys_secret)"
jq -n '{OPENAI_API_KEY: env.OPENAI_API_KEY, ANTHROPIC_API_KEY: env.ANTHROPIC_API_KEY}' |
  aws secretsmanager put-secret-value --secret-id "$SECRET" --secret-string file:///dev/stdin >/dev/null

say "3/5 infrastructure and MicroVM image, without the page"
tofu_ apply -input=false -auto-approve -var publish_web=false

say "4/5 denial checks"
bash "$ROOT/03-open-source/scripts/check-denials.sh"

say "5/5 page"
tofu_ apply -input=false -auto-approve -var publish_web=true
echo "Page: $(cd "$TF" && tofu output -raw web_url)"
echo "Add a user: 03-open-source/scripts/users.sh add <email>  (no password: they sign in with an emailed code)"
