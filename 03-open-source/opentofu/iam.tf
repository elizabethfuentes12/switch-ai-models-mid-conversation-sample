# Three roles, separated as the best practices ask: build (image creation), execution (each running
# MicroVM), broker (the Lambda function that runs MicroVMs and issues tokens).

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }
}

# Build role: read the build zip, write build logs ("Security and permissions" > "Build role").
resource "aws_iam_role" "build" {
  name_prefix        = "${var.name}-build-"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy" "build" {
  role = aws_iam_role.build.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${aws_s3_bucket.artifacts.arn}/image-*.zip" },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${aws_cloudwatch_log_group.microvms.arn}", "${aws_cloudwatch_log_group.microvms.arn}:*"]
      },
    ]
  })
}

# Execution role: runtime logs, the provider keys, the two Bedrock models of models.json.
resource "aws_iam_role" "execution" {
  name_prefix        = "${var.name}-exec-"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy" "execution" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${aws_cloudwatch_log_group.microvms.arn}", "${aws_cloudwatch_log_group.microvms.arn}:*"]
      },
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = aws_secretsmanager_secret.provider_keys.arn },
      {
        Effect = "Allow"
        Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
        Resource = [
          "arn:${local.partition}:bedrock:${var.region}:${local.account}:inference-profile/us.amazon.nova-2-lite-v1:0",
          "arn:${local.partition}:bedrock:*::foundation-model/amazon.nova-2-lite-v1:0",
          "arn:${local.partition}:bedrock:${var.region}::foundation-model/openai.gpt-oss-120b-1:0",
        ]
      },
    ]
  })
}

# Broker role: its own logs, its table item per user, and the MicroVM calls on this image only.
resource "aws_iam_role" "broker" {
  name_prefix        = "${var.name}-broker-"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy" "broker" {
  role = aws_iam_role.broker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.broker.arn}:*"
      },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem"], Resource = aws_dynamodb_table.users.arn },
      {
        Effect = "Allow"
        Action = [
          "lambda:RunMicrovm", "lambda:GetMicrovm", "lambda:CreateMicrovmAuthToken", "lambda:TerminateMicrovm",
        ]
        Resource = [local.image_arn, "${local.image_arn}:*"]
      },
      # RunMicrovm also needs lambda:PassNetworkConnector on each connector it attaches (Service Authorization
      # Reference, AWS Lambda, "RunMicrovm" dependent actions:
      # https://docs.aws.amazon.com/service-authorization/latest/reference/list_awslambda.html). The MicroVMs
      # guide's permission table does not list it; without it RunMicrovm returned AccessDeniedException.
      {
        Effect   = "Allow"
        Action   = ["lambda:PassNetworkConnector"]
        Resource = ["${local.connector}:HTTP_INGRESS", "${local.connector}:INTERNET_EGRESS"]
      },
      {
        Effect    = "Allow"
        Action    = "iam:PassRole"
        Resource  = aws_iam_role.execution.arn
        Condition = { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }
      },
    ]
  })
}
