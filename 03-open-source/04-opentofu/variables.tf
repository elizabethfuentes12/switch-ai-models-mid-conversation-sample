variable "region" {
  description = "AWS Region. CloudFront VPC origins need one of the supported Regions (us-east-1 is)."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Prefix of every resource."
  type        = string
  default     = "model-swap-oss"
}

# Image tags in the one ECR repository. scripts/deploy.sh builds and pushes them, then passes the
# tags here (TF_VAR_*). The ECR repository has immutable tags, so a changed app is a new tag.
variable "app_tag" {
  type = string
}

variable "ollama_tag" {
  type = string
}

variable "proxy_tag" {
  type = string
}

variable "jaeger_tag" {
  type = string
}

variable "task_cpu" {
  description = "Fargate vCPU units. Ollama runs the model on these CPUs."
  type        = number
  default     = 4096
}

variable "task_memory" {
  description = "Fargate memory in MiB."
  type        = number
  default     = 16384
}

variable "bedrock_models" {
  description = "Bedrock foundation model ids the task role may invoke (the Bedrock entries of models.json)."
  type        = list(string)
  default     = ["amazon.nova-2-lite-v1:0", "openai.gpt-oss-120b-1:0"]
}

variable "bedrock_inference_profiles" {
  description = "Bedrock inference profile ids the task role may invoke."
  type        = list(string)
  default     = ["us.amazon.nova-2-lite-v1:0"]
}
