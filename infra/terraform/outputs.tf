output "deliverables_bucket_name" {
  description = "Encrypted S3 bucket for Aether Intelligence deliverable backups"
  value       = aws_s3_bucket.deliverables_archive.bucket
}
