"""Đưa kết quả của một ngày lên kho dữ liệu: HTML gốc vào S3, văn bản và thay đổi vào bảng Iceberg.

Nạp lại một ngày phải cho đúng kết quả cũ:

- HTML đã có trên S3 thì không ghi đè;
- thay đổi được ghi bằng một lệnh MERGE duy nhất: dòng mới thì thêm, dòng khác nội dung thì sửa,
  dòng mà văn bản không còn gây ra nữa thì xóa, dòng giống hệt thì để yên;
- ghi xong thì đếm lại trên bảng, lệch thì báo lỗi.

Mỗi bộ trích giữ các dòng riêng của mình, nên nạp kết quả của bản mới không xóa kết quả của bản cũ.
Bảng `documents` thì mỗi văn bản một dòng. Cột `extractor` của nó cho biết đang dùng kết quả của bản
nào, tức là bản được nạp sau cùng. Dòng này ghi sau khi đã đếm lại, nên nạp dở thì vẫn dùng bản cũ.

    raw/<mã>/<băm>.html          HTML gốc, cùng tên với file trên ổ đĩa
    warehouse/<bảng>/            dữ liệu của bảng
    athena-results/staging/      bản trung gian để MERGE, tự xóa cùng kết quả truy vấn

`daily.py` dùng chung bucket này để giữ trí nhớ của pipeline trong `pipeline/`.
"""

import json
import re
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from vnlaw.changes.schema import ChangeEvent, resolve_date
from vnlaw.documents import Document
from vnlaw.pipeline import Run

_DOCUMENT = {
    "document_id": "string",
    "source_document": "string",
    "title": "string",
    "url": "string",
    "issued": "date",
    "raw_key": "string",
}
# Do vbpl.vn công bố cho cả văn bản. Chỉ nằm ở bảng `documents`, khác với ngày của từng thay đổi.
_IN_FORCE = {"effective_from": "date", "effective_to": "date"}
_EVENT = {
    "source_provision": "string",
    "action": "string",
    "target": "string",
    "target_document": "string",
    "target_provision": "string",
    "effective_rule": "string",
    "effective_from": "date",
    "evidence": "string",
    "status": "string",
    "problems": "array<string>",
}
_KEY = ("document_id", "extractor", "action", "target")
_CONTENT = [c for c in (*_DOCUMENT, *_EVENT) if c not in _KEY]
_NOW = "CAST(current_timestamp AT TIME ZONE 'UTC' AS timestamp(6))"


class Unfinished(Exception):
    """Ngày này chưa chạy xong bước đối soát, nên kết quả chưa đáng tin."""


class QueryFailed(Exception):
    """Athena không chạy được câu lệnh."""


class LoadMismatch(Exception):
    """Số dòng trên bảng khác với số thay đổi vừa nạp."""


@dataclass(frozen=True)
class Lake:
    """Kho dữ liệu do `infra/envs/dev` tạo ra."""

    s3: Any
    athena: Any
    bucket: str
    database: str
    workgroup: str
    table: str = "change_events"
    documents: str = "documents"
    sleep: Callable[[float], None] = time.sleep

    def query(self, sql: str) -> list[list[str | None]]:
        """Chạy một câu lệnh, chờ xong, trả về các dòng đầu tiên kể cả dòng tên cột nếu có."""
        query_id = self.athena.start_query_execution(
            QueryString=sql,
            WorkGroup=self.workgroup,
            QueryExecutionContext={"Database": self.database},
        )["QueryExecutionId"]
        while True:
            execution = self.athena.get_query_execution(QueryExecutionId=query_id)
            status = execution["QueryExecution"]["Status"]
            if status["State"] == "SUCCEEDED":
                break
            if status["State"] in ("FAILED", "CANCELLED"):
                raise QueryFailed(status.get("StateChangeReason", status["State"]))
            self.sleep(1)
        rows = self.athena.get_query_results(QueryExecutionId=query_id)["ResultSet"]["Rows"]
        return [[cell.get("VarCharValue") for cell in row["Data"]] for row in rows]


def connect(bucket: str, database: str, workgroup: str, region: str) -> Lake:
    # Nạp ở đây vì chỉ lệnh này cần tới, còn image của Airflow đã có sẵn boto3.
    import boto3

    session = boto3.Session(region_name=region)
    return Lake(session.client("s3"), session.client("athena"), bucket, database, workgroup)


def load(root: Path, day: date, lake: Lake, extractor: str | None = None) -> dict[str, int]:
    """Nạp một ngày đã đối soát xong.

    Phiên bản bộ trích do bước `extract` ghi lại. Chỉ cần truyền `extractor` cho những ngày chạy
    trước khi có bản ghi đó.
    """
    run = Run(root, day)
    if not (run.folder / "summary.json").exists():
        raise Unfinished(f"{day} chưa có summary.json")
    recorded = run.folder / "extractor.json"
    if recorded.exists():
        extractor = json.loads(recorded.read_text(encoding="utf-8"))
    if not re.fullmatch(r"[\w.-]+@[\w.-]+", extractor or ""):
        raise ValueError(f"bộ trích phải có dạng tên@phiên-bản: {extractor}")
    uploaded = _upload_raw(run, lake)
    documents = list(_documents(run))
    _merge(documents, day, extractor, lake)
    return {
        "raw_uploaded": uploaded,
        "documents": len(documents),
        "changes": sum(len(d["events"]) for d in documents),
    }


def _upload_raw(run: Run, lake: Lake) -> int:
    pages = lake.s3.get_paginator("list_objects_v2").paginate(Bucket=lake.bucket, Prefix="raw/")
    there = {item["Key"] for page in pages for item in page.get("Contents", [])}
    missing = sorted({page["raw"] for _, page in run.outputs("fetch")} - there)

    def put(key: str) -> None:
        lake.s3.put_object(
            Bucket=lake.bucket,
            Key=key,
            Body=(run.root / key).read_bytes(),
            ContentType="text/html; charset=utf-8",
            IfNoneMatch="*",  # S3 từ chối ghi đè, kể cả khi hai lượt nạp chạy cùng lúc.
        )

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(put, missing))
    return len(missing)


def _documents(run: Run) -> Iterator[dict]:
    """Mỗi văn bản một bản ghi, kể cả văn bản không gây ra thay đổi nào.

    Thiếu loại sau thì MERGE không biết văn bản đó đã hết gây ra những thay đổi từng ghi.
    """
    seen = json.loads((run.root / "state.json").read_text(encoding="utf-8"))["seen"]
    pages, parsed = dict(run.outputs("fetch")), dict(run.outputs("parse"))
    for doc_id, result in run.outputs("check"):
        if seen[doc_id]["checked"] > run.day.isoformat():
            continue  # Đã xử lý lại ở một ngày sau, nạp bản này sẽ đè kết quả mới bằng kết quả cũ.
        doc = Document.model_validate(parsed[doc_id])
        yield {
            "document_id": doc_id,
            "source_document": doc.number,
            "title": doc.title,
            "url": doc.url,
            "issued": doc.issued.isoformat(),
            "raw_key": pages[doc_id]["raw"],
            "effective_from": doc.effective_from and doc.effective_from.isoformat(),
            "effective_to": doc.effective_to and doc.effective_to.isoformat(),
            "events": [
                _event(event, doc, status)
                for status, events in (
                    ("accepted", result["accepted"]),
                    ("review", result["review"]),
                )
                for event in events
            ],
        }


def _event(saved: dict, doc: Document, status: str) -> dict:
    event = ChangeEvent.model_validate(saved)
    when = resolve_date(event.effective, doc)
    document, _, provision = event.target.partition("#")
    return {
        "source_provision": event.source,
        "action": event.action.value,
        "target": event.target,
        "target_document": document,
        "target_provision": provision or None,
        "effective_rule": event.effective.rule,
        "effective_from": when and when.isoformat(),
        "evidence": event.evidence,
        "status": status,
        "problems": saved.get("problems", []),
    }


def _merge(documents: list[dict], day: date, extractor: str, lake: Lake) -> None:
    lake.query(_create_table(lake, lake.table, _DOCUMENT | _EVENT))
    lake.query(_create_table(lake, lake.documents, _DOCUMENT | _IN_FORCE))
    if not documents:
        return
    load_id = uuid.uuid4().hex
    folder, staging = f"athena-results/staging/{load_id}/", f"staging_{load_id}"
    lines = "\n".join(json.dumps(d, ensure_ascii=False) for d in documents)
    lake.s3.put_object(Bucket=lake.bucket, Key=f"{folder}documents.json", Body=lines.encode())
    lake.query(_create_staging(staging, f"s3://{lake.bucket}/{folder}"))
    try:
        lake.query(_merge_sql(lake.table, staging, day, extractor))
        found = lake.query(
            f"SELECT count(*) FROM {lake.table} WHERE extractor = '{extractor}' "
            f"AND document_id IN (SELECT document_id FROM {staging})"
        )
        expected = sum(len(d["events"]) for d in documents)
        if int(found[-1][0]) != expected:
            raise LoadMismatch(f"bảng có {found[-1][0]} dòng, cần {expected}")
        lake.query(_merge_documents_sql(lake.documents, staging, day, extractor))
    finally:
        lake.query(f"DROP TABLE {staging}")


def _create_table(lake: Lake, name: str, columns: dict[str, str]) -> str:
    columns = columns | {"extractor": "string", "run_day": "date", "recorded_at": "timestamp"}
    return (
        f"CREATE TABLE IF NOT EXISTS {name} ({_typed(columns)}) "
        f"LOCATION 's3://{lake.bucket}/warehouse/{name}/' "
        "TBLPROPERTIES ('table_type' = 'ICEBERG', 'format' = 'parquet')"
    )


def _create_staging(name: str, location: str) -> str:
    # Ngày để dạng chữ ở bảng trung gian, rồi MERGE mới đổi sang kiểu ngày.
    document = _DOCUMENT | _IN_FORCE
    text = {c: "string" for c, kind in document.items() if kind == "date"}
    event = ",".join(f"{c}:{'string' if k == 'date' else k}" for c, k in _EVENT.items())
    return (
        f"CREATE EXTERNAL TABLE {name} ({_typed(document | text)}, "
        f"events array<struct<{event}>>) "
        f"ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe' LOCATION '{location}'"
    )


def _merge_sql(table: str, staging: str, day: date, extractor: str) -> str:
    kinds = _DOCUMENT | _EVENT
    # Athena trả mỗi phần tử của mảng thành một cột `e` chứa cả bản ghi, không tách sẵn thành cột.
    read = {c: c for c in _DOCUMENT} | {c: f"e.{c}" for c in _EVENT}
    fresh = ", ".join(
        f"CAST({read[c]} AS date) AS {c}" if kind == "date" else f"{read[c]} AS {c}"
        for c, kind in kinds.items()
    )
    columns = ", ".join(kinds)
    stamps = f"DATE '{day}', {_NOW}"
    changed = " OR ".join(f"t.{c} IS DISTINCT FROM s.{c}" for c in _CONTENT)
    return f"""
MERGE INTO {table} t
USING (
  WITH fresh AS (
    SELECT {fresh}
    FROM {staging} CROSS JOIN UNNEST(events) AS x (e)
  )
  SELECT {columns}, false AS gone FROM fresh
  UNION ALL
  SELECT {columns}, true AS gone FROM {table} old
  WHERE extractor = '{extractor}'
    AND document_id IN (SELECT document_id FROM {staging})
    AND NOT EXISTS (
      SELECT 1 FROM fresh
      WHERE fresh.document_id = old.document_id
        AND fresh.action = old.action AND fresh.target = old.target
    )
) s
ON t.extractor = '{extractor}' AND t.document_id = s.document_id
  AND t.action = s.action AND t.target = s.target
WHEN MATCHED AND s.gone THEN DELETE
WHEN MATCHED AND ({changed}) THEN UPDATE SET
  {", ".join(f"{c} = s.{c}" for c in _CONTENT)}, run_day = DATE '{day}', recorded_at = {_NOW}
WHEN NOT MATCHED THEN INSERT ({columns}, extractor, run_day, recorded_at)
  VALUES ({", ".join(f"s.{c}" for c in kinds)}, '{extractor}', {stamps})
"""


def _merge_documents_sql(table: str, staging: str, day: date, extractor: str) -> str:
    kinds = _DOCUMENT | _IN_FORCE
    fresh = ", ".join(
        f"CAST({c} AS date) AS {c}" if kind == "date" else c for c, kind in kinds.items()
    )
    columns = [*kinds, "extractor"]
    content = [c for c in columns if c != "document_id"]
    return f"""
MERGE INTO {table} t
USING (SELECT {fresh}, '{extractor}' AS extractor FROM {staging}) s
ON t.document_id = s.document_id
WHEN MATCHED AND ({" OR ".join(f"t.{c} IS DISTINCT FROM s.{c}" for c in content)}) THEN UPDATE SET
  {", ".join(f"{c} = s.{c}" for c in content)}, run_day = DATE '{day}', recorded_at = {_NOW}
WHEN NOT MATCHED THEN INSERT ({", ".join(columns)}, run_day, recorded_at)
  VALUES ({", ".join(f"s.{c}" for c in columns)}, DATE '{day}', {_NOW})
"""


def _typed(columns: dict[str, str]) -> str:
    return ", ".join(f"{name} {kind}" for name, kind in columns.items())
