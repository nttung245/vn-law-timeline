import unicodedata
from datetime import date

import pytest
from conftest import URL, build_page

from vnlaw.ingest.parse import ParseError, parse_page


def ids(doc):
    return [(p.id, p.kind) for p in doc.paragraphs]


def test_reads_metadata(make_doc):
    doc = make_doc("Điều 1. Phạm vi", effTo="2027-01-01T00:00:00")
    assert doc.number == "99/2026/NĐ-CP"
    assert doc.slug == "99-2026-nd-cp"
    assert (doc.issued, doc.effective_from) == (date(2026, 5, 1), date(2026, 7, 1))
    assert doc.effective_to == date(2027, 1, 1)


def test_nests_articles_clauses_and_points(make_doc):
    doc = make_doc("Căn cứ Luật", "Điều 1. A", "1. B", "a) C", "đ) D", "2. E", "Điều 2. F", "G")
    assert ids(doc) == [
        ("", "preamble"),
        ("dieu-1", "article"),
        ("dieu-1.khoan-1", "clause"),
        ("dieu-1.khoan-1.diem-a", "item"),
        ("dieu-1.khoan-1.diem-dd", "item"),
        ("dieu-1.khoan-2", "clause"),
        ("dieu-2", "article"),
        ("dieu-2", "content"),
    ]


def test_quoted_text_does_not_become_provisions(make_doc):
    doc = make_doc(
        "Điều 1. Sửa đổi Điều 41 như sau:", "“Điều 41. Mới", "1. Khoản mới.”.", "Điều 2. Thi hành"
    )
    assert [(p.id, p.quoted) for p in doc.paragraphs] == [
        ("dieu-1", False),
        ("dieu-1", True),
        ("dieu-1", True),
        ("dieu-2", False),
    ]


def test_signature_and_annex_leave_the_last_article(make_doc):
    doc = make_doc("Điều 1. A", "Nơi nhận:", "Mẫu biên bản")
    assert [p.kind for p in doc.paragraphs] == ["article", "annex", "annex"]
    assert [p.text for p in doc.body] == ["Điều 1. A"]


def test_unmarked_old_pages_fall_back_to_numbering():
    body = "<p>QUYẾT ĐỊNH</p><p>Điều 1: Nay điều chỉnh</p><p>1. Bộ Nội vụ</p><p>- Phụ trách</p>"
    doc = parse_page(build_page(body), URL)
    assert ids(doc) == [
        ("", "preamble"),
        ("dieu-1", "article"),
        ("dieu-1.khoan-1", "clause"),
        ("dieu-1.khoan-1", "content"),
    ]


def test_text_is_normalized_so_regexes_match(make_doc):
    doc = make_doc(unicodedata.normalize("NFD", "Điều 1. Sửa đổi"))
    assert doc.paragraphs[0].text == "Điều 1. Sửa đổi"


@pytest.mark.parametrize("html", ["<html></html>", build_page("<p>Không có điều nào</p>")])
def test_unexpected_page_is_an_error_not_an_empty_document(html):
    with pytest.raises(ParseError):
        parse_page(html, URL)
