# AWS deployment (Terraform)

This module builds the **demo** deployment (internet-facing, [architecture-demo.png](../../docs/architecture/architecture-demo.png)).
The BMW production target is intranet only and reached by phone; [docs/production.md](../../docs/production.md) lists
what changes here for it.

Creates: VPC across 2 AZs (public subnets for the ALB and NAT gateways, private subnets for tasks), ECS Fargate
cluster and service with CPU autoscaling, ALB (HTTPS, HTTP→HTTPS redirect, sticky sessions) with WAF, ECR, a
customer-managed KMS key, Secrets Manager entries, DynamoDB (cases + handovers), SQS handover queue with a dead-letter
queue, CloudWatch log group, metric filters, alarms (SNS) and a dashboard, and least-privilege IAM roles.

`terraform validate` passes; this has not been applied to a live account from this repository, so review the plan.

## Prerequisites

- Terraform ≥ 1.6, AWS credentials for the target account, Docker.
- An ACM certificate in the region for the hostname you'll use (the browser only allows the microphone over HTTPS).
- A TURN relay for WebRTC media (tasks have no public IP): a managed TURN service or coturn. Put its URL in
  `ice_servers` and its credential in the `turn-credential` secret.

## Steps

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars          # fill in image, certificate_arn, ice_servers, alarm_email
terraform init

# 1. Create the registry first, then push the image to it
terraform apply -target=aws_ecr_repository.app
REPO=$(terraform output -raw ecr_repository)
aws ecr get-login-password | docker login --username AWS --password-stdin ${REPO%/*}
docker build -t $REPO:$(git rev-parse --short HEAD) ../.. && docker push $REPO:$(git rev-parse --short HEAD)
# set image = "<REPO>:<sha>" in terraform.tfvars

# 2. Everything else
terraform apply

# 3. Secret values (never in Terraform state or git)
for s in anthropic-api-key enterprise-api-token console-token turn-credential; do
  aws secretsmanager put-secret-value --secret-id care-agent/$s --secret-string "<value>"
done
aws ecs update-service --cluster care-agent --service care-agent --force-new-deployment

# 4. DNS: point your hostname (CNAME / alias) at `terraform output url`
```

Then open `https://<your-host>/` and `https://<your-host>/console` (enter the console token).

## Notes

- Deploys: new image tag → `terraform apply`. The service keeps 100% healthy capacity during a deploy, rolls back
  automatically on failure, and drains old tasks for 120 s so live calls finish.
- Speech runs inside the task (Whisper and Kokoro, baked into the image), so caller audio never leaves the VPC.
  The production target swaps these for Amazon Transcribe streaming and Amazon Polly in the same region (see
  docs/design.md); hosted third-party speech is opt-in through `STT_PROVIDER` / `TTS_PROVIDER`.
- `enterprise_api_url` points the agent at the enterprise systems API (an API gateway in front of the real systems;
  the mock service in `enterprise/` is for local runs only).
- Scaling: `calls_per_task` (default 3) sets `MAX_CONCURRENT_CALLS`; autoscaling targets 55% CPU between
  `desired_count` and `max_count`.
- Remote state: uncomment the S3 backend in `main.tf`.
- Cost drivers: NAT gateways (2), Fargate tasks (2 × 2 vCPU/4 GB minimum), ALB, WAF; DynamoDB/SQS are pay per request.
