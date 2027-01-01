# State của bootstrap nằm trên chính bucket mà nó tạo ra. Tên bucket có mã tài khoản AWS nên không ghi
# ở đây: terraform init -backend-config="bucket=<state_bucket>"
terraform {
  backend "s3" {
    key          = "bootstrap.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}
