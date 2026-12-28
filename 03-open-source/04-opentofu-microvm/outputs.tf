output "web_url" {
  value = "${local.web_url}/"
}

output "broker_url" {
  value = "${aws_apigatewayv2_stage.default.invoke_url}session"
}

output "user_pool_id" {
  value = aws_cognito_user_pool.this.id
}

output "ops_client_id" {
  value = aws_cognito_user_pool_client.ops.id
}

output "image_arn" {
  value = aws_cloudformation_stack.image.outputs["ImageArn"]
}

output "users_table" {
  value = aws_dynamodb_table.users.name
}

output "provider_keys_secret" {
  value = aws_secretsmanager_secret.provider_keys.name
}
