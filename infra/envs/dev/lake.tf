# Một bucket cho cả kho dữ liệu:
#   raw/             HTML gốc của vbpl.vn, không bao giờ sửa
#   pipeline/        trí nhớ của pipeline và kết quả từng ngày, để cụm xóa đi dựng lại được
#   warehouse/       dữ liệu của các bảng Iceberg
#   athena-results/  kết quả truy vấn, tự xóa

resource "aws_s3_bucket" "data" {
  bucket = "${var.project}-dev-data-${data.aws_caller_identity.current.account_id}"

  # Các bản cũ của một trang không tải lại được từ vbpl.vn.
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket = aws_s3_bucket.data.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "data_tls_only" {
  statement {
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.data.arn, "${aws_s3_bucket.data.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "data" {
  bucket     = aws_s3_bucket.data.id
  policy     = data.aws_iam_policy_document.data_tls_only.json
  depends_on = [aws_s3_bucket_public_access_block.data]
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket     = aws_s3_bucket.data.id
  depends_on = [aws_s3_bucket_versioning.data]

  rule {
    id     = "xoa-ket-qua-truy-van"
    status = "Enabled"

    filter {
      prefix = "athena-results/"
    }

    expiration {
      days = 7
    }
  }

  # Bản cũ chỉ để cứu khi lỡ tay ghi đè hoặc xóa. Không dọn thì mỗi lần Iceberg gộp file lại tốn
  # thêm chỗ.
  rule {
    id     = "don-ban-cu"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    expiration {
      expired_object_delete_marker = true
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

# Terraform chỉ lo database. Các bảng do pipeline và dbt tạo, vì chính chúng khai báo cột; để hai nơi
# cùng giữ cấu trúc bảng thì mỗi lần ghi Terraform lại thấy khác.
resource "aws_glue_catalog_database" "lake" {
  name         = "vnlaw_dev"
  description  = "Văn bản, điều khoản và các thay đổi trích từ vbpl.vn"
  location_uri = "s3://${aws_s3_bucket.data.bucket}/warehouse/"
}

resource "aws_athena_workgroup" "lake" {
  name = "${var.project}-dev"

  configuration {
    # Không ép chỗ lưu kết quả: nếu ép, dbt ghi cả bảng thường vào athena-results/ và quy tắc tự xóa ở
    # trên sẽ xóa luôn dữ liệu.
    enforce_workgroup_configuration = false

    # Chặn câu lệnh quét quá 1 GB, thường là do quên điều kiện lọc. Phần đo hiệu năng cần mức cao hơn.
    bytes_scanned_cutoff_per_query = 1024 * 1024 * 1024

    result_configuration {
      output_location = "s3://${aws_s3_bucket.data.bucket}/athena-results/"
    }
  }
}
