"""Câu chữ lấy từ văn bản thật; số hiệu nguồn ghi ở mỗi test."""

import pytest

from vnlaw.changes.regex_baseline import extract


def changes(doc):
    return [(e.action.value, e.target, e.source) for e in extract(doc)]


def test_change_hidden_in_an_unrelated_decree(make_doc):  # 293/2025/NĐ-CP
    doc = make_doc(
        "Điều 5. Hiệu lực và trách nhiệm thi hành",
        "1. Nghị định này có hiệu lực thi hành từ ngày 01 tháng 01 năm 2026.",
        "2. Nghị định số 74/2024/NĐ-CP ngày 30 tháng 6 năm 2024 hết hiệu lực kể từ ngày "
        "Nghị định này có hiệu lực thi hành.",
        "3. Bãi bỏ khoản 7 Điều 15 và Phụ lục I kèm theo của Nghị định số 128/2025/NĐ-CP.",
    )
    assert changes(doc) == [
        ("expire", "74/2024/NĐ-CP", "dieu-5.khoan-2"),
        ("repeal", "128/2025/NĐ-CP#dieu-15.khoan-7", "dieu-5.khoan-3"),
        ("repeal", "128/2025/NĐ-CP#phu-luc-i", "dieu-5.khoan-3"),
    ]


def test_points_inherit_clause_article_and_named_law(make_doc):  # 57/2026/QH16
    doc = make_doc(
        "Căn cứ Luật An toàn, vệ sinh lao động số 84/2015/QH13;",
        "Điều 1. Sửa đổi, bổ sung một số điều của Luật An toàn, vệ sinh lao động",
        "2. Sửa đổi, bổ sung một số điểm của khoản 2 Điều 7 như sau:",
        "a) Sửa đổi, bổ sung điểm b như sau:",
        "4. Sửa đổi, bổ sung một số khoản của Điều 12 như sau:",
        "a) Bổ sung khoản 1a vào sau khoản 1 như sau:",
        "18. Bổ sung khoản 3a vào sau khoản 3 Điều 82 như sau:",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("amend", "84/2015/QH13#dieu-7.khoan-2.diem-b"),
        ("insert", "84/2015/QH13#dieu-12.khoan-1a"),
        ("insert", "84/2015/QH13#dieu-82.khoan-3a"),
    ]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (  # 19/2026/TT-BYT
            "Thay thế cụm từ “Sở Lao động” thành cụm từ “Điều 9” tại điểm b khoản 4 Điều 2.",
            [("replace_text", "#dieu-2.khoan-4.diem-b")],
        ),
        ("Bãi bỏ cụm từ “thu hồi giấy phép” tại Điều 3.", [("replace_text", "#dieu-3")]),
        ("Bãi bỏ Chương IV.", [("repeal", "#chuong-iv")]),
        ("Bổ sung Điều 44a sau Điều 44 như sau:", [("insert", "#dieu-44a")]),
        ("Thay thế Mẫu số 05 bằng Phụ lục I ban hành kèm theo.", [("amend", "#mau-05")]),
    ],
)
def test_commands(make_doc, line, expected):
    doc = make_doc("Điều 1. Sửa đổi một số điều của Thông tư số 01/2019/TT-BYT", f"1. {line}")
    assert [(a, t) for a, t, _ in changes(doc)] == [(a, "01/2019/TT-BYT" + t) for a, t in expected]


def test_whole_and_partial_expiry_in_one_sentence(make_doc):  # 424/2026/NĐ-CP
    doc = make_doc(
        "Điều 8. Hiệu lực thi hành",
        "2. Nghị định số 58/2020/NĐ-CP và khoản 2 Điều 43 Nghị định số 158/2025/NĐ-CP hết hiệu lực "
        "thi hành từ khi Nghị định này có hiệu lực thi hành.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("expire", "58/2020/NĐ-CP"),
        ("repeal", "158/2025/NĐ-CP#dieu-43.khoan-2"),
    ]


def test_repealing_a_document_whose_name_says_mot_so_dieu(make_doc):  # 18/2018/TT-BLĐTBXH
    doc = make_doc(
        "Điều 6. Bãi bỏ Thông tư số 23/2013/TT-BLĐTBXH hướng dẫn một số điều "
        "của Nghị định số 73/2012/NĐ-CP"
    )
    assert changes(doc) == [("expire", "23/2013/TT-BLĐTBXH", "dieu-6")]


def test_transitional_rules_and_new_wording_are_not_changes(make_doc):
    doc = make_doc(
        "Điều 1. Sửa đổi Điều 41 Nghị định số 174/2024/NĐ-CP như sau:",
        "“Điều 41. Thẩm quyền",
        "1. Bãi bỏ Điều 7 Nghị định số 1/2020/NĐ-CP.”.",
        "Điều 2. Hồ sơ đã nộp thì tiếp tục thực hiện theo Nghị định số 34/2025/NĐ-CP.",
    )
    assert changes(doc) == [("amend", "174/2024/NĐ-CP#dieu-41", "dieu-1")]
