# Only the containers. The values are set by scripts/deploy.sh from the shell, so they are never in
# the OpenTofu code, the plan, or the state.

# AWS-managed key; a customer-managed key adds cost for no gain here
# trivy:ignore:AVD-AWS-0098
resource "aws_secretsmanager_secret" "provider_keys" {
  # checkov:skip=CKV_AWS_149: AWS-managed key
  # checkov:skip=CKV2_AWS_57: values are third-party API keys, rotated by the owner
  name                    = "${var.name}/provider-keys"
  description             = "OPENAI_API_KEY and ANTHROPIC_API_KEY, injected as ECS secrets"
  recovery_window_in_days = 0 # a sample: destroy and redeploy with the same name
}

# AWS-managed key
# trivy:ignore:AVD-AWS-0098
resource "aws_secretsmanager_secret" "auth" {
  # checkov:skip=CKV_AWS_149: AWS-managed key
  # checkov:skip=CKV2_AWS_57: the password is generated once by deploy.sh; rotate by deleting the secret and redeploying
  name                    = "${var.name}/auth"
  description             = "AUTH_HASH (bcrypt, injected into the proxy) and AGENT_PASSWORD (for the owner to read)"
  recovery_window_in_days = 0
}
