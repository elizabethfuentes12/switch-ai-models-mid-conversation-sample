# HTTPS with no custom domain: the *.cloudfront.net certificate. CloudFront reaches the internal
# ALB through a VPC origin. Nothing is cached; every header (Authorization too) goes to the origin.
# https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "all_viewer" {
  name = "Managed-AllViewerExceptHostHeader"
}

resource "aws_cloudfront_vpc_origin" "this" {
  vpc_origin_endpoint_config {
    name                   = var.name
    arn                    = aws_lb.this.arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = "http-only"

    origin_ssl_protocols {
      quantity = 1
      items    = ["TLSv1.2"]
    }
  }
}

# no WAF: the password is 40 random characters behind bcrypt, and WAF adds a monthly fee
# trivy:ignore:AVD-AWS-0011
# trivy:ignore:AVD-AWS-0010
resource "aws_cloudfront_distribution" "this" {
  # checkov:skip=CKV_AWS_68: no WAF
  # checkov:skip=CKV2_AWS_47: no WAF
  # checkov:skip=CKV_AWS_86: no access-log bucket in this sample
  # checkov:skip=CKV_AWS_174: the default certificate cannot set a TLS floor
  # checkov:skip=CKV2_AWS_42: a custom certificate needs a domain name
  # checkov:skip=CKV_AWS_310: single origin, no failover target exists
  # checkov:skip=CKV_AWS_374: no geo restriction needed, the password is the control
  # checkov:skip=CKV2_AWS_32: no response headers policy: JSON API and one static page
  enabled             = true
  is_ipv6_enabled     = true
  comment             = var.name
  default_root_object = "index.html"
  price_class         = "PriceClass_100"

  origin {
    origin_id   = "alb"
    domain_name = aws_lb.this.dns_name

    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.this.id
      origin_read_timeout      = 60 # SSE keep-alive comments every 15 s keep the stream open
      origin_keepalive_timeout = 60
    }
  }

  default_cache_behavior {
    target_origin_id         = "alb"
    viewer_protocol_policy   = "redirect-to-https"
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.all_viewer.id
    compress                 = false # do not buffer server-sent events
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
