output "web_url" {
  description = "URL of the page (CloudFront)."
  value       = "${local.web_url}/"
}

output "broker_url" {
  description = "POST /session route of the broker (needs a Cognito access token)."
  value       = "${aws_apigatewayv2_stage.default.invoke_url}session"
}

output "user_pool_id" {
  description = "Cognito user pool; scripts/users.sh reads it."
  value       = aws_cognito_user_pool.this.id
}

output "ops_client_id" {
  description = "Cognito app client for scripted test tokens (admin auth only)."
  value       = aws_cognito_user_pool_client.ops.id
}

output "image_arn" {
  description = "ARN of the MicroVM image."
  value       = aws_cloudformation_stack.image.outputs["ImageArn"]
}

output "users_table" {
  description = "DynamoDB table: user id to MicroVM id."
  value       = aws_dynamodb_table.users.name
}

output "provider_keys_secret" {
  description = "Name of the Secrets Manager secret with the provider keys (value written by scripts/deploy-microvm.sh)."
  value       = aws_secretsmanager_secret.provider_keys.name
}
