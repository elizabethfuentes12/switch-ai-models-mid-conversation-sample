#!/usr/bin/env bash
# Create the S3 bucket that holds the OpenTofu state of 03-open-source/opentofu, once per account, and write
# 03-open-source/opentofu/backend.hcl (gitignored) for `tofu init -backend-config=backend.hcl`.
#
#   AWS_PROFILE=<your-profile> [AWS_REGION=us-east-1] [NAME=model-swap-mvm] 03-open-source/scripts/state-bucket.sh
#
# The bucket lives outside the module on purpose: `tofu destroy` must never delete its own state. It gets
# versioning (every state write can be restored), default encryption, all four Block Public Access settings,
# bucket-owner-enforced ownership (no ACLs) and a policy that denies any request without TLS.
# Locking uses the S3 backend's native lock file (use_lockfile), so no DynamoDB table is needed.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export AWS_REGION="${AWS_REGION:-us-east-1}"
NAME="${NAME:-model-swap-mvm}"
# A hash of the account id keeps the name unique per account without printing the id.
SUFFIX="$(aws sts get-caller-identity --query Account --output text | shasum -a 256 | cut -c1-10)"
BUCKET="${NAME}-tfstate-${SUFFIX}"

if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  echo "bucket exists: $BUCKET"
else
  if [ "$AWS_REGION" = us-east-1 ]; then
    aws s3api create-bucket --bucket "$BUCKET" --object-ownership BucketOwnerEnforced >/dev/null
  else
    aws s3api create-bucket --bucket "$BUCKET" --object-ownership BucketOwnerEnforced \
      --create-bucket-configuration "LocationConstraint=$AWS_REGION" >/dev/null
  fi
  echo "created: $BUCKET"
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'
aws s3api put-bucket-policy --bucket "$BUCKET" --policy "$(jq -nc --arg b "$BUCKET" '{
  Version: "2012-10-17",
  Statement: [{Sid: "TlsOnly", Effect: "Deny", Principal: "*", Action: "s3:*",
    Resource: ["arn:aws:s3:::\($b)", "arn:aws:s3:::\($b)/*"],
    Condition: {Bool: {"aws:SecureTransport": "false"}}}]}')"
aws s3api put-bucket-tagging --bucket "$BUCKET" --tagging "TagSet=[{Key=project,Value=$NAME},{Key=managed-by,Value=state-bucket.sh}]"

cat >"$ROOT/03-open-source/opentofu/backend.hcl" <<EOF
bucket = "$BUCKET"
key    = "$NAME/terraform.tfstate"
region = "$AWS_REGION"
EOF
echo "wrote 03-open-source/opentofu/backend.hcl (gitignored)"
