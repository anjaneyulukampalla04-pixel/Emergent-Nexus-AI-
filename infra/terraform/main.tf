# Phase 4 Terraform IaC Template (AWS Reference Architecture)
# Provisions VPC/Networking hooks, PostgreSQL RDS, ElastiCache Redis, and S3 deliverables bucket.

terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

resource "aws_s3_bucket" "deliverables_archive" {
  bucket = "${var.project_prefix}-${var.environment}-deliverables"

  tags = {
    Project     = "AetherIntelligence"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "deliverables_sse" {
  bucket = aws_s3_bucket.deliverables_archive.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "deliverables_versioning" {
  bucket = aws_s3_bucket.deliverables_archive.id
  versioning_configuration {
    status = "Enabled"
  }
}
