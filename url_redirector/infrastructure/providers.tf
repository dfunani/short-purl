terraform {
  backend "s3" {
    # The region we want to use for the backend state
    # If we're using the Infrastructure AWS account, eu-west-1 is the static value
    region = "eu-west-1"
    # The S3 bucket name with identifier placeholder
    bucket = "rc-tf-backend-s3-<project-id>"
    # The statefile name - should remain consistent across projects
    key = "redirector/<environment-id>/terraform.tfstate"

    # The profile name - should remain consistent across projects
    # This should always refer to the Infrastructure AWS account as pulled in from 1Password
    profile = "infra"
    encrypt = "true"
    # The DynamoDB table name with identifier placeholder
    dynamodb_table = "rc-tf-backend-dynamodb-<project-id>"
    # The IAM Role ARN with identifier placeholder
    # This should always refer to a role in the Infrastructure account (#717512642696)
    assume_role = {
      role_arn = "arn:aws:iam::717512642696:role/rc-tf-backend-role-<project-id>"
    }
  }
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.25.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.0"
    }
  }
}

# Default AWS provider for most resources
provider "aws" {
  region = "eu-west-1"
}

# Aliased provider for CloudFront (must be in us-east-1)
provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"
}

data "aws_region" "current" {}

data "aws_caller_identity" "this" {}
