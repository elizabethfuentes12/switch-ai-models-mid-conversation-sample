# The MicroVM image. Every new build zip (image_tag) is a new image version; MicroVMs already running keep
# their version until they end.

resource "aws_cloudwatch_log_group" "microvms" {
  # checkov:skip=CKV_AWS_158: AWS-managed encryption is enough for these logs
  # checkov:skip=CKV_AWS_338: one month is enough for a sample
  name              = local.log_group
  retention_in_days = 30
}

# AWS::Lambda::MicrovmImage through a CloudFormation stack that OpenTofu manages. Why not a provider
# resource: hashicorp/aws 6.75.0's aws_lambdamicrovms_image has no hooks, memory or logging (#49821), and
# hashicorp/awscc 1.112.0's awscc_lambda_microvm_image drops an empty additional_os_capabilities while the
# type schema requires the key, so the only value it can send is ["ALL"] (every Linux capability). This
# image needs none, and CloudFormation passes the empty list as is. The docs: MicroVMs run with a standard
# set of capabilities and additionalOsCapabilities only elevates them, "the only supported value is [ALL]"
# (https://docs.aws.amazon.com/lambda/latest/dg/microvms-images.html, "Operating system capabilities"; CloudFormation page
# https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-lambda-microvmimage.html).
# [] is the least-privilege reading; CloudFormation accepted it (the 2026-12-27 build ran). If a future
# service version rejects [], use ["ALL"] and say so in the README.
resource "aws_cloudformation_stack" "image" {
  name = "${var.name}-image"
  template_body = jsonencode({
    AWSTemplateFormatVersion = "2010-09-09"
    Resources = {
      Image = {
        Type = "AWS::Lambda::MicrovmImage"
        Properties = {
          Name                     = var.name
          Description              = "model-swap agent + Ollama, ${var.pack} pack, build ${var.image_tag}"
          BaseImageArn             = "arn:${local.partition}:lambda:${var.region}:aws:microvm-image:al2023-1"
          BaseImageVersion         = "4"
          BuildRoleArn             = aws_iam_role.build.arn
          AdditionalOsCapabilities = []
          CpuConfigurations        = [{ Architecture = "ARM_64" }]
          EgressNetworkConnectors  = ["${local.connector}:INTERNET_EGRESS"]
          CodeArtifact             = { Uri = "s3://${aws_s3_bucket.artifacts.id}/${aws_s3_object.image.key}" }
          Resources                = [{ MinimumMemoryInMiB = var.memory_mib }]
          Logging                  = { CloudWatch = { LogGroup = aws_cloudwatch_log_group.microvms.name } }
          EnvironmentVariables = [
            { Key = "PROVIDER_KEYS_SECRET", Value = aws_secretsmanager_secret.provider_keys.arn },
            { Key = "AWS_DEFAULT_REGION", Value = var.region },
            # Every tool comes from the shared tools MicroVM (tools.tf), none from the pack (microvm/main.py).
            { Key = "TOOLS_TABLE", Value = aws_dynamodb_table.users.name },
            { Key = "TOOLS_KEY", Value = local.tools_key },
            { Key = "AGENT_PACK_TOOLS", Value = "off" },
            { Key = "AGENT_MCP_CONFIG", Value = "/app/microvm/mcp.json" },
          ]
          Hooks = {
            Port = 9000
            # Ready timeout 1 to 3600 s (https://docs.aws.amazon.com/lambda/latest/dg/microvms-images.html, hooks
            # table). 600 s ends a broken hook before CloudFormation's own wait (about 20 minutes seen), so the
            # failure is the image's, not a rollback that cannot delete an image that is still building.
            MicrovmImageHooks = {
              Ready    = "ENABLED", ReadyTimeoutInSeconds = 600
              Validate = "ENABLED", ValidateTimeoutInSeconds = 600
            }
            MicrovmHooks = {
              Run       = "ENABLED", RunTimeoutInSeconds = 30
              Resume    = "ENABLED", ResumeTimeoutInSeconds = 30
              Suspend   = "ENABLED", SuspendTimeoutInSeconds = 30
              Terminate = "ENABLED", TerminateTimeoutInSeconds = 30
            }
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
    create = "90m"
    update = "90m"
  }

  depends_on = [aws_iam_role_policy.build]
}
