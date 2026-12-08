# Inputs Terraform still reads after GPS-16172 lookups.
# Extra TF_VAR_* from setup_deploy are ignored.

# Discriminator for UAT vs Production state in the Infrastructure account.
# Set by CircleCI set_redirector_env (TF_VAR_env), not 1Password.

variable "env" {
  type        = string
  description = "uat or prod. Cannot be derived from caller identity (both are Infrastructure)."
}
