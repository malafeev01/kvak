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

output "site_bucket" {
  value = aws_s3_bucket.site.id
}

output "site_distribution_id" {
  value = aws_cloudfront_distribution.site.id
}

output "site_url" {
  value = local.site_live ? "https://${var.site_domain}" : "https://${aws_cloudfront_distribution.site.domain_name}"
}

output "site_cloudfront_url" {
  value = "https://${aws_cloudfront_distribution.site.domain_name}"
}

output "site_name_servers" {
  description = "put these at the domain registrar, then apply with -var site_dns_ready=true"
  value       = var.site_domain == "" ? [] : aws_route53_zone.site[0].name_servers
}

output "github_site_deploy_role_arn" {
  value = aws_iam_role.github_site_deploy.arn
}
