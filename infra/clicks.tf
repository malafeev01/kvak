# Click counting for vacancy links: kvak.me/j/<id>?u=<url>&s=<signature> -> CloudFront -> Lambda (checks the
# signature, adds a click to DynamoDB, redirects). The server copies the counters into Postgres every 5 minutes
# (deploy/sync_clicks.sh). The signing secret lives in SSM (/kvak/prod/LINK_SECRET, put there with the AWS CLI,
# like the other secrets), so it never enters the Terraform state.

resource "aws_dynamodb_table" "clicks" {
  name         = "${var.name}-clicks"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "day"
  range_key    = "vacancy_id"

  attribute {
    name = "day"
    type = "S"
  }
  attribute {
    name = "vacancy_id"
    type = "N"
  }
}

data "archive_file" "redirect" {
  type        = "zip"
  source_file = "${path.module}/lambda/redirect.py"
  output_path = "${path.module}/.build/redirect.zip"
}

resource "aws_iam_role" "redirect" {
  name = "${var.name}-redirect"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "redirect_logs" {
  role       = aws_iam_role.redirect.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "redirect" {
  name = "kvak-redirect"
  role = aws_iam_role.redirect.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "dynamodb:UpdateItem", Resource = aws_dynamodb_table.clicks.arn },
      {
        Effect   = "Allow"
        Action   = "ssm:GetParameter"
        Resource = "arn:aws:ssm:${var.region}:${local.account_id}:parameter${local.param_prefix}/LINK_SECRET"
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "redirect" {
  name              = "/aws/lambda/${var.name}-redirect"
  retention_in_days = 14
}

resource "aws_lambda_function" "redirect" {
  function_name    = "${var.name}-redirect"
  role             = aws_iam_role.redirect.arn
  runtime          = "python3.12"
  handler          = "redirect.handler"
  filename         = data.archive_file.redirect.output_path
  source_code_hash = data.archive_file.redirect.output_base64sha256
  memory_size      = 128
  timeout          = 5

  environment {
    variables = {
      CLICKS_TABLE      = aws_dynamodb_table.clicks.name
      LINK_SECRET_PARAM = "${local.param_prefix}/LINK_SECRET"
      SITE_URL          = "https://${var.site_domain}" # not the distribution: it already depends on this function
    }
  }

  depends_on = [aws_cloudwatch_log_group.redirect]
}

# only CloudFront may call the function (Origin Access Control signs the requests)
resource "aws_lambda_function_url" "redirect" {
  function_name      = aws_lambda_function.redirect.function_name
  authorization_type = "AWS_IAM"
}

resource "aws_cloudfront_origin_access_control" "redirect" {
  name                              = "${var.name}-redirect"
  origin_access_control_origin_type = "lambda"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_lambda_permission" "redirect_url" {
  statement_id           = "cloudfront-url"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.redirect.function_name
  principal              = "cloudfront.amazonaws.com"
  source_arn             = aws_cloudfront_distribution.site.arn
  function_url_auth_type = "AWS_IAM"
}

resource "aws_lambda_permission" "redirect_invoke" {
  statement_id  = "cloudfront-invoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.redirect.function_name
  principal     = "cloudfront.amazonaws.com"
  source_arn    = aws_cloudfront_distribution.site.arn
}

data "aws_cloudfront_cache_policy" "disabled" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "all_but_host" {
  name = "Managed-AllViewerExceptHostHeader" # query string + User-Agent reach the function; Host must not
}

# the server copies the counters into Postgres
resource "aws_iam_role_policy" "instance_clicks" {
  name = "kvak-clicks-read"
  role = aws_iam_role.instance.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "dynamodb:Query", Resource = aws_dynamodb_table.clicks.arn }]
  })
}

resource "aws_ssm_parameter" "clicks_table" {
  name  = "${local.param_prefix}/CLICKS_TABLE"
  type  = "String"
  value = aws_dynamodb_table.clicks.name
}
