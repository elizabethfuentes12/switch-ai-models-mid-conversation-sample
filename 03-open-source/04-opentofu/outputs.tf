output "url" {
  description = "HTTPS base URL (the password is in the auth secret, see the README)."
  value       = "https://${aws_cloudfront_distribution.this.domain_name}"
}

output "repository_url" {
  value     = aws_ecr_repository.this.repository_url
  sensitive = true # contains the account id
}

output "cluster" {
  value = aws_ecs_cluster.this.name
}

output "service" {
  value = aws_ecs_service.this.name
}

output "auth_secret" {
  value = aws_secretsmanager_secret.auth.name
}

output "source_bucket" {
  description = "Bucket scripts/deploy.sh uploads the build sources to."
  value       = aws_s3_bucket.source.id
  sensitive   = true # contains the account id
}
