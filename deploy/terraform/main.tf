# Everything on AWS that costs money, for a test of some hours. See docs/guides/aws.md.
# Nothing here is protected against deletion on purpose: "removed again with one command".

terraform {
  required_version = "~> 1.17"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.75.0" # published 2026-12-03
    }
  }
  # Its name comes from outside: terraform init -backend-config="bucket=..."
  backend "s3" {
    key          = "llm-gateway.tfstate"
    region       = "eu-central-1"
    use_lockfile = true
  }
}

provider "aws" {
  region = "eu-central-1"
  default_tags {
    # deploy/aws/remove.sh looks for this tag.
    tags = { Project = "llm-gateway" }
  }
}

variable "database_standby" {
  description = "A second Postgres in another zone that takes over. Without it, a failover cannot be tested."
  type        = bool
  default     = true
}

data "aws_caller_identity" "current" {}

locals {
  name  = "llm-gateway"
  zones = ["eu-central-1a", "eu-central-1b"] # a cluster, a load balancer and a standby need two

  # deploy/aws/bootstrap.sh makes this: the most that any role made here can ever do.
  boundary = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/github-llm-gateway-boundary"
}
