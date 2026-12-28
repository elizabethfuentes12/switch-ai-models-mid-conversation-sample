variable "region" {
  type        = string
  default     = "us-east-1"
  description = "Region of every resource. Lambda MicroVMs were verified in us-east-1 only."
  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]$", var.region))
    error_message = "region must be an AWS region name such as us-east-1."
  }
}

variable "name" {
  type        = string
  default     = "model-swap-mvm"
  description = "Prefix of every resource. The MicroVM image name is this value."
  validation {
    # Feeds bucket_prefix (37 characters), name_prefix (38) and the Cognito domain prefix.
    condition     = can(regex("^[a-z][a-z0-9-]{2,20}$", var.name))
    error_message = "name must be 3 to 21 characters: lowercase letters, digits and hyphens, starting with a letter."
  }
}

variable "image_zip" {
  type        = string
  default     = "../.build/image.zip"
  description = "The MicroVM image build context (Dockerfile + app), made by scripts/package.sh."
}

variable "tools_zip" {
  type        = string
  default     = "../.build/tools.zip"
  description = "The tools MicroVM build context (gateway/Dockerfile + agentgateway config + pack tools), made by scripts/package.sh."
}

variable "tools_tag" {
  type        = string
  description = "Hash of the tools image inputs, from ../.build/tools.tag (scripts/package.sh)."
  validation {
    condition     = can(regex("^[a-z0-9-]{1,32}$", var.tools_tag))
    error_message = "tools_tag must be the content of ../.build/tools.tag."
  }
}

variable "broker_zip" {
  type        = string
  default     = "../.build/broker.zip"
  description = "The broker Lambda code (handler + boto3), made by scripts/package.sh."
}

variable "image_tag" {
  type        = string
  description = "Hash of the image inputs, from ../.build/image.tag (scripts/package.sh). A new value uploads a new zip and builds a new image version."
  validation {
    condition     = can(regex("^[a-z0-9-]{1,32}$", var.image_tag))
    error_message = "image_tag must be the content of ../.build/image.tag."
  }
}

variable "memory_mib" {
  type        = number
  default     = 8192
  description = "Baseline memory of each MicroVM (8192 = 8 GB / 4 vCPU, peak 32 GB / 16 vCPU)."
}

variable "max_idle_seconds" {
  type        = number
  default     = 900
  description = "Seconds without a request before a MicroVM suspends."
  validation {
    condition     = var.max_idle_seconds > 0 && var.max_idle_seconds <= 28800
    error_message = "max_idle_seconds must be between 1 and 28800."
  }
}

variable "suspended_seconds" {
  type        = number
  default     = 28800
  description = "Seconds a suspended MicroVM is kept before it terminates."
  validation {
    condition     = var.suspended_seconds > 0 && var.suspended_seconds <= 28800
    error_message = "suspended_seconds must be between 1 and 28800."
  }
}

variable "max_duration_seconds" {
  type        = number
  default     = 28800
  description = "Hard life of a MicroVM, running plus suspended. 28800 (8 h) is the service maximum."
  validation {
    condition     = var.max_duration_seconds > 0 && var.max_duration_seconds <= 28800
    error_message = "max_duration_seconds must be between 1 and 28800."
  }
}

variable "pack" {
  type        = string
  default     = "coding"
  description = "Pack folder under 01-agent/packs baked into the image (scripts/package.sh reads PACK)."
  validation {
    condition     = can(regex("^[a-z0-9-]+$", var.pack))
    error_message = "pack must be a folder name under 01-agent/packs."
  }
}

variable "extra_callback_urls" {
  type        = list(string)
  default     = []
  description = "Extra OIDC redirect URLs (for example http://localhost:8765/ to test the UI from a laptop)."
}

variable "publish_web" {
  type        = bool
  default     = true
  description = "Upload the page. On the first deployment scripts/deploy-microvm.sh applies with false, runs the denial checks, then publishes."
}

variable "email_sender" {
  type        = string
  description = "Address Cognito sends sign-in codes from (an Amazon SES identity). Pass TF_VAR_email_sender; never commit it."
  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+$", var.email_sender))
    error_message = "email_sender must be an email address."
  }
}

# Write-only: the keys go to Secrets Manager through secret_string_wo and are never stored in the plan or the
# state (OpenTofu ephemeral variables and write-only attributes).
variable "provider_keys" {
  type        = map(string)
  ephemeral   = true
  sensitive   = true
  description = "OPENAI_API_KEY and ANTHROPIC_API_KEY as a JSON object. Required on every plan, apply and destroy (TF_VAR_provider_keys); sent only when provider_keys_version changes."
}

variable "provider_keys_version" {
  type        = number
  default     = 1
  description = "Increase by one to write new provider keys. Write-only values are never compared, so this number is the change signal."
}
