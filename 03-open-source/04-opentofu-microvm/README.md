# OpenTofu module of the Lambda MicroVMs deployment

This folder holds the OpenTofu configuration of the open-source track. It creates the sign-in (Amazon Cognito and an Amazon SES sender), the broker (an API Gateway HTTP API and an AWS Lambda function), the DynamoDB table that maps each user to a MicroVM, the MicroVM image, and the page (CloudFront and S3). The design and the security model are in [`../README.md`](../README.md).

## What does each file create?

| File | Resources |
|---|---|
| `versions.tf` | OpenTofu `>= 1.11.0`, the AWS provider pinned to `= 6.75.0`, default tag `project` |
| `variables.tf` | Inputs. `email_sender` and `image_tag` have no default |
| `main.tf` | Shared names (account, partition, image ARN, page URL) |
| `auth.tf` | Cognito user pool (Essentials tier, email-code sign-in, admin-created users), managed login, the web and ops app clients |
| `ses.tf` | The SES email identity Cognito sends the codes from |
| `secrets.tf` | The provider-keys secret. OpenTofu creates it empty; the deploy script writes the value through stdin, so it is never in the plan or the state |
| `iam.tf` | Build role, MicroVM execution role, broker role |
| `image.tf` | The MicroVM image, through a CloudFormation stack (`AWS::Lambda::MicrovmImage`) |
| `broker.tf` | API Gateway HTTP API with a Cognito JWT authorizer, the broker Lambda, its log group |
| `storage.tf` | S3 buckets (artifacts, page), DynamoDB table |
| `web.tf` | CloudFront: the page from S3, and `/mvm/*` sent to the caller's MicroVM by a CloudFront Function; `config.json` |
| `outputs.tf` | Page URL, broker URL, pool and client ids, image ARN, table and secret names |
| `.terraform.lock.hcl` | Provider checksums; committed so every run installs the same provider build |

## How do I run it step by step?

`../scripts/deploy-microvm.sh` runs these steps in order. To run them by hand, from this folder:

```bash
export AWS_PROFILE=<your-profile> AWS_REGION=us-east-1 TF_VAR_region=us-east-1
export TF_VAR_email_sender=<you@example.com> TF_VAR_pack=coding
export OPENAI_API_KEY=... ANTHROPIC_API_KEY=...

# 1. Build the two zips this module uploads (image build context and broker code).
../scripts/package.sh
export TF_VAR_image_tag="$(cat ../.build/image.tag)"

# 2. Install the pinned provider.
tofu init

# 3. Create the provider-keys secret, then write its value through stdin. jq reads the keys from the
#    environment (env.*), so they never appear in a command line that other processes can read.
tofu apply -target=aws_secretsmanager_secret.provider_keys
jq -n '{OPENAI_API_KEY: env.OPENAI_API_KEY, ANTHROPIC_API_KEY: env.ANTHROPIC_API_KEY}' |
  aws secretsmanager put-secret-value --secret-id "$(tofu output -raw provider_keys_secret)" --secret-string file:///dev/stdin

# 4. Create the SES sender, then click the link SES emails to that address.
tofu apply -target=aws_sesv2_email_identity.sender

# 5. Everything except the page (the MicroVM image takes about 10 minutes to build).
tofu apply -var publish_web=false

# 6. The denial checks must pass before the page goes out.
AWS_PROFILE=$AWS_PROFILE ../scripts/check-denials.sh

# 7. The page and its config.json.
tofu apply -var publish_web=true
tofu output -raw web_url
```

## Checks before a change

```bash
tofu fmt -check && tofu validate
tofu plan -var publish_web=true      # read what changes; no "must be replaced" on the SES identity or the pool
```

## Where is the state?

The state is local (`terraform.tfstate` in this folder), gitignored and not encrypted. It holds no provider key, but it holds account ids and resource names. Do not delete or move it, and back it up before a destroy. Run one apply at a time: a second one fails on the state lock.

## How do I remove it?

The steps are in [`../README.md`](../README.md#how-do-i-remove-it).
