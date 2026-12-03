variable "region" {
  type    = string
  default = "eu-central-1"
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

variable "create_github_oidc_provider" {
  description = "false if the AWS account already has the token.actions.githubusercontent.com OIDC provider"
  type        = bool
  default     = true
}
