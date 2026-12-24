terraform {
  required_version = ">= 1.11.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.75.0" # latest release on 2026-12-24 (registry.opentofu.org)
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project = "model-swap-oss"
    }
  }
}
