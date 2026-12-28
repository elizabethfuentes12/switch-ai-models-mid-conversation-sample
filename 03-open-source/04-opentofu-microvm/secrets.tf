# The provider keys. The value is written by scripts/deploy-microvm.sh through stdin, never by OpenTofu, so it is
# not in the code, the plan or the state.

# AWS-managed key; a customer-managed key adds cost for no gain here
# trivy:ignore:AVD-AWS-0098
resource "aws_secretsmanager_secret" "provider_keys" {
  # checkov:skip=CKV_AWS_149: AWS-managed key
  # checkov:skip=CKV2_AWS_57: third-party API keys, rotated by the owner
  name                    = "${var.name}/provider-keys"
  description             = "OPENAI_API_KEY and ANTHROPIC_API_KEY, read by each MicroVM at its first turn"
  recovery_window_in_days = 0
}
