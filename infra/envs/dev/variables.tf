variable "project" {
  description = "Tiền tố cho tên tài nguyên, giống bootstrap"
  type        = string
  default     = "vn-law-timeline"
}

variable "region" {
  description = "Cùng vùng với bootstrap, nơi có Bedrock Custom Model Import"
  type        = string
  default     = "us-east-1"
}
