output "url" {
  description = "Point your DNS name (on the ACM certificate) at this ALB"
  value       = aws_lb.main.dns_name
}

output "ecr_repository" {
  value = aws_ecr_repository.app.repository_url
}

output "handover_queue_url" {
  value = aws_sqs_queue.handovers.url
}

output "secrets_to_fill" {
  value = [for s in aws_secretsmanager_secret.keys : s.name]
}
