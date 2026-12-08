# Customer-care voice agent on AWS: ECS Fargate behind an ALB (WAF, TLS), keys in Secrets Manager,
# cases and handovers in DynamoDB, handovers on SQS for routing, logs/metrics/alarms in CloudWatch.
# Usage: see README.md in this folder.

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.80" }
  }
  # Remote state (recommended):
  # backend "s3" { bucket = "<state-bucket>" key = "care-agent/terraform.tfstate" region = "eu-central-1"
  #                dynamodb_table = "<lock-table>" encrypt = true }
}

provider "aws" {
  region = var.region
  default_tags { tags = { Project = var.name, ManagedBy = "terraform" } }
}

data "aws_availability_zones" "available" { state = "available" }
data "aws_caller_identity" "current" {}

locals {
  azs = slice(data.aws_availability_zones.available.names, 0, 2)
}
