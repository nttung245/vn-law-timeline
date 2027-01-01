import json
from datetime import date

import httpx
import pytest
from conftest import build_page, paragraph

from vnlaw import pipeline
from vnlaw.ingest.vbpl import Entry

DAY = date(2026, 12, 31)
NEXT = date(2027, 1, 1)
REPEAL = ("Điều 1. Bãi bỏ khoản 7 Điều 15 Nghị định số 128/2025/NĐ-CP.",)


def page(*lines, number="99/2026/NĐ-CP"):
    return build_page("\n".join(map(paragraph, lines or REPEAL)), docNum=number)


class Site:
    """vbpl.vn giả: mã văn bản → (ngày sửa, HTML hoặc lỗi)."""

    def __init__(self, **pages):
        self.pages = pages
        self.requests = []

    def entries(self):
        return [Entry(f"https://vbpl.vn/van-ban/x--{i}", m) for i, (m, _) in self.pages.items()]

    def get(self, url):
        doc_id = url.rsplit("--")[-1]
        self.requests.append(doc_id)
        content = self.pages[doc_id][1]
        if isinstance(content, BaseException):
            raise content
        return content


def run_day(root, site, day=DAY, steps=tuple(pipeline.STEPS)):
    for step in steps:
        result = pipeline.run(step, day, root, site)
    return result


def published(root):
    paths = [root / "state.json", *root.glob("changes/*"), *root.glob("review/*")]
    return {p.relative_to(root): p.read_bytes() for p in paths}


def test_a_day_ends_with_published_changes(tmp_path):
    summary = run_day(tmp_path, Site(a=(DAY, page())))
    assert (summary["found"], summary["done"], summary["changes"]) == (1, 1, 1)
    saved = json.loads((tmp_path / "changes/a.json").read_text())
    assert saved["number"] == "99/2026/NĐ-CP"
    assert [e["target"] for e in saved["events"]] == ["128/2025/NĐ-CP#dieu-15.khoan-7"]


def test_running_a_day_twice_changes_nothing(tmp_path):
    site = Site(a=(DAY, page()), b=(DAY, page("Điều 1. Phạm vi")))
    first = run_day(tmp_path, site)
    before, requests = published(tmp_path), list(site.requests)
    site.pages["c"] = (DAY, page())  # Xuất hiện sau khi danh sách của ngày đã chốt.
    assert run_day(tmp_path, site) == first
    assert published(tmp_path) == before
    assert site.requests == requests


def test_a_killed_pod_resumes_where_it_stopped(tmp_path):
    site = Site(a=(DAY, page()), b=(DAY, KeyboardInterrupt()), c=(DAY, page()))
    pipeline.run("find", DAY, tmp_path, site)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run("fetch", DAY, tmp_path, site)
    site.pages["b"] = (DAY, page())
    summary = run_day(tmp_path, site)
    assert summary["done"] == 3
    assert site.requests == ["a", "b", "b", "c"]


def test_one_bad_document_does_not_sink_the_others(tmp_path):
    site = Site(
        good=(DAY, page()),
        broken=(DAY, "<html>trang lỗi</html>"),
        scanned=(DAY, page().replace("2a:T", "zz:T")),
        missing=(DAY, httpx.ConnectError("mất mạng")),
    )
    summary = run_day(tmp_path, site)
    assert summary["found"] == 4
    outcomes = ("done", "unreadable", "no_text", "not_fetched")
    assert [summary[k] for k in outcomes] == [1, 1, 1, 1]
    failures = json.loads((tmp_path / "runs/2026-12-31/summary.json").read_text())["failures"]
    assert failures["missing"] == "ConnectError: mất mạng"


def test_suspicious_changes_wait_for_a_person(tmp_path):
    early = page("Điều 1. Bãi bỏ Điều 5 Nghị định số 1/2020/NĐ-CP.").replace(
        "2026-07-01T00", "2020-01-01T00"
    )
    assert run_day(tmp_path, Site(a=(DAY, early)))["review"] == 1
    assert not (tmp_path / "changes/a.json").exists()
    [event] = json.loads((tmp_path / "review/a.json").read_text())["events"]
    assert "trước ngày ban hành" in event["problems"][0]


def test_next_day_takes_only_what_is_new(tmp_path):
    yesterday = date(2026, 12, 30)
    site = Site(
        old=(date(2020, 1, 1), page()),
        settled=(yesterday, page()),
        today=(DAY, page()),
        offline=(yesterday, httpx.ConnectError("mất mạng")),
    )
    assert run_day(tmp_path, site)["found"] == 3
    site.requests.clear()
    run_day(tmp_path, site, NEXT)
    # `today` có thể còn bị sửa tiếp trong hôm qua; `offline` chưa tải được nên thử lại.
    assert sorted(site.requests) == ["offline", "today"]
    site.requests.clear()
    site.pages["settled"] = (date(2027, 1, 2), page())
    run_day(tmp_path, site, date(2027, 1, 2))
    assert sorted(site.requests) == ["offline", "settled"]


def test_a_document_that_no_longer_changes_anything_is_withdrawn(tmp_path):
    site = Site(a=(DAY, page()))
    run_day(tmp_path, site)
    site.pages["a"] = (NEXT, page("Điều 1. Phạm vi"))
    run_day(tmp_path, site, NEXT)
    assert not (tmp_path / "changes/a.json").exists()
    assert len(list((tmp_path / "raw/a").iterdir())) == 2


def test_stops_when_the_site_is_down(tmp_path):
    site = Site(**{f"d{i}": (DAY, httpx.ConnectError("sập")) for i in range(9)})
    pipeline.run("find", DAY, tmp_path, site)
    with pytest.raises(pipeline.SourceDown):
        pipeline.run("fetch", DAY, tmp_path, site)
    assert len(site.requests) == pipeline.MAX_CONSECUTIVE_FAILURES


def test_a_redesigned_site_is_not_remembered_as_processed(tmp_path):
    site = Site(**{f"d{i}": (DAY, "<html>giao diện mới</html>") for i in range(6)})
    with pytest.raises(pipeline.SourceChanged):
        run_day(tmp_path, site)
    assert json.loads((tmp_path / "state.json").read_text())["seen"] == {}


def test_a_document_without_an_outcome_fails_the_run(tmp_path):
    site = Site(a=(DAY, page()), b=(DAY, page()))
    run_day(tmp_path, site, steps=("find", "fetch", "parse", "extract", "check"))
    (tmp_path / "runs/2026-12-31/check/b.json").unlink()
    with pytest.raises(pipeline.LostDocuments, match="b"):
        pipeline.run("reconcile", DAY, tmp_path, site)


def test_rerunning_an_old_day_keeps_newer_results(tmp_path):
    site = Site(a=(DAY, page()))
    run_day(tmp_path, site)
    site.pages["a"] = (NEXT, page("Điều 1. Bãi bỏ Điều 9 Nghị định số 1/2020/NĐ-CP."))
    run_day(tmp_path, site, NEXT)
    after = published(tmp_path)
    run_day(tmp_path, site, DAY)
    assert published(tmp_path) == after
