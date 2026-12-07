variable "name" {
  description = "Prefix for every resource"
  type        = string
  default     = "care-agent"
}

variable "region" {
  description = "AWS region (ap-south-1 keeps call audio and data in India)"
  type        = string
  default     = "ap-south-1"
}

variable "image" {
  description = "Container image URI, e.g. <account>.dkr.ecr.ap-south-1.amazonaws.com/care-agent:<git-sha>"
  type        = string
}

variable "certificate_arn" {
  description = "ACM certificate for the HTTPS listener (browsers only allow the microphone on https)"
  type        = string
}

variable "desired_count" {
  description = "Tasks running at minimum (2 = one per AZ)"
  type        = number
  default     = 2
}

variable "max_count" {
  type    = number
  default = 10
}

variable "calls_per_task" {
  description = "Concurrent calls one task carries (MAX_CONCURRENT_CALLS); 2 vCPU / 4 GB fits ~4 with local Kokoro"
  type        = number
  default     = 4
}

variable "task_cpu" {
  type    = number
  default = 2048
}

variable "task_memory" {
  type    = number
  default = 4096
}

variable "ice_servers" {
  description = "STUN/TURN URLs for WebRTC media (tasks are in private subnets, so a TURN relay is required)"
  type        = list(string)
  default     = ["stun:stun.l.google.com:19302"]
}

variable "alarm_email" {
  description = "Where CloudWatch alarms are sent (empty = no subscription)"
  type        = string
  default     = ""
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}
