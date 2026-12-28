# The page: 02-web in a private bucket, served only through CloudFront (origin access control).
# config.json is written here: where the broker is and how to sign in. Nothing in it is secret.

resource "aws_cloudfront_origin_access_control" "web" {
  name                              = "${var.name}-web"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

data "aws_cloudfront_cache_policy" "optimized" {
  name = "Managed-CachingOptimized"
}

resource "aws_cloudfront_response_headers_policy" "web" {
  name = "${var.name}-web"
  security_headers_config {
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = true
      override                   = true
    }
  }
}

# trivy:ignore:AVD-AWS-0010
# trivy:ignore:AVD-AWS-0011
resource "aws_cloudfront_distribution" "web" {
  # checkov:skip=CKV_AWS_68: no WAF: static files; the API is behind Cognito and throttled
  # checkov:skip=CKV2_AWS_47: no WAF
  # checkov:skip=CKV_AWS_86: no access-log bucket in this sample
  # checkov:skip=CKV_AWS_174: the default certificate cannot set a TLS floor
  # checkov:skip=CKV2_AWS_42: a custom certificate needs a domain name
  # checkov:skip=CKV_AWS_310: single origin
  # checkov:skip=CKV_AWS_374: no geo restriction
  enabled             = true
  is_ipv6_enabled     = true
  comment             = "${var.name} web"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"

  origin {
    origin_id                = "web"
    domain_name              = aws_s3_bucket.web.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.web.id
  }

  default_cache_behavior {
    target_origin_id           = "web"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.web.id
    compress                   = true
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}

resource "aws_s3_bucket_policy" "web" {
  bucket = aws_s3_bucket.web.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "CloudFrontOnly"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.web.arn}/*"
        Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.web.arn } }
      },
      {
        Sid       = "TlsOnly"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.web.arn, "${aws_s3_bucket.web.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })
  depends_on = [aws_s3_bucket_public_access_block.this]
}

locals {
  web_dir   = "${path.module}/../../02-web"
  web_files = var.publish_web ? toset([for f in ["index.html", "app.js", "style.css"] : f]) : toset([])
  web_types = { html = "text/html; charset=utf-8", js = "text/javascript; charset=utf-8", css = "text/css; charset=utf-8" }
}

resource "aws_s3_object" "web" {
  for_each      = local.web_files
  bucket        = aws_s3_bucket.web.id
  key           = each.value
  source        = "${local.web_dir}/${each.value}"
  etag          = filemd5("${local.web_dir}/${each.value}")
  content_type  = local.web_types[reverse(split(".", each.value))[0]]
  cache_control = "no-cache"
}

resource "aws_s3_object" "config" {
  count         = var.publish_web ? 1 : 0
  bucket        = aws_s3_bucket.web.id
  key           = "config.json"
  content_type  = "application/json"
  cache_control = "no-store"
  content = jsonencode({
    invocationsPath = "/invocations"
    broker          = { url = "${aws_apigatewayv2_stage.default.invoke_url}session" }
    auth = {
      enabled        = true
      issuer         = "https://${aws_cognito_user_pool.this.endpoint}"
      clientId       = aws_cognito_user_pool_client.web.id
      scope          = "openid email"
      logoutEndpoint = "https://${aws_cognito_user_pool_domain.this.domain}.auth.${var.region}.amazoncognito.com/logout"
    }
  })
}
