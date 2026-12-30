import pytest

from vnlaw.changes.refs import Ref, parse_refs


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("khoản 7 Điều 15 và Phụ lục I", ["dieu-15.khoan-7", "phu-luc-i"]),
        (
            "điểm d, điểm đ khoản 3 Điều 11; điểm c khoản 2 Điều 17 và khoản 4 Điều 18",
            [
                "dieu-11.khoan-3.diem-d",
                "dieu-11.khoan-3.diem-dd",
                "dieu-17.khoan-2.diem-c",
                "dieu-18.khoan-4",
            ],
        ),
        (
            "điểm a khoản 1, điểm b khoản 2 Điều 5",
            ["dieu-5.khoan-1.diem-a", "dieu-5.khoan-2.diem-b"],
        ),
        ("khoản 1 và khoản 3 Điều 36", ["dieu-36.khoan-1", "dieu-36.khoan-3"]),
        ("các điều 5, 6 và 7", ["dieu-5", "dieu-6", "dieu-7"]),
        ("Điều 44a", ["dieu-44a"]),
        ("Mục 4a Chương II", ["chuong-ii.muc-4a"]),
        ("Mẫu số 07 và Mẫu số 08", ["mau-07", "mau-08"]),
        ("một số điểm của khoản 2 Điều 7", ["dieu-7.khoan-2"]),
        ("các điều kiện chung", []),
    ],
)
def test_parse_refs(text, expected):
    assert [r.id for r in parse_refs(text)] == expected


def test_missing_levels_come_from_the_parent_line():
    [ref] = parse_refs("điểm b")
    assert ref.id is None
    assert ref.within(Ref(dieu="7", khoan="2")).id == "dieu-7.khoan-2.diem-b"
