# Kho dữ liệu của môi trường dev. State nằm trên bucket do bootstrap tạo, nên phải chạy bootstrap
# trước, rồi: terraform init -backend-config="bucket=<state_bucket ở output của bootstrap>"

terraform {
  required_version = ">= 1.10"

  backend "s3" {
    key          = "dev.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = var.project
      Environment = "dev"
      ManagedBy   = "terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
