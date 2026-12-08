output "lambda_edge_function_name" {
  description = "Name of the Lambda@Edge function"
  value       = aws_lambda_function.url_redirector_function.function_name
}

output "lambda_edge_function_arn" {
  description = "ARN of the Lambda@Edge function"
  value       = aws_lambda_function.url_redirector_function.arn
}

output "lambda_edge_role_arn" {
  description = "ARN of the Lambda@Edge IAM role"
  value       = aws_iam_role.url_redirector_role.arn
}

output "cloudwatch_log_group_name" {
  description = "Name of the CloudWatch log group for Lambda@Edge"
  value       = aws_cloudwatch_log_group.url_redirector_logs.name
}

output "cloudfront_distribution_id" {
  description = "ID of the CloudFront distribution"
  value       = aws_cloudfront_distribution.distribution.id
}

output "cloudfront_distribution_domain_name" {
  description = "Domain name of the CloudFront distribution"
  value       = aws_cloudfront_distribution.distribution.domain_name
}

output "cloudfront_distribution_arn" {
  description = "ARN of the CloudFront distribution"
  value       = aws_cloudfront_distribution.distribution.arn
}

output "environment" {
  description = "Current environment"
  value       = var.env
}

output "project_name" {
  description = "Project name"
  value       = local.project_name
}

output "s3_bucket_name" {
  description = "Name of the S3 origin bucket"
  value       = aws_s3_bucket.url_redirector_bucket.bucket
}

output "s3_bucket_arn" {
  description = "ARN of the S3 origin bucket"
  value       = aws_s3_bucket.url_redirector_bucket.arn
}

output "s3_bucket_domain_name" {
  description = "Domain name of the S3 origin bucket"
  value       = aws_s3_bucket.url_redirector_bucket.bucket_regional_domain_name
}

output "cloudfront_origin_access_control_id" {
  description = "ID of the CloudFront Origin Access Control"
  value       = aws_cloudfront_origin_access_control.url_redirector_bucket.id
}

