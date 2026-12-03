terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.80"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.4"
    }
  }
  # State is kept locally in infra/terraform.tfstate (git-ignored). It holds no secrets: passwords and the
  # bot token live in SSM Parameter Store and are put there with the AWS CLI, not with Terraform.
  # Back it up, or move it to an S3 backend if more than one machine will run terraform.
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project = var.name
      Env     = "prod"
    }
  }
}

# CloudFront reads certificates only from us-east-1
provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"
  default_tags {
    tags = {
      Project = var.name
      Env     = "prod"
    }
  }
}
