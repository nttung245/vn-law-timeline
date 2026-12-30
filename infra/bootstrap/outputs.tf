output "state_bucket" {
  value = aws_s3_bucket.state.bucket
}

output "github_role_arns" {
  value = { for name, role in aws_iam_role.github : name => role.arn }
}
