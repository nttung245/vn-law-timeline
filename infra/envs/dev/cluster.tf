# Danh tính trên AWS cho Airflow trong cụm kind. Cụm nằm ngoài AWS nên không gắn quyền thẳng cho pod
# được. Thay vào đó pod đưa ra một chứng chỉ, và Roles Anywhere đổi nó lấy quyền tạm thời một giờ.
#
# Chứng chỉ do infra/cluster-cert.sh cấp. AWS chỉ giữ chứng chỉ gốc, không giữ khóa nào.

resource "aws_rolesanywhere_trust_anchor" "cluster" {
  name    = "${var.project}-cluster"
  enabled = true

  source {
    source_type = "CERTIFICATE_BUNDLE"

    source_data {
      x509_certificate_data = file("${path.module}/cluster-ca.pem")
    }
  }
}

data "aws_iam_policy_document" "cluster_trust" {
  statement {
    actions = ["sts:AssumeRole", "sts:SetSourceIdentity", "sts:TagSession"]

    principals {
      type        = "Service"
      identifiers = ["rolesanywhere.amazonaws.com"]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_rolesanywhere_trust_anchor.cluster.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalTag/x509Subject/CN"
      values   = ["airflow"]
    }
  }
}

resource "aws_iam_role" "airflow" {
  name               = "${var.project}-dev-airflow"
  description        = "Airflow trong cum kind, dang nhap qua Roles Anywhere"
  assume_role_policy = data.aws_iam_policy_document.cluster_trust.json
}

resource "aws_rolesanywhere_profile" "airflow" {
  name             = "${var.project}-dev-airflow"
  enabled          = true
  role_arns        = [aws_iam_role.airflow.arn]
  duration_seconds = 3600
}

# Đúng những gì các bước restore, publish và versions (dbt) cần, không hơn.
data "aws_iam_policy_document" "airflow" {
  statement {
    sid       = "ListBucket"
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [aws_s3_bucket.data.arn]
  }

  statement {
    sid       = "ReadObjects"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.data.arn}/*"]
  }

  # HTML gốc chỉ được thêm, không được đè: AWS từ chối lệnh ghi không kèm điều kiện "chưa có file này".
  statement {
    sid       = "AddRawHtml"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.data.arn}/raw/*"]

    condition {
      test     = "Null"
      variable = "s3:if-none-match"
      values   = ["false"]
    }
  }

  statement {
    sid       = "WriteMemory"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.data.arn}/pipeline/*"]
  }

  # Athena ghi bằng quyền của người gọi, nên role phải ghi được vào nơi chứa bảng và kết quả.
  statement {
    sid = "WriteTables"
    actions = [
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = [
      "${aws_s3_bucket.data.arn}/warehouse/*",
      "${aws_s3_bucket.data.arn}/athena-results/*",
    ]
  }

  statement {
    sid = "RunQueries"
    actions = [
      "athena:StartQueryExecution",
      "athena:GetQueryExecution",
      "athena:GetQueryResults",
      "athena:GetWorkGroup",
    ]
    resources = [aws_athena_workgroup.lake.arn]
  }

  statement {
    sid = "UseCatalog"
    actions = [
      "glue:GetDatabase",
      "glue:GetTable",
      "glue:GetTables",
      "glue:GetTableVersions",
      "glue:CreateTable",
      "glue:UpdateTable",
    ]
    resources = [
      local.glue_catalog,
      aws_glue_catalog_database.lake.arn,
      "${local.glue_tables}/*",
    ]
  }

  # dbt liệt kê các database trước khi dựng. Chỉ đọc tên và mô tả.
  statement {
    sid       = "ListDatabases"
    actions   = ["glue:GetDatabases"]
    resources = [local.glue_catalog, "${local.glue_prefix}:database/*"]
  }

  # Chỉ xóa được bảng trung gian và bảng do dbt dựng lại mỗi ngày (kèm hai tên tạm của nó, đuôi __ha và
  # __bkp). Không xóa được change_events và documents.
  statement {
    sid     = "DropRebuiltTables"
    actions = ["glue:DeleteTable"]
    resources = [
      local.glue_catalog,
      aws_glue_catalog_database.lake.arn,
      "${local.glue_tables}/staging_*",
      "${local.glue_tables}/provision_versions*",
    ]
  }

  # dbt giữ bốn phiên bản gần nhất của định nghĩa bảng và dọn các bản cũ hơn.
  statement {
    sid     = "ExpireTableVersions"
    actions = ["glue:DeleteTableVersion"]
    resources = flatten([
      local.glue_catalog,
      aws_glue_catalog_database.lake.arn,
      [for t in ["current_changes", "provision_versions"] : [
        "${local.glue_tables}/${t}",
        "${local.glue_prefix}:tableVersion/${aws_glue_catalog_database.lake.name}/${t}/*",
      ]],
    ])
  }
}

locals {
  glue_prefix  = "arn:aws:glue:${var.region}:${data.aws_caller_identity.current.account_id}"
  glue_catalog = "${local.glue_prefix}:catalog"
  glue_tables  = "${local.glue_prefix}:table/${aws_glue_catalog_database.lake.name}"
}

resource "aws_iam_role_policy" "airflow" {
  name   = "data-lake"
  role   = aws_iam_role.airflow.id
  policy = data.aws_iam_policy_document.airflow.json
}
