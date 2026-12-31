# Hạ tầng

| Thư mục | Chứa gì |
|---|---|
| `bootstrap/` | chạy một lần: nơi giữ state, quyền cho GitHub, cảnh báo chi phí |
| `envs/dev/` | kho dữ liệu: bucket S3, database Glue, workgroup Athena |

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

## Chạy envs/dev

Làm sau bootstrap. Hiện apply bằng tay; workflow plan và apply sẽ được thêm sau.

```bash
cd infra/envs/dev
terraform init -backend-config="bucket=$(terraform -chdir=../../bootstrap output -raw state_bucket)"
terraform plan -out dev.tfplan
terraform apply dev.tfplan
```

Terraform không tạo bảng. Pipeline và dbt tự tạo bảng của mình trong database `vnlaw_dev`.

Bucket dữ liệu có `prevent_destroy`, nên `terraform destroy` sẽ báo lỗi và không xóa gì. Đây là chủ ý.
