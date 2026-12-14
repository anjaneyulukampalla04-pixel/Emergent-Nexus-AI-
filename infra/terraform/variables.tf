variable "aws_region" {
  type        = string
  description = "AWS region for deployment"
  default     = "us-east-1"
}

variable "project_prefix" {
  type        = string
  description = "Resource naming prefix"
  default     = "aether-intelligence"
}

variable "environment" {
  type        = string
  description = "Deployment environment (staging | production)"
  default     = "staging"
}
