"""Câu chữ lấy từ văn bản thật; số hiệu nguồn ghi ở mỗi test."""

import pytest

from vnlaw.changes.check import problems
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


def test_repealing_a_lettered_form_does_not_end_the_whole_circular(make_doc):  # 17/2026/TT-BTP
    doc = make_doc(
        "Điều 7. Thay thế một số cụm từ và một số biểu mẫu của Thông tư số 05/2025/TT-BTP như sau:",
        "3. Thay thế Mẫu TP-CC-33 và Mẫu TP-CC-34 ban hành kèm theo Thông tư số 05/2025/TT-BTP "
        "bằng Mẫu TP-CC-33-sđ và Mẫu TP-CC-34-sđ tại Phụ lục ban hành kèm theo Thông tư này.",
        "Điều 8. Bãi bỏ các quy định có liên quan sau đây:",
        "Bãi bỏ Mẫu TP-CC-35 ban hành kèm theo Thông tư số 05/2025/TT-BTP.",
    )
    assert changes(doc) == [
        ("amend", "05/2025/TT-BTP#mau-tp-cc-33", "dieu-7.khoan-3"),
        ("amend", "05/2025/TT-BTP#mau-tp-cc-34", "dieu-7.khoan-3"),
        ("repeal", "05/2025/TT-BTP#mau-tp-cc-35", "dieu-8"),
    ]


def test_an_unreadable_part_goes_to_review_instead_of_ending_the_document(make_doc):
    doc = make_doc(
        "Điều 1. Hiệu lực thi hành",
        "1. Bãi bỏ Danh mục vị trí việc làm ban hành kèm theo Thông tư số 1/2020/TT-BNV.",
        "2. Bãi bỏ Thông tư số 2/2020/TT-BNV của Bộ trưởng Bộ Nội vụ và Thông tư số 3/2020/TT-BNV.",
    )
    assert changes(doc) == [
        ("repeal", "1/2020/TT-BNV", "dieu-1.khoan-1"),
        ("expire", "2/2020/TT-BNV", "dieu-1.khoan-2"),
        ("expire", "3/2020/TT-BNV", "dieu-1.khoan-2"),
    ]
    assert problems(extract(doc)[0], doc) == ["mã điều khoản đích không hợp lệ: (trống)"]


def test_a_chapter_title_switches_to_another_document(make_doc):  # 17/2026/TT-BTP, 18/2026/NĐ-CP
    doc = make_doc(
        "Điều 1. Sửa đổi, bổ sung một số điều của Thông tư số 05/2025/TT-BTP",
        "1. Sửa đổi, bổ sung Điều 23 như sau:",
        "Chương II",
        "SỬA ĐỔI, BỔ SUNG MỘT SỐ ĐIỀU CỦA THÔNG TƯ SỐ 06/2025/TT-BTP NGÀY 15 THÁNG 5 NĂM 2025",
        "Điều 9. Sửa đổi, bổ sung khoản 2 Điều 15 như sau:",
        "Chương III",
        "SỬA ĐỔI, BỔ SUNG CÁC NGHỊ ĐỊNH TRONG",
        "LĨNH VỰC THI HÀNH ÁN DÂN SỰ",
        "Điều 10. Sửa đổi, bổ sung Điều 9 Nghị định số 55/2019/NĐ-CP như sau:",
        "Điều 11. Sửa đổi, bổ sung Điều 3 như sau:",
    )
    assert changes(doc) == [
        ("amend", "05/2025/TT-BTP#dieu-23", "dieu-1.khoan-1"),
        ("amend", "06/2025/TT-BTP#dieu-15.khoan-2", "dieu-9"),
        ("amend", "55/2019/NĐ-CP#dieu-9", "dieu-10"),
        # Điều 11 không nói sửa văn bản nào, nên không được đoán là thông tư ở chương trước.
    ]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "Sửa đổi, bổ sung khoản 8 Điều 25 được sửa đổi, bổ sung bởi khoản 1 Điều 2 "
            "Thông tư số 18/2025/TT-BTC",
            [("amend", "96/2020/TT-BTC#dieu-25.khoan-8")],
        ),
        (
            "Bổ sung khoản 1a vào sau khoản 1 Điều 9a được bổ sung bởi khoản 2 Điều 1 "
            "Thông tư số 68/2024/TT-BTC",
            [("insert", "96/2020/TT-BTC#dieu-9a.khoan-1a")],
        ),
        (
            "Bãi bỏ khoản 1 Điều 2 được sửa đổi bởi Thông tư số 18/2025/TT-BTC; khoản 3 Điều 5.",
            [
                ("repeal", "96/2020/TT-BTC#dieu-2.khoan-1"),
                ("repeal", "96/2020/TT-BTC#dieu-5.khoan-3"),
            ],
        ),
    ],
)
def test_the_document_that_amended_a_provision_before_is_not_the_target(make_doc, line, expected):
    # 08/2026/TT-BTC
    doc = make_doc("Điều 1. Sửa đổi một số điều của Thông tư số 96/2020/TT-BTC", f"1. {line}")
    assert [c[:2] for c in changes(doc)] == expected


def test_a_form_code_is_not_a_document_number(make_doc):  # 04/2026/TT-BNG
    doc = make_doc(
        "Điều 1. Sửa đổi một số điều của Thông tư số 01/2011/TT-BNG",
        "1. Thay thế mẫu Đơn xin phép mang thi hài về chôn cất tại địa phương (Mẫu số 02/NG-LS)",
    )
    assert [c[:2] for c in changes(doc)] == [("amend", "01/2011/TT-BNG#mau-02")]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (  # 119/2026/TT-BTC
            "Bãi bỏ công thức tính “10 = 2 + 4 - 6” thuộc cột 10 mẫu Báo cáo các dự án (Mẫu B03-Q) "
            "tại Phụ lục 4 ban hành kèm theo Thông tư số 109/2018/TT-BTC.",
            ["109/2018/TT-BTC#phu-luc-4"],
        ),
        (  # 82/2026/TT-BCT
            "Bãi bỏ các cụm từ sau: “(mã số 21.187)” tại điểm a khoản 1 Điều 10 của Thông tư số "
            "02/2022/TT-BCT.",
            ["02/2022/TT-BCT#dieu-10.khoan-1.diem-a"],
        ),
    ],
)
def test_removing_some_words_does_not_repeal_what_contains_them(make_doc, line, expected):
    doc = make_doc("Điều 1. Hiệu lực thi hành", f"1. {line}")
    assert [c[:2] for c in changes(doc)] == [("replace_text", t) for t in expected]


def test_a_number_split_by_a_stray_space_is_read_whole(make_doc):  # 08/2026/TT-BTC
    doc = make_doc("Điều 3. Thay thế Phụ lục XVII kèm theo Thông tư số 96/2020/TT- BTC.")
    assert [c[:2] for c in changes(doc)] == [("amend", "96/2020/TT-BTC#phu-luc-xvii")]


def test_replacing_old_wording_is_an_amendment_not_a_repeal(make_doc):  # 81/2012/NĐ-CP
    doc = make_doc(
        "Điều 1. Sửa đổi, bổ sung một số điều của Nghị định số 68/2008/NĐ-CP",
        "1. Điều 16 được sửa đổi, bổ sung như sau:",
        "2. Điều 17 sửa đổi, bổ sung như sau:",
        "3. Khoản 3 và Khoản 4 Điều 20 được sửa đổi, bổ sung như sau:",
        "4. Điều 20a được bổ sung như sau:",
        "Điều 2. Điểm b Khoản 3 Điều 5 của Nghị định số 195/CP được sửa đổi, bổ sung tại Khoản 2 "
        "Điều 1 của Nghị định số 109/2002/NĐ-CP được sửa đổi, bổ sung như sau:",
        "Điều 3. Hiệu lực thi hành",
        "2. Bãi bỏ các Điều 16, Điều 17, Khoản 3 và 4 Điều 20, Điều 30 tại Nghị định số "
        "68/2008/NĐ-CP và Điểm b Khoản 3 Điều 5 của Nghị định số 195/CP được sửa đổi, bổ sung "
        "tại Khoản 2 Điều 1 của Nghị định số 109/2002/NĐ-CP đã được sửa đổi, bổ sung tại Nghị "
        "định này.",
    )
    assert changes(doc) == [
        ("amend", "68/2008/NĐ-CP#dieu-16", "dieu-1.khoan-1"),
        ("amend", "68/2008/NĐ-CP#dieu-17", "dieu-1.khoan-2"),
        ("amend", "68/2008/NĐ-CP#dieu-20.khoan-3", "dieu-1.khoan-3"),
        ("amend", "68/2008/NĐ-CP#dieu-20.khoan-4", "dieu-1.khoan-3"),
        ("insert", "68/2008/NĐ-CP#dieu-20a", "dieu-1.khoan-4"),
        ("amend", "195/CP#dieu-5.khoan-3.diem-b", "dieu-2"),
        # Điều 30 không được sửa ở đâu trong văn bản này, nên đúng là bị bãi bỏ.
        ("repeal", "68/2008/NĐ-CP#dieu-30", "dieu-3.khoan-2"),
    ]


def test_one_repeal_order_may_name_parts_of_several_documents(make_doc):  # 409/2026/NĐ-CP
    doc = make_doc(
        "Điều 33. Hiệu lực thi hành",
        "3. Bãi bỏ Điều 26 và Điều 40 của Nghị định số 121/2025/NĐ-CP ngày 11 tháng 6 năm 2025 của "
        "Chính phủ quy định về phân quyền, phân cấp trong lĩnh vực quản lý nhà nước của Bộ Tư "
        "pháp, điểm b khoản 2 Điều 17 của Nghị định số 18/2026/NĐ-CP ngày 14 tháng 01 năm 2026.",
    )
    assert [c[:2] for c in changes(doc)] == [
        ("repeal", "121/2025/NĐ-CP#dieu-26"),
        ("repeal", "121/2025/NĐ-CP#dieu-40"),
        ("repeal", "18/2026/NĐ-CP#dieu-17.khoan-2.diem-b"),
    ]
