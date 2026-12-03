output "region" {
  value = var.region
}

output "instance_id" {
  value = aws_instance.app.id
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "bucket" {
  value = aws_s3_bucket.ops.id
}

output "github_deploy_role_arn" {
  value = aws_iam_role.github_deploy.arn
}

output "param_prefix" {
  value = local.param_prefix
}
