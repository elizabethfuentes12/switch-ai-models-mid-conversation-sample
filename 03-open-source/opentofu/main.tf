# Lambda MicroVMs deployment of the open-source track: one MicroVM per user, started by a broker.
#
#   browser --(Cognito sign-in, code + PKCE)--> Cognito managed login
#   browser --POST /session, Bearer access token--> API Gateway HTTP API (JWT authorizer) --> broker Lambda
#   broker  --run / get MicroVM, auth token (port 8080, 30 min)--> Lambda MicroVMs
#   browser --POST /mvm/<id>/invocations, X-aws-proxy-auth--> CloudFront (same origin as the page)
#           --CloudFront Function--> https://<id>.lambda-microvm.<region>.on.aws (FastAPI on 8080, SSE)
#   page    <-- CloudFront + private S3 (02-web)
#
# Docs: Lambda MicroVMs developer guide (getting started, images, launching, security, best practices).

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  account   = data.aws_caller_identity.current.account_id
  partition = data.aws_partition.current.partition
  # The image ARN is known before the image exists, so IAM policies need not wait for the build.
  image_arn  = "arn:${local.partition}:lambda:${var.region}:${local.account}:microvm-image:${var.name}"
  tools_name = "${var.name}-tools"
  tools_arn  = "arn:${local.partition}:lambda:${var.region}:${local.account}:microvm-image:${local.tools_name}"
  tools_key  = "#tools" # its item in the users table; a Cognito sub never has a #
  log_group  = "/aws/lambda-microvms/${var.name}"
  connector  = "arn:${local.partition}:lambda:${var.region}:aws:network-connector:aws-network-connector"
  web_url    = "https://${aws_cloudfront_distribution.web.domain_name}"
  # A hash, not the account id, keeps the Cognito domain prefix unique per account without printing it.
  suffix = substr(sha256(local.account), 0, 8)
}
