# Two private buckets: the MicroVM build context (read by the build role) and the web page (read by CloudFront).

resource "aws_s3_bucket" "artifacts" {
  # checkov:skip=CKV_AWS_18: no access logging in this sample
  # checkov:skip=CKV_AWS_144: no cross-region replication for build inputs
  # checkov:skip=CKV_AWS_145: SSE-S3 is enough for a build zip with no secret
  # checkov:skip=CKV2_AWS_62: no event notifications needed
  bucket_prefix = "${var.name}-artifacts-"
  force_destroy = true
}

resource "aws_s3_bucket" "web" {
  # checkov:skip=CKV_AWS_18: no access logging in this sample
  # checkov:skip=CKV_AWS_144: no cross-region replication for a static page
  # checkov:skip=CKV_AWS_145: SSE-S3 is enough for public page files
  # checkov:skip=CKV2_AWS_62: no event notifications needed
  bucket_prefix = "${var.name}-web-"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "this" {
  for_each                = { artifacts = aws_s3_bucket.artifacts.id, web = aws_s3_bucket.web.id }
  bucket                  = each.value
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "this" {
  for_each = { artifacts = aws_s3_bucket.artifacts.id, web = aws_s3_bucket.web.id }
  bucket   = each.value
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  for_each = { artifacts = aws_s3_bucket.artifacts.id, web = aws_s3_bucket.web.id }
  bucket   = each.value
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    id     = "old-build-zips"
    status = "Enabled"
    filter {}
    expiration {
      days = 30
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_bucket_policy" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "TlsOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.artifacts.arn, "${aws_s3_bucket.artifacts.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.this]
}

resource "aws_s3_object" "image" {
  bucket = aws_s3_bucket.artifacts.id
  key    = "image-${var.image_tag}.zip"
  source = var.image_zip
  etag   = filemd5(var.image_zip)
}
