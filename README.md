# vn-law-timeline

Trả lời câu hỏi "vào ngày X, điều luật nào đang có hiệu lực?" cho văn bản pháp luật Việt Nam.
Bản kiến trúc đầy đủ nằm ở [`docs/kien-truc.html`](docs/kien-truc.html).

## Đang làm bước 1 và 2 song song

- **Bước 1:** gán và duyệt nhãn cho tập `dev`, sửa regex, để biết regex tìm ra điều khoản bị thay đổi
  đúng tới đâu.
- **Bước 2:** đưa luồng dữ liệu lên AWS: S3, bảng Iceberg trên Athena, dbt.

Sau đó là trích bằng LLM trên Bedrock (bước 3) và huấn luyện LoRA (bước 4). Lộ trình đầy đủ nằm trong
mục "Lộ trình và điểm dừng" của bản kiến trúc.

| Thư mục | Chứa gì |
|---|---|
| `src/vnlaw/ingest` | tải trang từ vbpl.vn, tách thành điều, khoản, điểm |
| `src/vnlaw/changes` | định dạng một thay đổi, mốc regex, gọi model, kiểm bằng code, chấm điểm |
| `src/vnlaw/pipeline.py` | sáu bước chạy hằng ngày, đọc và ghi trên ổ đĩa |
| `src/vnlaw/lake.py` | đưa kết quả một ngày lên S3 và bảng Iceberg |
| `src/vnlaw/daily.py` | một lượt chạy trọn vẹn: kéo trí nhớ từ S3, chạy sáu bước, đẩy kết quả lên |
| `dags/` | lịch và thứ tự cho Airflow, được đóng vào image cùng với code |
| `evals/changes` | mẫu văn bản, bản đã tách, và nhãn viết tay |
| `infra/bootstrap` | Terraform chạy một lần: nơi giữ state, quyền cho GitHub, cảnh báo chi phí |
| `infra/envs/dev` | Terraform cho kho dữ liệu: S3, Glue, Athena |

## Chạy

Cần [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest

uv run vnlaw fetch dev    # 2 giây một trang, chạy lại được, trang đã tải thì bỏ qua
uv run vnlaw draft dev    # tạo file nhãn trống cho văn bản chưa có nhãn
uv run vnlaw score regex dev --mistakes --include-unreviewed
```

`test` dùng các lệnh y hệt, nhưng chỉ chấm khi đã sửa xong regex và prompt trên `dev`.

Mẫu hiện tại lấy bằng lệnh dưới đây, từ 427 văn bản trung ương về lao động và tiền lương:

```bash
uv run vnlaw sample --match 'lao-dong|tien-luong|bao-hiem-xa-hoi|viec-lam|cong-doan'
```

Cách gán nhãn: [`evals/changes/README.md`](evals/changes/README.md).

Chấm một model trên Bedrock (cần đăng nhập AWS, tốn khoảng $0,2 mỗi lần với DeepSeek V3.2):

```bash
uv run --extra lake vnlaw score bedrock dev --model deepseek.v3.2 --mistakes --include-unreviewed
```

Để chấm model gốc, chạy Qwen3-4B sau một API kiểu OpenAI (ví dụ vLLM) rồi:

```bash
export VNLAW_LLM_BASE_URL=http://localhost:8000/v1
export VNLAW_LLM_MODEL=Qwen/Qwen3-4B
uv run vnlaw score llm dev --mistakes --include-unreviewed
```

## DAG `vbpl_daily`

Mỗi sáng lúc 6 giờ: kéo trí nhớ từ S3, tìm mới, tải, tách, trích, kiểm, đối soát, đẩy lên AWS. Chạy thử
tại máy, không cần Airflow:

```bash
uv run vnlaw daily            # kết quả ở data/daily
```

Khi merge vào `main`, CI đẩy image lên `ghcr.io/nttung245/vn-law-timeline:<mã commit>`. Cụm chỉ đổi
khi phiên bản trong [vn-law-timeline-gitops](https://github.com/nttung245/vn-law-timeline-gitops) đổi.

## Nạp lên AWS

Sau khi dựng [`infra/envs/dev`](infra/README.md) và đăng nhập bằng `aws login`:

```bash
export VNLAW_BUCKET="$(terraform -chdir=infra/envs/dev output -raw data_bucket)"
export VNLAW_DATABASE=vnlaw_dev VNLAW_WORKGROUP=vn-law-timeline-dev
uv run --extra lake vnlaw daily
```

Có ba biến này thì bước đầu và bước cuối của lượt chạy dùng AWS, không có thì mọi thứ chỉ nằm trên ổ
đĩa. Muốn nạp riêng một ngày đã chạy xong thì dùng `vnlaw load --day <ngày> --bucket <bucket>`.

HTML gốc vào `raw/` trên S3, thay đổi vào bảng `change_events`, trí nhớ của pipeline vào `pipeline/`.
Nhờ vậy xóa cụm rồi dựng lại vẫn chạy tiếp được. Nạp lại một ngày không sinh dòng trùng.

Mỗi phiên bản regex giữ các dòng riêng trong `change_events`, nên khi truy vấn phải lọc theo `extractor`.

## Nguồn dữ liệu

Chỉ tải các trang mà `robots.txt` của vbpl.vn cho phép. Code tự kiểm điều này trước mỗi lần tải
và không gọi `/api/`.

## Giấy phép

Code và nhãn trong repo dùng giấy phép [MIT](LICENSE). Nguyên văn văn bản pháp luật trong
`evals/changes/*/docs` lấy từ vbpl.vn và không thuộc giấy phép này.
