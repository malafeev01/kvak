variable "region" {
  type    = string
  default = "eu-north-1"
}

variable "name" {
  type    = string
  default = "kvak"
}

variable "instance_type" {
  type    = string
  default = "t3.small"
}

variable "root_volume_gb" {
  type    = number
  default = 20
}

variable "github_repo" {
  description = "owner/name of the GitHub repository that is allowed to deploy (only its main branch)"
  type        = string
  default     = "malafeev01/kvak"
}

variable "github_repo_with_ids" {
  description = "the same repository in the newer OIDC subject format with immutable ids: owner@id/name@id"
  type        = string
  default     = "malafeev01@4310451/kvak@1480517237"
}

variable "create_github_oidc_provider" {
  description = "false if the AWS account already has the token.actions.githubusercontent.com OIDC provider"
  type        = bool
  default     = true
}
