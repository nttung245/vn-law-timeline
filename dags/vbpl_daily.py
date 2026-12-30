"""Mỗi sáng lấy văn bản mới hoặc vừa sửa trên vbpl.vn và trích các thay đổi chúng gây ra.

File này chỉ có lịch và thứ tự. Việc của từng bước nằm trong `vnlaw.pipeline`.
"""

import os
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pendulum
from airflow.sdk import Param, chain, dag, task

from vnlaw import pipeline

TIMEZONE = "Asia/Ho_Chi_Minh"


@task(retries=3, retry_delay=timedelta(minutes=2), execution_timeout=timedelta(minutes=30))
def run_step(step: str, dag_run=None, params=None) -> dict[str, int]:
    # Lượt chạy lúc 6 giờ sáng ở Việt Nam vẫn là ngày hôm trước theo giờ UTC, nên phải đổi múi giờ
    # rồi mới lấy ngày.
    today = dag_run.run_after.astimezone(ZoneInfo(TIMEZONE)).date()
    day = date.fromisoformat(params["day"]) if params["day"] else today
    return pipeline.run(step, day, Path(os.environ["VNLAW_DATA"]))


@dag(
    schedule="0 6 * * *",
    start_date=pendulum.datetime(2026, 12, 31, tz=TIMEZONE),
    # Sitemap chỉ cho biết lần sửa gần nhất, nên một lượt chạy đã gom hết những ngày bị lỡ.
    catchup=False,
    # Hai lượt cùng lúc sẽ ghi đè lên nhau và gửi gấp đôi yêu cầu tới vbpl.vn.
    max_active_runs=1,
    is_paused_upon_creation=False,
    params={
        "day": Param(
            None,
            type=["null", "string"],
            format="date",
            description="Chạy lại một ngày đã qua. Để trống thì lấy ngày hôm nay.",
        )
    },
    doc_md=__doc__,
    tags=["vbpl"],
)
def vbpl_daily():
    chain(*(run_step.override(task_id=step)(step) for step in pipeline.STEPS))


vbpl_daily()
