# OpenTofu Module for the Lambda MicroVMs Deployment

This module creates the sign-in (Amazon Cognito and an Amazon SES sender), the broker (an API Gateway HTTP API and an AWS Lambda function), the DynamoDB table that maps each user to a MicroVM, the MicroVM image, and the page (CloudFront and S3). The design and the security model are in [`../README.md`](../README.md).

## What does each file create?

| File | Resources |
|---|---|
| `versions.tf` | OpenTofu `>= 1.11, < 2`, the AWS provider `~> 6.75` (exact build in `.terraform.lock.hcl`), the S3 backend, default tag `project` |
| `variables.tf` | Inputs, each with a description and validation. `email_sender` and `image_tag` have no default; `provider_keys` is ephemeral |
| `main.tf` | Shared names (account, partition, image ARN, page URL) |
| `auth.tf` | Cognito user pool (Essentials tier, email-code sign-in, admin-created users), managed login, the web and ops app clients; a precondition that waits for the SES sender |
| `ses.tf` | The SES email identity Cognito sends the codes from |
| `secrets.tf` | The provider-keys secret and its value as a write-only attribute (`secret_string_wo`), never in the plan or the state |
| `iam.tf` | Build role, MicroVM execution role, broker role |
| `image.tf` | The MicroVM image, through a CloudFormation stack (`AWS::Lambda::MicrovmImage`) |
| `broker.tf` | API Gateway HTTP API with a Cognito JWT authorizer, the broker Lambda, its log group |
| `storage.tf` | S3 buckets (artifacts, page), DynamoDB table |
| `web.tf` | CloudFront: the page from S3, and `/mvm/*` sent to the caller's MicroVM by a CloudFront Function; `config.json` |
| `outputs.tf` | Page URL, broker URL, pool and client ids, image ARN, table and secret names |
| `backend.example.hcl` | Shape of `backend.hcl` (gitignored), which `../scripts/state-bucket.sh` writes |

## Where is the state?

In an S3 bucket outside this module, so `tofu destroy` never deletes its own state. `../scripts/state-bucket.sh` creates the bucket once per account with versioning (every state write can be restored), default encryption, all four Block Public Access settings, no ACLs and a TLS-only policy, and writes `backend.hcl`. Locking uses the S3 backend's lock file (`use_lockfile`), so a second apply waits instead of corrupting the state.

## How do I run it step by step?

`../scripts/deploy-microvm.sh` runs these steps. By hand, from this folder:

```bash
export AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 TF_VAR_region=us-east-1
export TF_VAR_email_sender=<you@example.com> TF_VAR_pack=coding
export OPENAI_API_KEY=... ANTHROPIC_API_KEY=...
# Ephemeral: OpenTofu sends this to Secrets Manager and keeps it out of the plan and the state.
export TF_VAR_provider_keys="$(jq -nc '{OPENAI_API_KEY: env.OPENAI_API_KEY, ANTHROPIC_API_KEY: env.ANTHROPIC_API_KEY}')"

# 1. Build the two zips this module uploads.
../scripts/package.sh
export TF_VAR_image_tag="$(cat ../.build/image.tag)"

# 2. State bucket (once per account), then init against it.
../scripts/state-bucket.sh
tofu init -lockfile=readonly -backend-config=backend.hcl

# 3. Everything except the page. On the first run the apply stops at the Cognito pool with
#    "The SES sender is not verified yet": click the link SES emailed, then run the same apply again.
tofu apply -var publish_web=false

# 4. The denial checks must pass before the page goes out.
../scripts/check-denials.sh

# 5. The page and its config.json.
tofu apply -var publish_web=true
tofu output -raw web_url
```

To write new provider keys, export them and raise the version: `tofu apply -var provider_keys_version=2`. Write-only values are never compared, so the version number is what tells OpenTofu to send them again.

## Checks before a change

```bash
tofu fmt -check && tofu validate
tofu plan -var publish_web=true      # with the TF_VAR_* above; no "must be replaced" on the SES identity or the pool
```

## How do I remove it?

The steps are in [`../README.md`](../README.md#how-do-i-remove-it). The state bucket stays; delete it by hand when nothing else uses it.
