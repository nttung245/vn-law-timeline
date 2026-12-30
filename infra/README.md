# Hạ tầng

Hiện chỉ có `bootstrap/`. `modules/` và `envs/dev/` được thêm ở bước 2, khi biết chắc cần gì.

## Chạy bootstrap

Làm một lần, sau khi đã tạo repo trên GitHub.

1. Đăng nhập AWS và xem đúng tài khoản chưa: `aws sts get-caller-identity`.
2. Xem tài khoản đã có provider cho GitHub chưa: `aws iam list-open-id-connect-providers`. Nếu có
   `token.actions.githubusercontent.com`, đặt `create_github_oidc_provider = false`.
3. Chép `terraform.tfvars.example` thành `terraform.tfvars` và điền.
4. Đọc kỹ plan rồi mới apply:

   ```bash
   cd infra/bootstrap
   terraform init
   terraform plan -out bootstrap.tfplan
   terraform apply bootstrap.tfplan
   ```

5. Chuyển state của chính bootstrap lên bucket vừa tạo: thêm file `backend.tf` như dưới, rồi chạy
   `terraform init -migrate-state`.

   ```hcl
   terraform {
     backend "s3" {
       bucket       = "<state_bucket ở output>"
       key          = "bootstrap.tfstate"
       region       = "us-east-1"
       use_lockfile = true
     }
   }
   ```
