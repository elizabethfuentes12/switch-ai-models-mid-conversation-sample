# The provider keys. The value is a write-only attribute (secret_string_wo): OpenTofu sends it to Secrets Manager
# and keeps it out of the code, the plan and the state.

# AWS-managed key; a customer-managed key adds cost for no gain here
# trivy:ignore:AVD-AWS-0098
resource "aws_secretsmanager_secret" "provider_keys" {
  # checkov:skip=CKV_AWS_149: AWS-managed key
  # checkov:skip=CKV2_AWS_57: third-party API keys, rotated by the owner
  name                    = "${var.name}/provider-keys"
  description             = "OPENAI_API_KEY and ANTHROPIC_API_KEY, read by each MicroVM at its first turn"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "provider_keys" {
  secret_id                = aws_secretsmanager_secret.provider_keys.id
  secret_string_wo         = var.provider_keys == null ? null : jsonencode(var.provider_keys)
  secret_string_wo_version = var.provider_keys_version
}
