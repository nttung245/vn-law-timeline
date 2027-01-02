# Quyền tạm thời cho GitHub Actions qua OIDC, không có access key nào được lưu.

locals {
  # Repo tạo sau 15/07/2026 có ID chủ sở hữu và ID repo trong subject của token.
  # https://docs.github.com/en/actions/reference/security/oidc#immutable-subject-claims
  github_repo = join("/", [
    "${var.github_owner}@${var.github_owner_id}",
    "${var.github_repo}@${var.github_repo_id}",
  ])

  github_subjects = {
    # Đọc hạ tầng để chạy plan, từ pull request hoặc từ lịch chạy trên main.
    plan = ["repo:${local.github_repo}:pull_request", "repo:${local.github_repo}:ref:refs/heads/main"]
    # Sửa hạ tầng, chỉ từ job gắn environment dev, nơi bạn bấm duyệt.
    apply = ["repo:${local.github_repo}:environment:dev"]
  }

  github_oidc_arn = one(concat(
    aws_iam_openid_connect_provider.github[*].arn,
    data.aws_iam_openid_connect_provider.github[*].arn,
  ))
}

# Mỗi tài khoản AWS chỉ có một provider cho GitHub. Nếu project khác đã tạo thì dùng lại.
resource "aws_iam_openid_connect_provider" "github" {
  count = var.create_github_oidc_provider ? 1 : 0

  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_github_oidc_provider ? 0 : 1

  url = "https://token.actions.githubusercontent.com"
}

data "aws_iam_policy_document" "github_trust" {
  for_each = local.github_subjects

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.github_oidc_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = each.value
    }
  }
}

resource "aws_iam_role" "github" {
  for_each = local.github_subjects

  name               = "${var.project}-github-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.github_trust[each.key].json
}

# Cả hai role đều cần đọc state và giữ khóa. Chỉ role apply được ghi state.
data "aws_iam_policy_document" "state_access" {
  for_each = local.github_subjects

  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.state.arn]
  }

  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.state.arn}/*"]
  }

  statement {
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.state.arn}/*.tflock"]
  }

  dynamic "statement" {
    for_each = each.key == "apply" ? [1] : []

    content {
      actions   = ["s3:PutObject"]
      resources = ["${aws_s3_bucket.state.arn}/*.tfstate"]
    }
  }
}

resource "aws_iam_role_policy" "state_access" {
  for_each = local.github_subjects

  name   = "terraform-state"
  role   = aws_iam_role.github[each.key].id
  policy = data.aws_iam_policy_document.state_access[each.key].json
}

# Role apply chưa có quyền tạo tài nguyên nào, nên envs/dev còn được apply bằng tay. Quyền sẽ được
# thêm cùng lúc với workflow apply, đúng những dịch vụ mà nó dùng.
resource "aws_iam_role_policy_attachment" "plan_read_only" {
  role       = aws_iam_role.github["plan"].name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}
