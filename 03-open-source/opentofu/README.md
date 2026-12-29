# OpenTofu Module for the Lambda MicroVMs Deployment

This module deploys the Lambda MicroVMs track of [`../README.md`](../README.md): sign-in, broker, user-to-MicroVM table, MicroVM image and page. The design and the security model are in that README.

## What does each file create?

| File | Resources |
|---|---|
| `versions.tf` | OpenTofu `>= 1.11, < 2`, the AWS provider `~> 6.75` (exact build in `.terraform.lock.hcl`), the S3 backend, default tag `project` |
| `variables.tf` | Inputs, each with a description and validation. `email_sender`, `image_tag` and `tools_tag` have no default; `provider_keys` is ephemeral |
| `secrets.tf` | The provider-keys secret and its value as a write-only attribute (`secret_string_wo`), never in the plan or the state |
| `image.tf` | The agent MicroVM image, through a CloudFormation stack (`AWS::Lambda::MicrovmImage`) |
| `tools.tf` | The tools MicroVM image (agentgateway), its role, and the permissions the agent MicroVMs and the broker get for it |
| `web.tf` | CloudFront: the page from S3, and `/mvm/*` sent to the caller's MicroVM by a CloudFront Function; one response headers policy on both (the page's CSP as a header with `frame-ancestors 'none'`, HSTS, frame denial, `nosniff`, no referrer); `config.json` |
| Other `.tf` files | Named for what they create: `auth` (Cognito), `ses`, `iam`, `broker`, `storage`, `outputs` |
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

# 1. Build the zips this module uploads.
../scripts/package.sh
export TF_VAR_image_tag="$(cat ../.build/image.tag)" TF_VAR_tools_tag="$(cat ../.build/tools.tag)"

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

`TF_VAR_provider_keys` is required on every plan, apply and destroy, but OpenTofu sends it only when `provider_keys_version` changes. To write new provider keys, export them and raise the version: `tofu apply -var provider_keys_version=2`. Write-only values are never compared, so the version number is what tells OpenTofu to send them again.

## What do I check before a change?

```bash
tofu fmt -check && tofu validate
tofu plan -var publish_web=true      # no "must be replaced" on the SES identity or the Cognito pool
```

## How do I remove it?

The steps are in [`../README.md`](../README.md#how-do-i-remove-the-microvm-deployment). The state bucket stays; delete it by hand when nothing else uses it.
