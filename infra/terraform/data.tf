# Case records and handovers (single table), handover queue (+ dead-letter queue), and the API keys.

resource "aws_kms_key" "data" {
  description         = "${var.name} data at rest (DynamoDB, SQS, secrets, logs)"
  enable_key_rotation = true
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "Account", Effect = "Allow", Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" },
      Action = "kms:*", Resource = "*" },
      { Sid    = "CloudWatchLogs", Effect = "Allow", Principal = { Service = "logs.${var.region}.amazonaws.com" },
        Action = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"],
      Resource = "*" },
    ]
  })
}

resource "aws_dynamodb_table" "cases" {
  name         = "${var.name}-cases"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"
  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
  point_in_time_recovery { enabled = true }
  server_side_encryption {
    enabled     = true
    kms_key_arn = aws_kms_key.data.arn
  }
  ttl {
    attribute_name = "expires_at" # transcripts are kept for the retention period only
    enabled        = true
  }
}

resource "aws_sqs_queue" "handover_dlq" {
  name                      = "${var.name}-handovers-dlq"
  message_retention_seconds = 1209600
  kms_master_key_id         = aws_kms_key.data.id
}

resource "aws_sqs_queue" "handovers" {
  name                       = "${var.name}-handovers"
  visibility_timeout_seconds = 60
  message_retention_seconds  = 86400
  kms_master_key_id          = aws_kms_key.data.id
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.handover_dlq.arn
    maxReceiveCount     = 5
  })
}

# Values are set outside Terraform (never in state or git):
#   aws secretsmanager put-secret-value --secret-id <name>/anthropic-api-key --secret-string sk-ant-...
resource "aws_secretsmanager_secret" "keys" {
  for_each   = toset(["anthropic-api-key", "enterprise-api-token", "console-token", "turn-credential"])
  name       = "${var.name}/${each.key}"
  kms_key_id = aws_kms_key.data.arn
}
