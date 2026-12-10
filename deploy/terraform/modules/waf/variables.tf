variable "name" {
  description = "serena-<env_name>, the prefix of every resource's name."
  type        = string
}

variable "account_id" {
  description = "The AWS account."
  type        = string
}

variable "partition" {
  description = "The AWS partition (aws)."
  type        = string
}

variable "scope" {
  description = "CLOUDFRONT (a distribution; the provider must be in us-east-1) or REGIONAL (a load balancer)."
  type        = string

  validation {
    condition     = contains(["CLOUDFRONT", "REGIONAL"], var.scope)
    error_message = "scope must be CLOUDFRONT or REGIONAL."
  }
}

variable "allow_ip_set_names" {
  description = "Names of Ops's IP sets (in the web ACL's scope and region) allowed before any other rule, D316; empty: none."
  type        = list(string)
  default     = []
}

variable "host_suffix" {
  description = "Requests whose Host header doesn't end with this are blocked, D316; empty: no such rule."
  type        = string
  default     = ""
}

variable "log_retention_days" {
  description = "How long WAF's logs are kept."
  type        = number
}
