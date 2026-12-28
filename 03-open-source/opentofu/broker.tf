# The broker: API Gateway HTTP API with a JWT authorizer (Cognito) in front of one Lambda function.

resource "aws_dynamodb_table" "users" {
  # checkov:skip=CKV_AWS_28: no point-in-time recovery: an item only points at a MicroVM that lives 8 h at most
  # checkov:skip=CKV_AWS_119: AWS-owned key is enough for MicroVM ids
  name         = "${var.name}-users"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "sub"
  attribute {
    name = "sub"
    type = "S"
  }
  server_side_encryption {
    enabled = true
  }
}

resource "aws_cloudwatch_log_group" "broker" {
  # checkov:skip=CKV_AWS_158: AWS-managed encryption
  # checkov:skip=CKV_AWS_338: one month
  name              = "/aws/lambda/${var.name}-broker"
  retention_in_days = 30
}

resource "aws_lambda_function" "broker" {
  # checkov:skip=CKV_AWS_116: no DLQ: synchronous calls from API Gateway
  # checkov:skip=CKV_AWS_117: no VPC: it calls only AWS APIs
  # checkov:skip=CKV_AWS_173: environment variables hold ARNs and numbers, no secret
  # checkov:skip=CKV_AWS_272: no code signing in this sample
  function_name    = "${var.name}-broker"
  role             = aws_iam_role.broker.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "handler.handler"
  filename         = var.broker_zip
  source_code_hash = filebase64sha256(var.broker_zip)
  timeout          = 28
  memory_size      = 256
  # Bounds what a burst of sign-ins can start: at most this many MicroVM runs at once.
  reserved_concurrent_executions = 5

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.broker.name
  }

  environment {
    variables = {
      IMAGE_ARN                = local.image_arn
      IMAGE_VERSION            = aws_cloudformation_stack.image.outputs["LatestVersion"] # older MicroVMs are replaced
      TOOLS_IMAGE_VERSION      = aws_cloudformation_stack.tools_image.outputs["LatestVersion"]
      TOOLS_IMAGE_ARN          = aws_cloudformation_stack.tools_image.outputs["ImageArn"] # waits for the tools image
      TOOLS_EXECUTION_ROLE_ARN = aws_iam_role.tools.arn
      TOOLS_KEY                = local.tools_key
      TABLE_NAME               = aws_dynamodb_table.users.name
      EXECUTION_ROLE_ARN       = aws_iam_role.execution.arn
      APP_PORT                 = "8080"
      TOKEN_MINUTES            = "30"
      MAX_IDLE_SECONDS         = tostring(var.max_idle_seconds)
      SUSPENDED_SECONDS        = tostring(var.suspended_seconds)
      MAX_DURATION_SECONDS     = tostring(var.max_duration_seconds)
    }
  }

  tracing_config {
    mode = "PassThrough"
  }
}

resource "aws_apigatewayv2_api" "broker" {
  name          = "${var.name}-broker"
  protocol_type = "HTTP"
  cors_configuration {
    allow_origins = concat([local.web_url], [for u in var.extra_callback_urls : trimsuffix(u, "/")])
    allow_methods = ["POST"]
    allow_headers = ["authorization", "content-type"]
    max_age       = 600
  }
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.broker.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    issuer   = "https://${aws_cognito_user_pool.this.endpoint}"
    audience = [aws_cognito_user_pool_client.web.id, aws_cognito_user_pool_client.ops.id]
  }
}

resource "aws_apigatewayv2_integration" "broker" {
  api_id                 = aws_apigatewayv2_api.broker.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.broker.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 29000
}

resource "aws_apigatewayv2_route" "session" {
  api_id             = aws_apigatewayv2_api.broker.id
  route_key          = "POST /session"
  target             = "integrations/${aws_apigatewayv2_integration.broker.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_cloudwatch_log_group" "api" {
  # checkov:skip=CKV_AWS_158: AWS-managed encryption
  # checkov:skip=CKV_AWS_338: one month
  name              = "/aws/apigateway/${var.name}-broker"
  retention_in_days = 30
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.broker.id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_rate_limit  = 2
    throttling_burst_limit = 5
  }
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api.arn
    format = jsonencode({
      requestId = "$context.requestId", ip = "$context.identity.sourceIp", route = "$context.routeKey",
      status    = "$context.status", authError = "$context.authorizer.error", latency = "$context.responseLatency"
    })
  }
}

resource "aws_lambda_permission" "api" {
  statement_id  = "api-gateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.broker.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.broker.execution_arn}/*/POST/session"
}
