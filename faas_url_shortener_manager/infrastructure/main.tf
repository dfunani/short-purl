#
# Base setup values #
#

locals {
  tags = {
    Name        = local.project_name
    Environment = local.environment
  }

  lambda_environment_variables = {
    project     = local.project_name
    environment = local.environment
  }
}

#
# IAM Role for Lambda #
#

resource "aws_iam_role" "lambda_role" {
  name = "${local.project_name}-${local.environment}-lambda-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
      }
    ]
  })

  tags = local.tags
}

#
# IAM Policy for Lambda #
#

resource "aws_iam_policy" "lambda_policy" {
  name        = "${local.project_name}-${local.environment}-lambda-policy"
  description = "Policy for URL shortener Lambda function"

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
          "dynamodb:PutItem",
          "dynamodb:BatchGetItem",
          "dynamodb:BatchWriteItem"
        ]
        Resource = [
          aws_dynamodb_table.redirector.arn,
          "${aws_dynamodb_table.redirector.arn}/*",
        ]
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_policy_attachment" {
  role       = aws_iam_role.lambda_role.name
  policy_arn = aws_iam_policy.lambda_policy.arn
}

#
# AWS Lambda setup #
#

module "aws_lambda" {
  source  = "terraform-aws-modules/lambda/aws"
  version = "~> 7.0"

  function_name = "${local.project_name}-${local.environment}"
  description   = "URL shortener Lambda function"

  # Python-specific settings
  create_package = true
  package_type   = "Zip"
  runtime        = "python3.12"
  handler        = "lambda_function.lambda_handler"
  source_path    = "${path.module}/../lambda_function.py"

  # Environment and configuration
  environment_variables = local.lambda_environment_variables
  memory_size           = 512
  timeout               = 300

  # IAM
  create_role = false
  lambda_role = aws_iam_role.lambda_role.arn

  # Policies and monitoring
  attach_cloudwatch_logs_policy     = false # We handle this with our custom policy
  cloudwatch_logs_retention_in_days = 14

  publish = true

  # App deploys upload this zip with the CLI. Infra applies must not replace the code.
  ignore_source_code_hash = true

  tags = local.tags
}

resource "aws_dynamodb_table" "redirector" {
  name         = "url_redirects"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "domain"
  range_key    = "short_url"

  attribute {
    name = "domain"
    type = "S"
  }

  attribute {
    name = "short_url"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  tags = {
    Service = "url_redirector"
  }
}

resource "aws_dynamodb_table" "clicks" {
  name         = "url_clicks"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "id"
  range_key    = "timestamp"

  attribute {
    name = "id"
    type = "S"
  }

  attribute {
    name = "timestamp"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  tags = {
    Service = "url_redirector"
  }
}
