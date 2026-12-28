terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  # State in S3, outside this module (scripts/state-bucket.sh creates the bucket and writes backend.hcl):
  # tofu init -backend-config=backend.hcl. use_lockfile is the S3 backend's native locking (no DynamoDB table).
  backend "s3" {
    use_lockfile = true
    encrypt      = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75" # exact build fixed by .terraform.lock.hcl
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project = var.name
    }
  }
}
