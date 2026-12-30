from datetime import date

import pytest

from vnlaw.changes.check import problems
from vnlaw.changes.gold import Gold, GoldError, draft, load_gold
from vnlaw.changes.schema import ChangeEvent, DaysAfterIssue, OnDate, resolve_date
from vnlaw.changes.score import Report

TEXT = "Bãi bỏ khoản 7 Điều 15 của Nghị định số 128/2025/NĐ-CP."


def event(**changes):
    values = {
        "source": "dieu-1",
        "action": "repeal",
        "target": "128/2025/NĐ-CP#dieu-15.khoan-7",
        "evidence": "Bãi bỏ khoản 7 Điều 15",
    }
    return ChangeEvent(**(values | changes))


@pytest.fixture
def doc(make_doc):
    return make_doc(f"Điều 1. {TEXT}")


def test_a_sound_event_has_no_problems(doc):
    assert problems(event(), doc) == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"evidence": "Bãi bỏ khoản 8 Điều 15"}, "nguyên văn"),
        ({"source": "dieu-9"}, "không có điều khoản nguồn"),
        ({"target": "Nghị định 128#dieu-15"}, "số hiệu"),
        ({"target": "99/2026/NĐ-CP#dieu-1"}, "tự sửa chính nó"),
        ({"target": "128/2025/NĐ-CP"}, "mã điều khoản đích"),
        ({"target": "128/2025/NĐ-CP#Điều 15"}, "mã điều khoản đích"),
        ({"action": "expire"}, "expire chỉ dùng"),
        ({"effective": OnDate(date=date(2020, 1, 1))}, "trước ngày ban hành"),
    ],
)
def test_problems_are_caught(doc, change, reason):
    assert any(reason in p for p in problems(event(**change), doc))


def test_dates_are_computed_by_code(doc):
    assert resolve_date(event().effective, doc) == date(2026, 7, 1)
    assert resolve_date(DaysAfterIssue(days=45), doc) == date(2026, 6, 15)


def gold(tmp_path, text) -> Gold:
    path = tmp_path / "nhan.txt"
    path.write_text(text, encoding="utf-8")
    return load_gold(path)


def test_gold_file(tmp_path):
    result = gold(
        tmp_path,
        "// ghi chú\nreviewed: yes\ntarget: 1/2020/NĐ-CP\n\n"
        "amend #dieu-1 dieu-2 // ghi chú\nexpire 2/2020/NĐ-CP dieu-3 2026-01-01\n",
    )
    assert result.reviewed
    assert [(c.target, c.on) for c in result.changes] == [
        ("1/2020/NĐ-CP#dieu-1", None),
        ("2/2020/NĐ-CP", date(2026, 1, 1)),
    ]


@pytest.mark.parametrize("line", ["amend #dieu-1 dieu-2", "sua 1/2020/NĐ-CP dieu-2", "amend x"])
def test_bad_gold_lines_name_the_line(tmp_path, line):
    with pytest.raises(GoldError, match=r"nhan\.txt:1"):
        gold(tmp_path, line)


def test_a_draft_is_unreviewed_and_suggests_nothing(tmp_path, doc):
    result = gold(tmp_path, draft(doc))
    assert (result.reviewed, result.changes) == (False, [])


def test_score_needs_action_target_and_date_all_right(tmp_path, doc):
    want = gold(tmp_path, "repeal 128/2025/NĐ-CP#dieu-15.khoan-7 dieu-1")
    report = Report()
    report.add(doc, want, [event()])
    report.add(doc, want, [event(effective=OnDate(date=date(2027, 1, 1)))])
    report.add(doc, Gold(reviewed=True, changes=[]), [event()])
    assert (report.total.correct, report.total.extra, report.total.missed) == (1, 2, 1)
    assert (report.exact_documents, report.unchanged, report.false_alarms) == (1, 1, 1)
    assert report.total.f1 == pytest.approx(0.4)
