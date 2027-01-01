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


def test_a_heading_line_expires_every_document_listed_below_it(make_doc):  # 145/2020/NĐ-CP
    doc = make_doc(
        "Điều 114. Hiệu lực thi hành",
        "2. Kể từ ngày Nghị định này có hiệu lực thi hành, các Nghị định sau đây hết hiệu lực "
        "thi hành:",
        "a) Nghị định số 03/2014/NĐ-CP của Chính phủ quy định chi tiết một số điều của Bộ luật "
        "Lao động về việc làm;",
        "b) Nghị định số 05/2015/NĐ-CP của Chính phủ hướng dẫn Bộ luật Lao động; Nghị định số "
        "148/2018/NĐ-CP sửa đổi, bổ sung một số điều của Nghị định số 05/2015/NĐ-CP.",
        "3. Doanh nghiệp đã nộp hồ sơ theo Nghị định số 29/2019/NĐ-CP thì được tiếp tục.",
    )
    assert changes(doc) == [
        ("expire", "03/2014/NĐ-CP", "dieu-114.khoan-2.diem-a"),
        ("expire", "05/2015/NĐ-CP", "dieu-114.khoan-2.diem-b"),
        ("expire", "148/2018/NĐ-CP", "dieu-114.khoan-2.diem-b"),
    ]


def test_repealing_the_documents_listed_below(make_doc):
    doc = make_doc(
        "Điều 1. Bãi bỏ các văn bản sau đây:",
        "1. Thông tư số 1/2015/TT-BTC hướng dẫn Nghị định số 9/2014/NĐ-CP.",
        "2. Điều 3 Thông tư số 2/2016/TT-BTC.",
        "Điều 2. Thông tư số 7/2020/TT-BTC tiếp tục được áp dụng.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("expire", "1/2015/TT-BTC"),
        ("repeal", "2/2016/TT-BTC#dieu-3"),
    ]


def test_semicolons_join_one_list_before_or_after_the_verb(make_doc):  # 45/2013, 30/2013
    doc = make_doc(
        "Điều 26. Hiệu lực thi hành",
        "2. Nghị định số 195/CP về thời giờ làm việc; Nghị định số 110/2002/NĐ-CP sửa đổi, bổ sung "
        "một số điều của Nghị định số 06/CP; Điều 2 Nghị định số 81/2012/NĐ-CP sửa đổi, bổ sung "
        "một số điều của Nghị định số 68/2008/NĐ-CP và Nghị định số 109/2002/NĐ-CP hết hiệu lực "
        "thi hành.",
        "3. Nghị định này thay thế Thông tư số 21/2003/TT-BLĐTBXH hướng dẫn Nghị định số "
        "44/2003/NĐ-CP; Thông tư số 17/2009/TT-BLĐTBXH sửa đổi Thông tư số 21/2003/TT-BLĐTBXH.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("expire", "195/CP"),
        ("expire", "110/2002/NĐ-CP"),
        ("repeal", "81/2012/NĐ-CP#dieu-2"),
        ("expire", "21/2003/TT-BLĐTBXH"),
        ("expire", "17/2009/TT-BLĐTBXH"),
    ]


def test_amending_laws_named_in_passing_are_not_expired(make_doc):  # 59/2026/QH16
    doc = make_doc(
        "Điều 100. Hiệu lực thi hành",
        "3. Luật Ngân sách nhà nước số 89/2025/QH15 đã được sửa đổi, bổ sung một số điều theo "
        "Luật số 145/2025/QH15, Luật Đầu tư công số 58/2024/QH15 đã được sửa đổi, bổ sung một số "
        "điều theo Luật số 90/2025/QH15 và Luật số 135/2025/QH15 hết hiệu lực.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("expire", "89/2025/QH15"),
        ("expire", "58/2024/QH15"),
    ]


def test_a_name_that_mentions_another_document_does_not_hide_the_next(make_doc):  # 144/2017
    doc = make_doc(
        "Điều 20. Hiệu lực thi hành",
        "2. Nghị định này thay thế Nghị định số 14/2013/NĐ-CP sửa đổi, bổ sung một số điều của "
        "Nghị định số 07/2007/NĐ-CP ngày 12 tháng 01 năm 2007 của Chính phủ hướng dẫn Luật Trợ "
        "giúp pháp lý, Nghị định số 80/2015/NĐ-CP của Chính phủ và bãi bỏ Điều 2 Nghị định số "
        "05/2012/NĐ-CP.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("expire", "14/2013/NĐ-CP"),
        ("expire", "80/2015/NĐ-CP"),
        ("repeal", "05/2012/NĐ-CP#dieu-2"),
    ]


def test_repeal_in_the_middle_of_a_sentence(make_doc):  # 09/2017/TT-BCT, 06/2024/TT-BLĐTBXH
    doc = make_doc(
        "Điều 3. Hiệu lực thi hành",
        "1. Thông tư này có hiệu lực từ ngày 31 tháng 8 năm 2017 và bãi bỏ Thông tư số "
        "35/2009/TT-BCT.",
        "2. Kể từ ngày Thông tư này có hiệu lực, bãi bỏ các quy định sau:",
        "a) Khoản 3 Điều 3 Thông tư số 26/2016/TT-BLĐTBXH.",
        "b) Thông tư số 31/2016/TT-BLĐTBXH hướng dẫn quản lý lao động.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("expire", "35/2009/TT-BCT"),
        ("repeal", "26/2016/TT-BLĐTBXH#dieu-3.khoan-3"),
        ("expire", "31/2016/TT-BLĐTBXH"),
    ]


def test_numbers_inside_a_documents_name_are_not_changes(make_doc):  # 52/2013, 352/2025
    doc = make_doc(
        "Điều 11. Hiệu lực thi hành",
        "1. Thông tư này thay thế Thông tư số 203/2011/TT-BTC về lao động là người dân tộc theo "
        "Quyết định số 75/2010/QĐ-TTg của Thủ tướng Chính phủ.",
        "2. Nghị định số 23/2021/NĐ-CP quy định chi tiết khoản 3 Điều 37 và Điều 39 của Luật Việc "
        "làm số 38/2013/QH13 hết hiệu lực.",
        "3. Hồ sơ nộp theo Nghị định số 5/2010/NĐ-CP thì được tiếp tục; Nghị định số 6/2011/NĐ-CP "
        "hết hiệu lực.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("expire", "203/2011/TT-BTC"),
        ("expire", "23/2021/NĐ-CP"),
        ("expire", "6/2011/NĐ-CP"),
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
