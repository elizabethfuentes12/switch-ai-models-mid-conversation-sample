# Image builds run in AWS CodeBuild, not on the laptop: the Ollama image is about 6 GB.
# scripts/deploy.sh zips the sources to the bucket below and starts one build; 03-open-source/buildspec.yml
# builds the four images on an ARM64 container (the same architecture as the Fargate task, so no
# emulation) and pushes them to the ECR repository.
# https://docs.aws.amazon.com/codebuild/latest/userguide/sample-docker.html
# https://docs.aws.amazon.com/codebuild/latest/userguide/build-env-ref-available.html (ARM images)

# trivy:ignore:AVD-AWS-0089
resource "aws_s3_bucket" "source" {
  # checkov:skip=CKV_AWS_18: access logging of a bucket that holds one build input zip adds nothing
  # checkov:skip=CKV_AWS_144: no cross-Region replication for a build input
  # checkov:skip=CKV2_AWS_61: the bucket holds one zip that deploy.sh overwrites; the objects are replaced
  # checkov:skip=CKV2_AWS_62: no event notifications needed
  bucket        = "${var.name}-source-${local.account}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "source" {
  bucket                  = aws_s3_bucket.source.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "source" {
  bucket = aws_s3_bucket.source.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "source" {
  bucket = aws_s3_bucket.source.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "source" {
  bucket = aws_s3_bucket.source.id
  rule {
    id     = "expire-old-sources"
    status = "Enabled"
    filter {}
    expiration {
      days = 7
    }
    noncurrent_version_expiration {
      noncurrent_days = 1
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_bucket_policy" "source_tls_only" {
  bucket = aws_s3_bucket.source.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.source.arn, "${aws_s3_bucket.source.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# trivy:ignore:AVD-AWS-0017
resource "aws_cloudwatch_log_group" "build" {
  # checkov:skip=CKV_AWS_158: AWS-managed encryption at rest; a customer-managed key adds cost
  name              = "/codebuild/${var.name}"
  retention_in_days = 365
}

data "aws_iam_policy_document" "codebuild_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["codebuild.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }
}

resource "aws_iam_role" "codebuild" {
  name               = "${var.name}-codebuild"
  assume_role_policy = data.aws_iam_policy_document.codebuild_assume.json
}

data "aws_iam_policy_document" "codebuild" {
  statement {
    sid       = "ReadSource"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.source.arn}/*"]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.build.arn}:*"]
  }
  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # this action does not support resource-level permissions
  }
  statement {
    sid = "EcrPushAndCheck"
    actions = [
      "ecr:BatchCheckLayerAvailability", "ecr:InitiateLayerUpload", "ecr:UploadLayerPart",
      "ecr:CompleteLayerUpload", "ecr:PutImage", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer",
      "ecr:DescribeImages",
    ]
    resources = [aws_ecr_repository.this.arn]
  }
}

resource "aws_iam_role_policy" "codebuild" {
  name   = "build-and-push"
  role   = aws_iam_role.codebuild.id
  policy = data.aws_iam_policy_document.codebuild.json
}

resource "aws_codebuild_project" "images" {
  # checkov:skip=CKV_AWS_147: AWS-managed key for the artifacts; there are none, the output is the ECR images
  name          = var.name
  description   = "Builds the four images of the open-source track (ARM64) and pushes them to ECR"
  service_role  = aws_iam_role.codebuild.arn
  build_timeout = 60

  source {
    type      = "S3"
    location  = "${aws_s3_bucket.source.id}/source.zip"
    buildspec = "03-open-source/buildspec.yml"
  }

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    type                        = "ARM_CONTAINER"
    compute_type                = "BUILD_GENERAL1_LARGE" # 8 vCPU, 16 GB: the Ollama layer is 2.5 GB of weights
    image                       = "aws/codebuild/amazonlinux-aarch64-standard:3.0"
    image_pull_credentials_type = "CODEBUILD"
    privileged_mode             = true # the Docker daemon, needed to build images
    environment_variable {
      name  = "REPOSITORY_URI"
      value = aws_ecr_repository.this.repository_url
    }
  }

  logs_config {
    cloudwatch_logs {
      group_name = aws_cloudwatch_log_group.build.name
    }
  }
}
