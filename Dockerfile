FROM apache/airflow:3.2.2-python3.13

# Ghi rõ phiên bản Airflow để việc cài thêm thư viện không âm thầm đổi nó.
COPY pyproject.toml README.md LICENSE /tmp/vnlaw/
COPY src /tmp/vnlaw/src
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" /tmp/vnlaw && pip check

COPY dags /opt/airflow/dags
