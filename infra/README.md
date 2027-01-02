# Hạ tầng

| Thư mục | Chứa gì |
|---|---|
| `bootstrap/` | chạy một lần: nơi giữ state, quyền cho GitHub, cảnh báo chi phí |
| `envs/dev/` | kho dữ liệu: bucket S3, database Glue, workgroup Athena, và danh tính AWS cho Airflow |
| `cluster-cert.sh` | cấp chứng chỉ để Airflow trong cụm đăng nhập AWS |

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

5. Chuyển state của bootstrap lên bucket vừa tạo:

   ```bash
   terraform init -migrate-state -backend-config="bucket=$(terraform output -raw state_bucket)"
   ```

Tài khoản hiện tại đã làm xong cả năm bước, state nằm trên S3. Ở máy khác chỉ cần
`terraform init -backend-config="bucket=vn-law-timeline-tfstate-<mã tài khoản AWS>"`.

Với một tài khoản AWS mới thì chưa có bucket, nên cất `backend.tf` ra chỗ khác trước bước 4 và đặt lại
trước bước 5.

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

## Danh tính AWS cho cụm

Cụm kind nằm ngoài AWS nên Airflow đăng nhập bằng chứng chỉ, qua IAM Roles Anywhere. AWS chỉ giữ phần
công khai của nơi cấp (`envs/dev/cluster-ca.pem`). Khóa bí mật nằm ở `~/.config/vn-law-timeline`, không
vào git và không vào state.

- **Dựng lần đầu:** `./cluster-cert.sh`, apply `envs/dev`, chạy lại `./cluster-cert.sh`, rồi chạy
  `bootstrap/up.sh` ở repo gitops.
- **Gia hạn mỗi năm:** xóa `~/.config/vn-law-timeline/airflow.pem`, chạy lại hai script.
- **Lộ khóa:** đặt `enabled = false` cho trust anchor trong `envs/dev/cluster.tf` rồi apply. Không ai xin
  được quyền mới nữa; quyền đã cấp tự hết sau tối đa một giờ.
