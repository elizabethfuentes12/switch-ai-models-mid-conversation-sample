# The page: 02-web in a private bucket, served only through CloudFront (origin access control).
# config.json is written here: where the broker is and how to sign in. Nothing in it is secret.
#
# The agent calls go through the same distribution: /mvm/<microvm-id>/<path> is sent to
# https://<microvm-id>.lambda-microvm.<region>.on.aws/<path> by a CloudFront Function (updateRequestOrigin).
# Same origin means the browser sends no CORS preflight. A preflight cannot carry X-aws-proxy-auth, and the
# MicroVM endpoint rejects it ("preflight requests would reach the origin and be rejected without an access
# token", AWS Compute blog, custom domains for Lambda MicroVMs). The function only reaches MicroVM endpoints
# of this region; each one still checks its own X-aws-proxy-auth token.

resource "aws_cloudfront_origin_access_control" "web" {
  name                              = "${var.name}-web"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

data "aws_cloudfront_cache_policy" "optimized" {
  name = "Managed-CachingOptimized"
}

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

# Every viewer header (X-aws-proxy-auth, Content-Type, Accept) reaches the MicroVM; Host is set from the origin.
data "aws_cloudfront_origin_request_policy" "all_but_host" {
  name = "Managed-AllViewerExceptHostHeader"
}

resource "aws_cloudfront_function" "microvm" {
  name    = "${var.name}-microvm"
  runtime = "cloudfront-js-2.0"
  comment = "Route /mvm/<id>/<path> to that MicroVM endpoint"
  publish = true
  code    = <<-JS
    import cf from 'cloudfront';
    function handler(event) {
      var request = event.request;
      var m = request.uri.match(/^\/mvm\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(\/.*)$/);
      if (!m) return { statusCode: 404, statusDescription: 'Not Found' };
      cf.updateRequestOrigin({ domainName: m[1] + '.lambda-microvm.${var.region}.on.aws' });
      request.uri = m[2];
      return request;
    }
  JS
}

# The page's CSP as an HTTP header, plus frame-ancestors, which a <meta> CSP cannot carry. The value is the
# <meta> of 02-web/index.html and compare.html: the browser enforces both, so the two must allow the same
# hosts (the broker and the MicroVM endpoints under *.amazonaws.com and *.on.aws are reached as 'self' through
# /mvm/*; Cognito under *.amazoncognito.com and cognito-idp.<region>.amazonaws.com). Change both together.
# https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors
# https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/understanding-response-headers-policies.html
locals {
  page_csp = join("; ", [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "connect-src 'self' https://*.amazonaws.com https://*.amazoncognito.com",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
  ])
}

resource "aws_cloudfront_response_headers_policy" "web" {
  name = "${var.name}-web"
  security_headers_config {
    content_security_policy {
      content_security_policy = local.page_csp
      override                = true
    }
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
  # checkov:skip=CKV_AWS_310: no origin group; the MicroVM origin is per user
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

  # Placeholder host: the function replaces it with the caller's MicroVM endpoint on every request.
  origin {
    origin_id   = "microvm"
    domain_name = "lambda-microvm.${var.region}.on.aws"
    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
      # Seconds between response packets; the agent sends an SSE ping every 15 s during a long turn.
      origin_read_timeout = 60
    }
  }

  ordered_cache_behavior {
    path_pattern             = "/mvm/*"
    target_origin_id         = "microvm"
    viewer_protocol_policy   = "https-only"
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.all_but_host.id
    compress                 = false
    # The same headers on the agent's answers (JSON and server-sent events) as on the page.
    response_headers_policy_id = aws_cloudfront_response_headers_policy.web.id
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.microvm.arn
    }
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
  web_files = var.publish_web ? toset([for f in ["index.html", "client.js", "app.js", "compare.html", "compare.js", "style.css"] : f]) : toset([])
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
    # proxyPath: the page calls <proxyPath>/<microvm-id>/invocations on this same origin (see the top of the file).
    broker = { url = "${aws_apigatewayv2_stage.default.invoke_url}session", proxyPath = "/mvm" }
    auth = {
      enabled        = true
      issuer         = "https://${aws_cognito_user_pool.this.endpoint}"
      clientId       = aws_cognito_user_pool_client.web.id
      scope          = "openid email"
      logoutEndpoint = "https://${aws_cognito_user_pool_domain.this.domain}.auth.${var.region}.amazoncognito.com/logout"
    }
  })
}
