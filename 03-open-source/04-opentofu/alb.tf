# Internal ALB in the private subnets. Only CloudFront's VPC origin can reach it. The hop
# CloudFront to ALB is HTTP inside AWS's private connection (a certificate needs a domain name).
# it is internal
# trivy:ignore:AVD-AWS-0053
resource "aws_lb" "this" {
  # checkov:skip=CKV2_AWS_20: HTTP only on the private hop CloudFront to ALB; viewers are redirected to HTTPS by CloudFront
  # checkov:skip=CKV_AWS_150: deletion protection off so the sample can be destroyed
  # checkov:skip=CKV_AWS_91: no access-log bucket in this sample
  # checkov:skip=CKV2_AWS_28: no WAF on the internal ALB; the only path in is CloudFront
  name                       = var.name
  internal                   = true
  load_balancer_type         = "application"
  subnets                    = aws_subnet.private[*].id
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
  idle_timeout               = 120
}

resource "aws_lb_target_group" "this" {
  # checkov:skip=CKV_AWS_378: HTTP on the private hop to the proxy container
  name                 = var.name
  port                 = 8080
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = aws_vpc.this.id
  deregistration_delay = 30

  health_check {
    path    = "/ping"
    matcher = "200"
  }
}

# HTTP between CloudFront and the internal ALB; a certificate needs a domain name
# trivy:ignore:AVD-AWS-0054
resource "aws_lb_listener" "http" {
  # checkov:skip=CKV_AWS_2: see above
  # checkov:skip=CKV_AWS_103: see above
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "HTTP" # checkov:skip=CKV_AWS_2: see above

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this.arn
  }
}
