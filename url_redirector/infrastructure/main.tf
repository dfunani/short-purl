locals {
  # Common tags for all resources
  common_tags = merge(local.tags, {
    Environment = var.env
    Project     = local.project_name
  })

  # Resource naming
  name_prefix = "${local.project_name}-${var.env}"
}

#
# IAM Role for Lambda edge #
#
resource "aws_iam_role" "url_redirector_role" {
  provider = aws.us_east_1
  name     = "${local.name_prefix}-lambda-edge-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = [
            "lambda.amazonaws.com",
            "edgelambda.amazonaws.com"
          ]
        }
      }
    ]
  })

  tags = local.common_tags
}

#
# IAM policy for Lambda edge#
#
resource "aws_iam_role_policy" "url_redirector_policy" {
  provider = aws.us_east_1
  name     = "${local.name_prefix}-policy"
  role     = aws_iam_role.url_redirector_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "arn:aws:logs:*:*:*"
      },
      {
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:PutItem"
        ]
        Resource = [
          "arn:aws:dynamodb:${local.dynamodb_region}:${local.dynamodb_account_id}:table/url_redirects",
          "arn:aws:dynamodb:${local.dynamodb_region}:${local.dynamodb_account_id}:table/url_clicks"
        ]
      }
    ]
  })
}

#
# Data source for Lambda package #
#
data "archive_file" "url_redirector_zip" {
  type        = "zip"
  source_file = "${path.module}/../lambda_function_edge.py"
  output_path = "${path.module}/url_redirector_function.zip"
}

#
# AWS Lambda edge setup #
# (must be in us-east-1)
#
resource "aws_lambda_function" "url_redirector_function" {
  provider         = aws.us_east_1
  filename         = data.archive_file.url_redirector_zip.output_path
  function_name    = "${local.name_prefix}-function"
  role             = aws_iam_role.url_redirector_role.arn
  handler          = "lambda_function_edge.lambda_handler"
  runtime          = "python3.12"
  timeout          = 30
  memory_size      = 128
  source_code_hash = data.archive_file.url_redirector_zip.output_base64sha256
  publish          = true

  tags = local.common_tags
}

#
# CloudWatch Log Group #
#

resource "aws_cloudwatch_log_group" "url_redirector_logs" {
  provider          = aws.us_east_1
  name              = "/aws/lambda/${aws_lambda_function.url_redirector_function.function_name}"
  retention_in_days = var.env == "prod" ? 30 : 7

  tags = local.common_tags
}

#
# CloudFront Distribution #
#

resource "aws_cloudfront_distribution" "distribution" {
  provider = aws.us_east_1
  # aliases                         = var.cloudfront_aliases
  enabled             = true
  http_version        = "http2"
  is_ipv6_enabled     = true
  price_class         = "PriceClass_All"
  retain_on_delete    = false
  staging             = false
  tags                = local.common_tags
  wait_for_deployment = true

  default_cache_behavior {
    allowed_methods        = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cache_policy_id        = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
    cached_methods         = ["GET", "HEAD"]
    compress               = true
    default_ttl            = 0
    max_ttl                = 0
    min_ttl                = 0
    smooth_streaming       = false
    target_origin_id       = "url-redirector-origin"
    trusted_key_groups     = []
    trusted_signers        = []
    viewer_protocol_policy = "redirect-to-https"

    grpc_config {
      enabled = false
    }

    lambda_function_association {
      event_type   = "viewer-request"
      include_body = false
      lambda_arn   = "${aws_lambda_function.url_redirector_function.arn}:${aws_lambda_function.url_redirector_function.version}"
    }
  }

  origin {
    connection_attempts      = 3
    connection_timeout       = 10
    domain_name              = aws_s3_bucket.url_redirector_bucket.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.url_redirector_bucket.id
    origin_id                = "url-redirector-origin"
  }

  restrictions {
    geo_restriction {
      locations        = []
      restriction_type = "none"
    }
  }

  viewer_certificate {
    # acm_certificate_arn            = var.cloudfront_acm_certificate_arn
    cloudfront_default_certificate = true
    minimum_protocol_version       = "TLSv1.2_2021"
    ssl_support_method             = "sni-only"
  }
}

# 
# CloudWatch Alarms #
#

resource "aws_cloudwatch_metric_alarm" "url_redirector_errors" {
  provider            = aws.us_east_1
  alarm_name          = "${local.name_prefix}-errors"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "2"
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = "300"
  statistic           = "Sum"
  threshold           = "5"
  alarm_description   = "Lambda@Edge function errors"
  alarm_actions       = []

  dimensions = {
    FunctionName = aws_lambda_function.url_redirector_function.function_name
  }

  tags = local.common_tags
}

resource "aws_cloudwatch_metric_alarm" "url_redirector_duration" {
  provider            = aws.us_east_1
  alarm_name          = "${local.name_prefix}-duration"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "2"
  metric_name         = "Duration"
  namespace           = "AWS/Lambda"
  period              = "300"
  statistic           = "Average"
  threshold           = "25000" # 25 seconds
  alarm_description   = "Lambda@Edge function duration"
  alarm_actions       = []

  dimensions = {
    FunctionName = aws_lambda_function.url_redirector_function.function_name
  }

  tags = local.common_tags
}

# 
# S3 bucket for CloudFront origin #
#

resource "aws_s3_bucket" "url_redirector_bucket" {
  bucket = local.name_prefix

  tags = local.common_tags
}

resource "aws_s3_bucket_public_access_block" "url_redirector_bucket" {
  bucket                  = aws_s3_bucket.url_redirector_bucket.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# 
# CloudFront Origin Access Control #
#

resource "aws_cloudfront_origin_access_control" "url_redirector_bucket" {
  name                              = "${local.name_prefix}-origin-access-control"
  description                       = "Origin Access Control for S3 bucket"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# 
# S3 bucket policy for CloudFront access #
#

resource "aws_s3_bucket_policy" "url_redirector_bucket_policy" {
  bucket = aws_s3_bucket.url_redirector_bucket.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowCloudFrontAccess"
        Effect = "Allow"
        Principal = {
          Service = "cloudfront.amazonaws.com"
        }
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.url_redirector_bucket.arn}/*"
        Condition = {
          StringEquals = {
            "AWS:SourceArn" = aws_cloudfront_distribution.distribution.arn
          }
        }
      }
    ]
  })
}

