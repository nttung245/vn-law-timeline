FROM apache/airflow:3.2.2-python3.13

# Đổi chứng chỉ của cụm lấy quyền tạm thời trên AWS. Mã băm lấy từ tài liệu IAM Roles Anywhere:
# https://docs.aws.amazon.com/rolesanywhere/latest/userguide/credential-helper.html
USER root
RUN curl -fsSLo /usr/local/bin/aws_signing_helper \
    https://rolesanywhere.amazonaws.com/releases/1.8.6/X86_64/Linux/Amzn2023/aws_signing_helper \
  && echo "3553fdc515e5682541a9ebdd37031ec7f461169aa13ccbb6fbd5b7259644113d  /usr/local/bin/aws_signing_helper" \
    | sha256sum -c - \
  && chmod 755 /usr/local/bin/aws_signing_helper
USER airflow

# Ghi rõ phiên bản Airflow để việc cài thêm thư viện không âm thầm đổi nó.
COPY pyproject.toml README.md LICENSE /tmp/vnlaw/
COPY src /tmp/vnlaw/src
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" /tmp/vnlaw && pip check

COPY dags /opt/airflow/dags
