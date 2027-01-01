#!/usr/bin/env bash
# Cấp chứng chỉ để Airflow trong cụm đăng nhập AWS qua IAM Roles Anywhere. Chạy lại được.
#
#   ca.key        khóa ký, ai có nó thì tự cấp được chứng chỉ mới. Chỉ nằm trên máy này.
#   ca.pem        chứng chỉ gốc, công khai, được chép vào repo để Terraform báo cho AWS biết.
#   airflow.key   khóa của Airflow, được đưa vào cụm dưới dạng secret.
#   airflow.pem   chứng chỉ của Airflow, hạn một năm. Gia hạn: xóa file này rồi chạy lại.
#   config        cấu hình AWS cho pod, và `bucket` là tên bucket. Chỉ có sau khi apply envs/dev.
#
# Thứ tự: chạy script này, apply envs/dev, chạy lại script này, rồi chạy bootstrap/up.sh ở repo
# vn-law-timeline-gitops để đưa bốn file airflow.key, airflow.pem, config và bucket vào cụm.
set -euo pipefail
umask 077
cd "$(dirname "$0")"

folder=${XDG_CONFIG_HOME:-$HOME/.config}/vn-law-timeline
mkdir -p "$folder"

if [ ! -f "$folder/ca.key" ]; then
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -noenc -sha256 -days 3650 \
    -subj "/CN=vn-law-timeline cluster CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$folder/ca.key" -out "$folder/ca.pem"
fi

if [ ! -f "$folder/airflow.pem" ]; then
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -noenc -sha256 -days 365 \
    -CA "$folder/ca.pem" -CAkey "$folder/ca.key" -subj "/CN=airflow" \
    -addext "basicConstraints=critical,CA:FALSE" \
    -addext "keyUsage=critical,digitalSignature" \
    -keyout "$folder/airflow.key" -out "$folder/airflow.pem"
fi

openssl verify -CAfile "$folder/ca.pem" "$folder/airflow.pem" >/dev/null
install -m 644 "$folder/ca.pem" envs/dev/cluster-ca.pem
if terraform -chdir=envs/dev output -raw airflow_aws_config >"$folder/config.new" 2>/dev/null; then
  mv "$folder/config.new" "$folder/config"
  terraform -chdir=envs/dev output -raw data_bucket >"$folder/bucket"
else
  rm -f "$folder/config.new"
  echo "Chưa apply envs/dev nên chưa có cấu hình đăng nhập. Apply xong thì chạy lại."
fi
echo "Chứng chỉ của Airflow $(openssl x509 -in "$folder/airflow.pem" -noout -enddate | cut -d= -f2), nằm ở $folder"
