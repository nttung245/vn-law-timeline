import hashlib
import io
import json

import pytest
from test_pipeline import DAY, NEXT, Site, page, run_day

from vnlaw import lake, pipeline
from vnlaw.changes import regex_baseline


class FakeClientError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    """Đủ giống S3 ở phần ghi có điều kiện: sai điều kiện thì từ chối, không ghi đè."""

    class exceptions:
        ClientError = FakeClientError
        NoSuchKey = type("NoSuchKey", (FakeClientError,), {})

    def __init__(self):
        self.objects = {}
        self.writes = []

    def etag(self, key):
        return hashlib.md5(self.objects[key]).hexdigest()

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise self.exceptions.NoSuchKey("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[Key]), "ETag": self.etag(Key)}

    def get_paginator(self, _):
        return self

    def paginate(self, Bucket, Prefix):
        keys = [k for k in self.objects if k.startswith(Prefix)]
        # Trang rỗng của S3 không có trường Contents.
        return [{}, {"Contents": [{"Key": k} for k in keys]}] if keys else [{}]

    def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None, **_):
        there = self.etag(Key) if Key in self.objects else None
        if (IfNoneMatch == "*" and there) or (IfMatch and IfMatch != there):
            raise FakeClientError("PreconditionFailed")
        self.objects[Key] = Body
        self.writes.append(Key)
        return {"ETag": self.etag(Key)}


class FakeAthena:
    """Trả lời câu đếm bằng số đặt trước, và có thể làm hỏng một loại câu lệnh."""

    def __init__(self, count=0, broken="không có"):
        self.count, self.broken, self.queries = count, broken, []

    def start_query_execution(self, QueryString, **_):
        self.queries.append(QueryString.strip())
        return {"QueryExecutionId": str(len(self.queries) - 1)}

    def get_query_execution(self, QueryExecutionId):
        failed = self.queries[int(QueryExecutionId)].startswith(self.broken)
        status = {"State": "FAILED", "StateChangeReason": "hỏng"} if failed else {}
        return {"QueryExecution": {"Status": {"State": "SUCCEEDED"} | status}}

    def get_query_results(self, QueryExecutionId):
        rows = [["_col0"], [str(self.count)]]
        data = [{"Data": [{"VarCharValue": v} for v in row]} for row in rows]
        return {"ResultSet": {"Rows": data}}


def warehouse(**athena):
    return lake.Lake(FakeS3(), FakeAthena(**athena), "kho", "db", "nhom", sleep=lambda _: None)


def staged(target):
    [body] = [v for k, v in target.s3.objects.items() if "/staging/" in k]
    return {d["document_id"]: d for d in map(json.loads, body.decode().splitlines())}


def test_a_day_is_staged_with_resolved_dates_and_split_targets(tmp_path):
    run_day(tmp_path, Site(a=(DAY, page()), b=(DAY, page("Điều 1. Phạm vi"))))
    target = warehouse(count=1)
    result = lake.load(tmp_path, DAY, target)
    assert result == {"raw_uploaded": 2, "documents": 2, "changes": 1}
    documents = staged(target)
    # Văn bản không có thay đổi vẫn phải có mặt, nếu không MERGE không xóa được dòng cũ của nó.
    assert documents["b"]["events"] == []
    [event] = documents["a"]["events"]
    assert (event["target_document"], event["target_provision"]) == (
        "128/2025/NĐ-CP",
        "dieu-15.khoan-7",
    )
    assert (event["status"], event["effective_from"]) == ("accepted", "2026-07-01")
    assert documents["a"]["raw_key"] in target.s3.objects
    assert (documents["a"]["effective_from"], documents["a"]["effective_to"]) == (
        "2026-07-01",
        None,
    )


def test_events_waiting_for_review_keep_their_problems(tmp_path):
    undated = page("Điều 1. Bãi bỏ Điều 5 Nghị định số 1/2020/NĐ-CP.").replace("effFrom", "khac")
    run_day(tmp_path, Site(a=(DAY, undated)))
    target = warehouse(count=1)
    lake.load(tmp_path, DAY, target)
    [event] = staged(target)["a"]["events"]
    assert (event["status"], event["effective_from"]) == ("review", None)
    assert event["problems"] == ["chưa biết ngày hiệu lực"]


def test_loading_again_never_overwrites_html(tmp_path):
    run_day(tmp_path, Site(a=(DAY, page())))
    target = warehouse(count=1)
    assert lake.load(tmp_path, DAY, target)["raw_uploaded"] == 1
    assert lake.load(tmp_path, DAY, target)["raw_uploaded"] == 0


def test_reloading_an_old_day_skips_documents_processed_later(tmp_path):
    site = Site(a=(DAY, page()), b=(DAY, page()))
    run_day(tmp_path, site)
    site.pages = {"a": (NEXT, page("Điều 1. Phạm vi"))}
    run_day(tmp_path, site, NEXT)
    target = warehouse(count=1)
    lake.load(tmp_path, DAY, target)
    assert list(staged(target)) == ["b"]


def test_an_unfinished_day_is_refused(tmp_path):
    steps = [s for s in pipeline.STEPS if s != "reconcile"]
    run_day(tmp_path, Site(a=(DAY, page())), steps=steps)
    target = warehouse()
    with pytest.raises(lake.Unfinished):
        lake.load(tmp_path, DAY, target)
    assert not target.s3.objects and not target.athena.queries


def test_a_wrong_row_count_is_reported_and_keeps_the_previous_extractor_in_use(tmp_path):
    run_day(tmp_path, Site(a=(DAY, page())))
    target = warehouse(count=0)
    with pytest.raises(lake.LoadMismatch):
        lake.load(tmp_path, DAY, target)
    assert not [q for q in target.athena.queries if q.startswith("MERGE INTO documents")]
    assert target.athena.queries[-1].startswith("DROP TABLE staging_")


def test_staging_is_dropped_even_when_the_merge_fails(tmp_path):
    run_day(tmp_path, Site(a=(DAY, page())))
    target = warehouse(broken="MERGE")
    with pytest.raises(lake.QueryFailed, match="hỏng"):
        lake.load(tmp_path, DAY, target)
    assert target.athena.queries[-1].startswith("DROP TABLE staging_")


@pytest.mark.parametrize("extractor", ["regex", "regex@1' OR '1'='1", ""])
def test_the_extractor_must_be_a_plain_name_and_version(tmp_path, extractor):
    run_day(tmp_path, Site(a=(DAY, page())))
    (tmp_path / f"runs/{DAY}/extractor.json").unlink()  # một ngày chạy từ trước
    with pytest.raises(ValueError, match="tên@phiên-bản"):
        lake.load(tmp_path, DAY, warehouse(), extractor)


def test_rows_carry_the_version_that_extracted_them(tmp_path):
    run_day(tmp_path, Site(a=(DAY, page())))
    target = warehouse(count=1)
    lake.load(tmp_path, DAY, target, "regex@khac")
    merges = [q for q in target.athena.queries if q.startswith("MERGE")]
    assert [m.split()[2] for m in merges] == ["change_events", "documents"]
    for merge in merges:
        assert regex_baseline.version() in merge and "regex@khac" not in merge
