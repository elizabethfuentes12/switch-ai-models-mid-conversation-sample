# One repository for the four images. Tags are immutable; scan on push is on.
# trivy:ignore:AVD-AWS-0033
resource "aws_ecr_repository" "this" {
  # checkov:skip=CKV_AWS_136: AWS-managed key
  name                 = var.name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = true # a sample: destroy removes the images too

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256" # AWS-managed key is enough for images of public software
  }
}
