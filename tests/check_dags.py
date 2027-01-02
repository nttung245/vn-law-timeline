"""Nạp mọi DAG và project dbt bên trong image, vì môi trường phát triển không cài Airflow.

docker run --rm -i <image> python - < tests/check_dags.py
"""

import os
import subprocess
import sys
from tempfile import TemporaryDirectory

from airflow.dag_processing.dagbag import DagBag

from vnlaw import daily

bag = DagBag("/opt/airflow/dags", include_examples=False)
if bag.import_errors:
    sys.exit("\n".join(f"{path}:\n{error}" for path, error in bag.import_errors.items()))

dag = bag.dags["vbpl_daily"]
order, step = [], next(t for t in dag.tasks if not t.upstream_task_ids)
while step:
    order.append(step.task_id)
    following = list(step.downstream_task_ids)
    step = dag.get_task(following[0]) if following else None
if order != list(daily.STEPS):
    sys.exit(f"thứ tự các bước không đúng: {order}")

project = os.environ["VNLAW_DBT_PROJECT"]
parse = [os.environ["VNLAW_DBT"], "parse", "--project-dir", project, "--profiles-dir", project]
with TemporaryDirectory() as out:
    parse += ["--target-path", out, "--log-path", out]
    if subprocess.run(parse, env=os.environ | {"VNLAW_BUCKET": "khong-can-co"}).returncode:
        sys.exit("dbt không nạp được project")
print(f"{len(bag.dags)} DAG nạp được, vbpl_daily: {' > '.join(order)}")
