variable "project" {
  description = "Tiền tố cho tên tài nguyên"
  type        = string
  default     = "vn-law-timeline"
}

variable "region" {
  description = "Phải là vùng có Bedrock Custom Model Import"
  type        = string
  default     = "us-east-1"

  validation {
    condition     = contains(["us-east-1", "us-east-2", "us-west-2", "eu-central-1"], var.region)
    error_message = "Custom Model Import chỉ có ở us-east-1, us-east-2, us-west-2 và eu-central-1."
  }
}

variable "github_owner" {
  type    = string
  default = "nttung245"
}

variable "github_owner_id" {
  description = "gh api user --jq .id"
  type        = number
  default     = 145251599
}

variable "github_repo" {
  type    = string
  default = "vn-law-timeline"
}

variable "github_repo_id" {
  description = "gh api repos/nttung245/vn-law-timeline --jq .id, có sau khi tạo repo trên GitHub"
  type        = number
}

variable "create_github_oidc_provider" {
  description = "Đặt false nếu tài khoản AWS đã có provider cho GitHub"
  type        = bool
  default     = true
}

variable "monthly_budget_usd" {
  type    = number
  default = 20
}

variable "budget_email" {
  description = "Nơi nhận cảnh báo chi phí. Để trong terraform.tfvars, file này không vào git"
  type        = string
}
