output "data_bucket" {
  value = aws_s3_bucket.data.bucket
}

output "glue_database" {
  value = aws_glue_catalog_database.lake.name
}

output "athena_workgroup" {
  value = aws_athena_workgroup.lake.name
}

# File cấu hình AWS cho pod, theo đúng chỗ đặt chứng chỉ trong cụm. Không có bí mật nào: các ARN này
# vô dụng nếu không có khóa. Nhưng có mã tài khoản nên không đưa vào git.
output "airflow_aws_config" {
  value = <<-EOT
    [default]
    region = ${var.region}
    credential_process = /usr/local/bin/aws_signing_helper credential-process --certificate /etc/vnlaw-aws/airflow.pem --private-key /etc/vnlaw-aws/airflow.key --trust-anchor-arn ${aws_rolesanywhere_trust_anchor.cluster.arn} --profile-arn ${aws_rolesanywhere_profile.airflow.arn} --role-arn ${aws_iam_role.airflow.arn}
  EOT
}
