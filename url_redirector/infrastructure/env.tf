# Runs in the Infrastructure account for both UAT and Production state.
# Identity and DynamoDB account are locals. var.env is set by the CircleCI
# workflow (TF_VAR_env=uat|prod), not 1Password. Extra TF_VAR_* from
# setup_deploy are ignored.

locals {
  project_name    = "url-redirector"
  dynamodb_region = "eu-west-1"

  env_catalog = {
    uat = {
      dynamodb_account_id = "044370922281"
    }
    prod = {
      dynamodb_account_id = "072574577947"
    }
  }

  dynamodb_account_id = local.env_catalog[var.env].dynamodb_account_id

  tags = {
    ManagedBy = "terraform"
  }
}
