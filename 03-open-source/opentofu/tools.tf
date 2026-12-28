# The shared tools MicroVM: agentgateway in front of the pack's @tool functions and its remote MCP servers
# (03-open-source/gateway). OpenTofu builds its image; the broker runs one MicroVM of it and replaces it before
# its maximum duration, like the user MicroVMs (broker/handler.py). The agent MicroVMs reach it through its
# endpoint with a token they mint for port 3000 (microvm/main.py). Same image resource as image.tf; why it is
# a CloudFormation stack is explained there.

resource "aws_s3_object" "tools" {
  bucket = aws_s3_bucket.artifacts.id
  key    = "image-tools-${var.tools_tag}.zip" # matches the build role's image-*.zip
  source = var.tools_zip
  etag   = filemd5(var.tools_zip)
}

resource "aws_cloudformation_stack" "tools_image" {
  name = "${var.name}-tools-image"
  template_body = jsonencode({
    AWSTemplateFormatVersion = "2010-09-09"
    Resources = {
      Image = {
        Type = "AWS::Lambda::MicrovmImage"
        Properties = {
          Name                     = local.tools_name
          Description              = "agentgateway + ${var.pack} pack tools, build ${var.tools_tag}"
          BaseImageArn             = "arn:${local.partition}:lambda:${var.region}:aws:microvm-image:al2023-1"
          BaseImageVersion         = "4"
          BuildRoleArn             = aws_iam_role.build.arn
          AdditionalOsCapabilities = []
          CpuConfigurations        = [{ Architecture = "ARM_64" }]
          EgressNetworkConnectors  = ["${local.connector}:INTERNET_EGRESS"]
          CodeArtifact             = { Uri = "s3://${aws_s3_bucket.artifacts.id}/${aws_s3_object.tools.key}" }
          # Smallest size (0.5 GB, 0.25 vCPU, peak 2 GB / 1 vCPU): a proxy and one small Python server.
          Resources = [{ MinimumMemoryInMiB = 512 }]
          Logging   = { CloudWatch = { LogGroup = aws_cloudwatch_log_group.microvms.name } }
          # The resource type requires the property (CloudFormation rejected the stack without it).
          EnvironmentVariables = [{ Key = "AWS_DEFAULT_REGION", Value = var.region }]
          Hooks = {
            Port              = 9000
            MicrovmImageHooks = { Ready = "ENABLED", ReadyTimeoutInSeconds = 300, Validate = "ENABLED", ValidateTimeoutInSeconds = 300 }
          }
          Tags = [{ Key = "project", Value = var.name }]
        }
      }
    }
    Outputs = {
      ImageArn      = { Value = { Ref = "Image" } }
      LatestVersion = { Value = { "Fn::GetAtt" = ["Image", "LatestActiveImageVersion"] } }
    }
  })

  timeouts {
    create = "60m"
    update = "60m"
  }

  depends_on = [aws_iam_role_policy.build]
}

# The tools MicroVM's own role: runtime logs only. It calls no AWS API.
resource "aws_iam_role" "tools" {
  name_prefix        = "${var.name}-tools-"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy" "tools" {
  role = aws_iam_role.tools.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = ["${aws_cloudwatch_log_group.microvms.arn}", "${aws_cloudwatch_log_group.microvms.arn}:*"]
    }]
  })
}

# What each agent MicroVM needs to find and call the tools MicroVM: read the one tools item of the table and
# mint a token for MicroVMs of the tools image ("Security and permissions": the resource is the image ARN).
resource "aws_iam_role_policy" "execution_tools" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = ["dynamodb:GetItem"]
        Resource  = aws_dynamodb_table.users.arn
        Condition = { "ForAllValues:StringEquals" = { "dynamodb:LeadingKeys" = [local.tools_key] } }
      },
      { Effect = "Allow", Action = ["lambda:CreateMicrovmAuthToken"], Resource = [local.tools_arn, "${local.tools_arn}:*"] },
    ]
  })
}

# The broker runs, checks and replaces the tools MicroVM, as it does for the user MicroVMs.
resource "aws_iam_role_policy" "broker_tools" {
  role = aws_iam_role.broker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["lambda:RunMicrovm", "lambda:GetMicrovm", "lambda:TerminateMicrovm"]
        Resource = [local.tools_arn, "${local.tools_arn}:*"]
      },
      {
        Effect    = "Allow"
        Action    = "iam:PassRole"
        Resource  = aws_iam_role.tools.arn
        Condition = { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }
      },
    ]
  })
}
