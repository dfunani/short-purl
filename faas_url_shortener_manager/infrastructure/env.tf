# Replaces url_shortener_kv. UAT and Production are different AWS accounts,
# so environment comes from caller identity. Extra TF_VAR_* from setup_deploy
# are ignored. There is no Development workflow for this root.

locals {
  project_name = "url_shortener"
  account_id   = data.aws_caller_identity.this.account_id

  env_catalog = {
    "044370922281" = {
      environment = "uat"
    }
    "072574577947" = {
      environment = "production"
    }
  }

  environment = local.env_catalog[local.account_id].environment
}
