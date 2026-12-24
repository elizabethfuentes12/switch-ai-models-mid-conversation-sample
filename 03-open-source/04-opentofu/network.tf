# Minimum networking. Two Availability Zones (use1-az1, use1-az2: CloudFront VPC origins do not
# support use1-az3).
#   private subnets: the internal ALB and the ENI CloudFront creates for the VPC origin. No route
#                    to the internet.
#   public subnets:  the Fargate task, with a public IP only so it can reach OpenAI, Anthropic,
#                    Bedrock and ECR without a NAT gateway. Its security group admits nobody from
#                    the internet: the only ingress is the ALB on port 8080.
# https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html

locals {
  zone_ids = ["use1-az1", "use1-az2"]
}

# trivy:ignore:AVD-AWS-0178
resource "aws_vpc" "this" {
  # checkov:skip=CKV2_AWS_11: one task and no NAT; flow logs cost per GB and nothing here reads them. CloudFront and ECS logs cover the paths
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.name }
}

# The default security group admits and sends nothing.
resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this.id
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = var.name }
}

resource "aws_subnet" "public" {
  count                = 2
  vpc_id               = aws_vpc.this.id
  availability_zone_id = local.zone_ids[count.index]
  cidr_block           = cidrsubnet(aws_vpc.this.cidr_block, 8, count.index)
  tags                 = { Name = "${var.name}-public-${count.index}" }
}

resource "aws_subnet" "private" {
  count                = 2
  vpc_id               = aws_vpc.this.id
  availability_zone_id = local.zone_ids[count.index]
  cidr_block           = cidrsubnet(aws_vpc.this.cidr_block, 8, count.index + 10)
  tags                 = { Name = "${var.name}-private-${count.index}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.this.id
  }
  tags = { Name = "${var.name}-public" }
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# The private subnets keep the VPC's main route table: local routes only.
resource "aws_route_table" "private" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.name}-private" }
}

resource "aws_route_table_association" "private" {
  count          = 2
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private.id
}

data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

resource "aws_security_group" "alb" {
  name        = "${var.name}-alb"
  description = "Internal ALB: CloudFront VPC origin in, the task out"
  vpc_id      = aws_vpc.this.id
}

resource "aws_vpc_security_group_ingress_rule" "alb_from_cloudfront" {
  # checkov:skip=CKV_AWS_260: this is the CloudFront origin-facing prefix list, not 0.0.0.0/0; the ALB has only private addresses
  security_group_id = aws_security_group.alb.id
  description       = "CloudFront origin-facing prefix list"
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront.id
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_egress_rule" "alb_to_task" {
  security_group_id            = aws_security_group.alb.id
  description                  = "The proxy container"
  referenced_security_group_id = aws_security_group.task.id
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
}

resource "aws_security_group" "task" {
  name        = "${var.name}-task"
  description = "Fargate task: the ALB in, HTTPS out"
  vpc_id      = aws_vpc.this.id
}

resource "aws_vpc_security_group_ingress_rule" "task_from_alb" {
  security_group_id            = aws_security_group.task.id
  description                  = "ALB to the proxy container"
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
}

# egress only, port 443 only: OpenAI, Anthropic and Bedrock have no fixed addresses
# trivy:ignore:AVD-AWS-0104
resource "aws_vpc_security_group_egress_rule" "task_https" {
  security_group_id = aws_security_group.task.id
  description       = "OpenAI, Anthropic, Bedrock, ECR, Secrets Manager, CloudWatch, SSM"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}
