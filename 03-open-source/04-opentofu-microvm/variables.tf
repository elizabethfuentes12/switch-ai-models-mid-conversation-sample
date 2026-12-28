variable "region" {
  type    = string
  default = "us-east-1"
}

variable "name" {
  type        = string
  default     = "model-swap-mvm"
  description = "Prefix of every resource. The MicroVM image name is this value."
}

variable "image_zip" {
  type        = string
  default     = "../.build/image.zip"
  description = "The MicroVM image build context (Dockerfile + app), made by scripts/package.sh."
}

variable "broker_zip" {
  type    = string
  default = "../.build/broker.zip"
}

variable "image_tag" {
  type        = string
  default     = "dev"
  description = "Hash of the image inputs (scripts/deploy-microvm.sh). A new value uploads a new zip and builds a new image version."
}

variable "memory_mib" {
  type        = number
  default     = 8192
  description = "Baseline memory of each MicroVM (8192 = 8 GB / 4 vCPU, peak 32 GB / 16 vCPU)."
}

variable "max_idle_seconds" {
  type    = number
  default = 900
}

variable "suspended_seconds" {
  type    = number
  default = 28800
}

variable "max_duration_seconds" {
  type        = number
  default     = 28800
  description = "Hard life of a MicroVM, running plus suspended. 28800 (8 h) is the service maximum."
}

variable "pack" {
  type    = string
  default = "coding"
}

variable "extra_callback_urls" {
  type        = list(string)
  default     = []
  description = "Extra OIDC redirect URLs (for example http://localhost:8765/ to test the UI from a laptop)."
}

variable "publish_web" {
  type        = bool
  default     = true
  description = "Upload the page. scripts/deploy-microvm.sh applies with false first and checks the denials before publishing."
}

# The address Cognito sends sign-in codes from (an Amazon SES identity; SES mails it a verification link).
# Given at deploy time (TF_VAR_email_sender), never committed.
variable "email_sender" {
  type = string
}
