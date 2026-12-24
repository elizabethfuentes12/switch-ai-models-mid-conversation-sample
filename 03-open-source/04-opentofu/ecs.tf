# One Fargate task, four containers sharing one network namespace (awsvpc), as in the Strands
# Fargate guide plus sidecars:
#   proxy  (Caddy)   the only container with a port in the security group (8080); checks the password
#   app    (FastAPI) 127.0.0.1:8000
#   ollama           127.0.0.1:11434, the model is in the image
#   jaeger           127.0.0.1:4318 (OTLP in) and 127.0.0.1:16686 (UI), traces kept in memory
# Because the containers share localhost, Ollama and Jaeger cannot be reached from outside the task.
# https://strandsagents.com/docs/user-guide/sdk/deploy/deploy_to_aws_fargate/

locals {
  registry        = aws_ecr_repository.this.repository_url
  secret_provider = aws_secretsmanager_secret.provider_keys.arn
  secret_auth     = aws_secretsmanager_secret.auth.arn
  logs = {
    logDriver = "awslogs"
    options = {
      awslogs-group         = aws_cloudwatch_log_group.this.name
      awslogs-region        = var.region
      awslogs-stream-prefix = "task"
    }
  }
  common = {
    essential              = true
    readonlyRootFilesystem = true
    logConfiguration       = local.logs
  }
}

# CloudWatch encrypts log groups at rest by default; a customer-managed key adds cost
# trivy:ignore:AVD-AWS-0017
resource "aws_cloudwatch_log_group" "this" {
  # checkov:skip=CKV_AWS_158: see above
  name              = "/ecs/${var.name}"
  retention_in_days = 365
}

resource "aws_ecs_cluster" "this" {
  name = var.name

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_ecs_task_definition" "this" {
  family                   = var.name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.task_cpu
  memory                   = var.task_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }

  volume { name = "tmp-app" }
  volume { name = "tmp-proxy" }
  volume { name = "tmp-ollama" }

  # Fargate creates the volumes owned by root, so a non-root container cannot write to them until
  # init-tmp makes them world-writable with the sticky bit, like /tmp.
  container_definitions = jsonencode([
    merge(local.common, {
      name      = "init-tmp"
      image     = "${local.registry}:${var.proxy_tag}" # any image with a shell: reuse the proxy one
      user      = "0"
      essential = false
      command   = ["sh", "-c", "chmod 1777 /v/app /v/proxy /v/ollama"]
      mountPoints = [
        { sourceVolume = "tmp-app", containerPath = "/v/app" },
        { sourceVolume = "tmp-proxy", containerPath = "/v/proxy" },
        { sourceVolume = "tmp-ollama", containerPath = "/v/ollama" },
      ]
    }),
    merge(local.common, {
      name         = "proxy"
      image        = "${local.registry}:${var.proxy_tag}"
      user         = "10003"
      portMappings = [{ containerPort = 8080, protocol = "tcp" }]
      environment  = [{ name = "AUTH_USER", value = "agent" }]
      secrets      = [{ name = "AUTH_HASH", valueFrom = "${local.secret_auth}:AUTH_HASH::" }]
      mountPoints  = [{ sourceVolume = "tmp-proxy", containerPath = "/tmp" }]
      dependsOn    = [{ containerName = "app", condition = "HEALTHY" }, { containerName = "init-tmp", condition = "SUCCESS" }]
    }),
    merge(local.common, {
      name  = "app"
      image = "${local.registry}:${var.app_tag}"
      user  = "10001"
      environment = [
        { name = "OLLAMA_HOST", value = "http://127.0.0.1:11434" },
        { name = "BEDROCK_ENABLED", value = "true" },
        { name = "AWS_REGION", value = var.region },
        { name = "MEMORY_STORE", value = "none" },
        { name = "OTEL_EXPORTER_OTLP_ENDPOINT", value = "http://127.0.0.1:4318" },
        { name = "OTEL_SERVICE_NAME", value = "model-swap" },
      ]
      secrets = [
        { name = "OPENAI_API_KEY", valueFrom = "${local.secret_provider}:OPENAI_API_KEY::" },
        { name = "ANTHROPIC_API_KEY", valueFrom = "${local.secret_provider}:ANTHROPIC_API_KEY::" },
      ]
      mountPoints = [{ sourceVolume = "tmp-app", containerPath = "/tmp" }]
      dependsOn = [
        { containerName = "ollama", condition = "HEALTHY" },
        { containerName = "jaeger", condition = "START" },
        { containerName = "init-tmp", condition = "SUCCESS" },
      ]
      healthCheck = {
        command     = ["CMD", "python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/ping', timeout=3)"]
        interval    = 15
        timeout     = 5
        retries     = 3
        startPeriod = 20
      }
    }),
    merge(local.common, {
      name        = "ollama"
      image       = "${local.registry}:${var.ollama_tag}"
      user        = "10002"
      mountPoints = [{ sourceVolume = "tmp-ollama", containerPath = "/tmp" }]
      dependsOn   = [{ containerName = "init-tmp", condition = "SUCCESS" }]
      healthCheck = {
        command     = ["CMD", "ollama", "list"]
        interval    = 15
        timeout     = 10
        retries     = 5
        startPeriod = 30
      }
    }),
    merge(local.common, {
      name      = "jaeger"
      image     = "${local.registry}:${var.jaeger_tag}"
      essential = false # losing traces must not stop the agent
      # ECS Exec (used to reach the Jaeger UI) does not start on a read-only root file system.
      # The image has no shell and runs as uid 10001, which owns nothing writable.
      readonlyRootFilesystem = false
      # The default config listens on all interfaces; keep the three endpoints in use on loopback.
      command = [
        "--set=receivers.otlp.protocols.http.endpoint=127.0.0.1:4318",
        "--set=receivers.otlp.protocols.grpc.endpoint=127.0.0.1:4317",
        "--set=extensions.jaeger_query.http.endpoint=127.0.0.1:16686",
        "--set=extensions.jaeger_query.grpc.endpoint=127.0.0.1:16685",
      ]
    }),
  ])
}

resource "aws_ecs_service" "this" {
  # checkov:skip=CKV_AWS_333: egress only: the task needs the internet for OpenAI, Anthropic and ECR and there is no NAT gateway; the security group admits nobody from the internet
  name                              = var.name
  cluster                           = aws_ecs_cluster.this.id
  task_definition                   = aws_ecs_task_definition.this.arn
  desired_count                     = 1 # sessions live in the process, so one task
  launch_type                       = "FARGATE"
  enable_execute_command            = true
  health_check_grace_period_seconds = 180

  deployment_minimum_healthy_percent = 0 # replace the one task in place instead of paying for two
  deployment_maximum_percent         = 100

  network_configuration {
    subnets          = aws_subnet.public[*].id
    security_groups  = [aws_security_group.task.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.this.arn
    container_name   = "proxy"
    container_port   = 8080
  }

  depends_on = [aws_lb_listener.http]
}
