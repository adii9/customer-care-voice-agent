resource "aws_ecr_repository" "app" {
  name                 = var.name
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration { scan_on_push = true }
  encryption_configuration { encryption_type = "KMS" }
}

resource "aws_ecs_cluster" "main" {
  name = var.name
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/ecs/${var.name}"
  retention_in_days = 30
  kms_key_id        = aws_kms_key.data.arn
}

resource "aws_ecs_task_definition" "app" {
  family                   = var.name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.task_cpu
  memory                   = var.task_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  container_definitions = jsonencode([{
    name         = "agent"
    image        = var.image
    essential    = true
    portMappings = [{ containerPort = 8000, protocol = "tcp" }]
    environment = [
      { name = "ENVIRONMENT", value = "production" },
      { name = "STORE_BACKEND", value = "aws" },
      { name = "AWS_REGION", value = var.region },
      { name = "DYNAMODB_TABLE", value = aws_dynamodb_table.cases.name },
      { name = "HANDOVER_QUEUE_URL", value = aws_sqs_queue.handovers.url },
      { name = "MAX_CONCURRENT_CALLS", value = tostring(var.calls_per_task) },
      { name = "TRUSTED_PROXY_HOPS", value = "1" },
      { name = "WEBRTC_ICE_SERVERS", value = jsonencode(var.ice_servers) },
      { name = "CORS_ORIGINS", value = "[]" },
    ]
    secrets = [
      { name = "ANTHROPIC_API_KEY", valueFrom = aws_secretsmanager_secret.keys["anthropic-api-key"].arn },
      # Sarvam STT + TTS. Fill the secret with a single space to run speech locally (Whisper + Kokoro) instead.
      { name = "SARVAM_API_KEY", valueFrom = aws_secretsmanager_secret.keys["sarvam-api-key"].arn },
      { name = "CONSOLE_TOKEN", valueFrom = aws_secretsmanager_secret.keys["console-token"].arn },
      { name = "TURN_CREDENTIAL", valueFrom = aws_secretsmanager_secret.keys["turn-credential"].arn },
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "agent"
      }
    }
    readonlyRootFilesystem = false
    stopTimeout            = 120 # running calls get time to finish when a task is replaced
  }])
}

resource "aws_ecs_service" "app" {
  name                               = var.name
  cluster                            = aws_ecs_cluster.main.id
  task_definition                    = aws_ecs_task_definition.app.arn
  desired_count                      = var.desired_count
  launch_type                        = "FARGATE"
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200
  health_check_grace_period_seconds  = 120
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.task.id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.app.arn
    container_name   = "agent"
    container_port   = 8000
  }
  lifecycle { ignore_changes = [desired_count] } # owned by autoscaling
}

# Scale on CPU (speech + Kokoro are CPU-bound); calls in progress are never moved (sticky sessions + drain).
resource "aws_appautoscaling_target" "app" {
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.app.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.desired_count
  max_capacity       = var.max_count
}

resource "aws_appautoscaling_policy" "cpu" {
  name               = "${var.name}-cpu"
  service_namespace  = aws_appautoscaling_target.app.service_namespace
  resource_id        = aws_appautoscaling_target.app.resource_id
  scalable_dimension = aws_appautoscaling_target.app.scalable_dimension
  policy_type        = "TargetTrackingScaling"
  target_tracking_scaling_policy_configuration {
    target_value       = 55
    scale_in_cooldown  = 600
    scale_out_cooldown = 60
    predefined_metric_specification { predefined_metric_type = "ECSServiceAverageCPUUtilization" }
  }
}
