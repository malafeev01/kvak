# Landing page (kvak.me): a private S3 bucket served by CloudFront (Origin Access Control). The page itself is
# uploaded from the kvak-frontend repository; the server only writes stats/stats.json (deploy/publish_stats.sh),
# so the API stays closed to the internet and the page reads its stats from the same origin (no CORS).

locals {
  site_names = var.site_domain == "" ? [] : [var.site_domain, "www.${var.site_domain}"]
  # the domain is attached to CloudFront only after the certificate can be validated (registrar -> our name servers)
  site_live = var.site_domain != "" && var.site_dns_ready
}

resource "aws_s3_bucket" "site" {
  bucket        = "${var.name}-site-${local.account_id}-${var.region}"
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "site" {
  bucket                  = aws_s3_bucket.site.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "site" {
  bucket = aws_s3_bucket.site.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_cloudfront_origin_access_control" "site" {
  name                              = "${var.name}-site"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

data "aws_cloudfront_cache_policy" "optimized" {
  name = "Managed-CachingOptimized" # honours the objects' Cache-Control (stats.json: max-age=60)
}

data "aws_cloudfront_response_headers_policy" "security" {
  name = "Managed-SecurityHeadersPolicy"
}

resource "aws_cloudfront_distribution" "site" {
  enabled             = true
  is_ipv6_enabled     = true
  comment             = "${var.name} landing page"
  default_root_object = "index.html"
  price_class         = "PriceClass_100" # North America + Europe (Cyprus included)
  aliases             = local.site_live ? local.site_names : []

  origin {
    origin_id                = "site"
    domain_name              = aws_s3_bucket.site.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.site.id
  }

  # tracked vacancy links (clicks.tf)
  origin {
    origin_id                = "redirect"
    domain_name              = replace(replace(aws_lambda_function_url.redirect.function_url, "https://", ""), "/", "")
    origin_access_control_id = aws_cloudfront_origin_access_control.redirect.id

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  ordered_cache_behavior {
    path_pattern             = "/j/*"
    target_origin_id         = "redirect"
    viewer_protocol_policy   = "redirect-to-https"
    allowed_methods          = ["GET", "HEAD"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.all_but_host.id
  }

  default_cache_behavior {
    target_origin_id           = "site"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  # a missing page: S3 answers 403 (CloudFront may not list the bucket) or 404; show the frog page with a real 404
  dynamic "custom_error_response" {
    for_each = [403, 404]
    content {
      error_code            = custom_error_response.value
      response_code         = 404
      response_page_path    = "/404.html"
      error_caching_min_ttl = 60
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = !local.site_live
    acm_certificate_arn            = local.site_live ? aws_acm_certificate_validation.site[0].certificate_arn : null
    ssl_support_method             = local.site_live ? "sni-only" : null
    minimum_protocol_version       = local.site_live ? "TLSv1.2_2021" : "TLSv1"
  }
}

resource "aws_s3_bucket_policy" "site" {
  bucket = aws_s3_bucket.site.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "CloudFrontRead"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.site.arn}/*"
      Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.site.arn } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.site]
}

# deploy.sh copies every parameter under the prefix into /opt/kvak/.env, where publish_stats.sh finds it
resource "aws_ssm_parameter" "site_bucket" {
  name  = "${local.param_prefix}/SITE_BUCKET"
  type  = "String"
  value = aws_s3_bucket.site.id
}

# the server may write the stats file and nothing else in the site bucket
resource "aws_iam_role_policy" "instance_site_stats" {
  name = "kvak-site-stats"
  role = aws_iam_role.instance.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "s3:PutObject", Resource = "${aws_s3_bucket.site.arn}/stats/*" },
    ]
  })
}

# ------------------------------------------------------------------ domain: Route 53 zone, certificate, records
# Two steps: `terraform apply` creates the zone (output site_name_servers: put them at the registrar), then
# `terraform apply -var site_dns_ready=true` validates the certificate and attaches the domain to CloudFront.
resource "aws_route53_zone" "site" {
  count = var.site_domain == "" ? 0 : 1
  name  = var.site_domain
}

resource "aws_acm_certificate" "site" {
  count                     = var.site_domain == "" ? 0 : 1
  provider                  = aws.us_east_1
  domain_name               = var.site_domain
  subject_alternative_names = ["www.${var.site_domain}"]
  validation_method         = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "site_cert_validation" {
  for_each = var.site_domain == "" ? {} : {
    for o in aws_acm_certificate.site[0].domain_validation_options : o.domain_name => o
  }
  zone_id         = aws_route53_zone.site[0].zone_id
  name            = each.value.resource_record_name
  type            = each.value.resource_record_type
  records         = [each.value.resource_record_value]
  ttl             = 300
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "site" {
  count                   = local.site_live ? 1 : 0
  provider                = aws.us_east_1
  certificate_arn         = aws_acm_certificate.site[0].arn
  validation_record_fqdns = [for r in aws_route53_record.site_cert_validation : r.fqdn]
}

resource "aws_route53_record" "site" {
  for_each = { for pair in setproduct(local.site_names, ["A", "AAAA"]) : "${pair[0]} ${pair[1]}" => pair }
  zone_id  = aws_route53_zone.site[0].zone_id
  name     = each.value[0]
  type     = each.value[1]

  alias {
    name                   = aws_cloudfront_distribution.site.domain_name
    zone_id                = aws_cloudfront_distribution.site.hosted_zone_id
    evaluate_target_health = false
  }
}

# ------------------------------------------------------------------ GitHub Actions of kvak-frontend -> the site bucket
resource "aws_iam_role" "github_site_deploy" {
  name = "${var.name}-github-site-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = local.github_oidc_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        # only the main branch of the frontend repository (either subject format)
        StringLike = {
          "token.actions.githubusercontent.com:sub" = [
            "repo:${var.github_frontend_repo}:ref:refs/heads/main",
            "repo:${split("/", var.github_repo_with_ids)[0]}/${split("/", var.github_frontend_repo)[1]}@*:ref:refs/heads/main",
          ]
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "github_site_deploy" {
  name = "kvak-site-deploy"
  role = aws_iam_role.github_site_deploy.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.site.arn },
      # everything except stats/, which belongs to the server
      {
        Effect = "Allow"
        Action = ["s3:PutObject", "s3:DeleteObject"]
        # explicit list: an IAM "*" also matches "/", so "*.*" would cover stats/stats.json too
        Resource = concat(
          [for f in ["index.html", "styles.css", "app.js", "i18n.js", "config.js", "favicon.svg", "og.png", "privacy", "404.html"] :
          "${aws_s3_bucket.site.arn}/${f}"],
          ["${aws_s3_bucket.site.arn}/data/*"],
        )
      },
      { Effect = "Allow", Action = "cloudfront:CreateInvalidation", Resource = aws_cloudfront_distribution.site.arn },
    ]
  })
}
