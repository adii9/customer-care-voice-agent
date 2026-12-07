# Metrics from the structured logs, alarms, and a dashboard.

resource "aws_cloudwatch_log_metric_filter" "turn_latency" {
  name           = "${var.name}-turn-latency"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "[time, level, extra, src, msg=\"turn_latency_ms=*\", ...]"
  metric_transformation {
    name      = "TurnLatencyMs"
    namespace = var.name
    value     = "$msg"
    unit      = "Milliseconds"
  }
}

resource "aws_cloudwatch_log_metric_filter" "escalations" {
  name           = "${var.name}-escalations"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "\"escalating (\""
  metric_transformation {
    name      = "Escalations"
    namespace = var.name
    value     = "1"
  }
}

resource "aws_cloudwatch_log_metric_filter" "errors" {
  name           = "${var.name}-errors"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "?ERROR ?\"call crashed\" ?\"turn failed\""
  metric_transformation {
    name      = "Errors"
    namespace = var.name
    value     = "1"
  }
}

resource "aws_sns_topic" "alarms" {
  name              = "${var.name}-alarms"
  kms_master_key_id = aws_kms_key.data.id
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

resource "aws_cloudwatch_metric_alarm" "latency" {
  alarm_name          = "${var.name}-turn-latency-p90"
  namespace           = var.name
  metric_name         = "TurnLatencyMs"
  extended_statistic  = "p90"
  period              = 300
  evaluation_periods  = 2
  threshold           = 2500
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "errors" {
  alarm_name          = "${var.name}-errors"
  namespace           = var.name
  metric_name         = "Errors"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 10
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "handover_backlog" {
  alarm_name          = "${var.name}-handovers-waiting"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  dimensions          = { QueueName = aws_sqs_queue.handovers.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 300 # a caller has waited 5 minutes for a specialist
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "dlq" {
  alarm_name          = "${var.name}-handover-dlq"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.handover_dlq.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "unhealthy" {
  alarm_name          = "${var.name}-unhealthy-targets"
  namespace           = "AWS/ApplicationELB"
  metric_name         = "UnHealthyHostCount"
  dimensions          = { LoadBalancer = aws_lb.main.arn_suffix, TargetGroup = aws_lb_target_group.app.arn_suffix }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = var.name
  dashboard_body = jsonencode({
    widgets = [
      { type = "metric", width = 12, height = 6, properties = { title = "Turn latency (ms)", region = var.region,
      metrics = [[var.name, "TurnLatencyMs", { stat = "p50" }], ["...", { stat = "p90" }]] } },
      { type = "metric", width = 12, height = 6, properties = { title = "Escalations and errors", region = var.region,
      metrics = [[var.name, "Escalations", { stat = "Sum" }], [var.name, "Errors", { stat = "Sum" }]] } },
      { type = "metric", width = 12, height = 6, properties = { title = "Handover queue age (s)", region = var.region,
      metrics = [["AWS/SQS", "ApproximateAgeOfOldestMessage", "QueueName", aws_sqs_queue.handovers.name]] } },
      { type = "metric", width = 12, height = 6, properties = { title = "CPU", region = var.region,
      metrics = [["AWS/ECS", "CPUUtilization", "ClusterName", aws_ecs_cluster.main.name, "ServiceName", aws_ecs_service.app.name]] } },
    ]
  })
}
