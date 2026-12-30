"""Dựng một trang giống trang văn bản của vbpl.vn."""

import json
import unicodedata
from collections.abc import Callable

import pytest

from vnlaw.documents import Document
from vnlaw.ingest.parse import parse_page

URL = "https://vbpl.vn/van-ban/chi-tiet/thu--1"


def build_page(body: str, **meta: str) -> str:
    doc = {
        "docNum": "99/2026/NĐ-CP",
        "title": "Nghị định số 99/2026/NĐ-CP",
        "issueDate": "2026-05-01T00:00:00",
        "effFrom": "2026-07-01T00:00:00",
        "documentContent": {"id": "1", "content": "$2a"},
    } | meta
    info = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    chunks = [f'24:["$",null,{{"initialDoc":{info}}}]\n', f"2a:T{len(body.encode()):x},{body}25:[]"]
    pushes = [json.dumps([1, chunk], separators=(",", ":")) for chunk in chunks]
    scripts = [f"<script>self.__next_f.push({push})</script>" for push in pushes]
    return "<html>" + "".join(scripts) + "</html>"


def paragraph(text: str) -> str:
    """Đánh dấu một dòng như trang thật: điều, khoản, điểm, hoặc nội dung."""
    first = unicodedata.normalize("NFC", text).split(" ")[0]
    if first == "Điều":
        kind = "article"
    elif first[:-1].isdigit():
        kind = "clause"
    elif first.endswith(")"):
        kind = "item"
    else:
        kind = "content"
    return f'<p class="prov-{kind}"><span>{text}</span></p>'


@pytest.fixture
def make_doc() -> Callable[..., Document]:
    def make(*lines: str, **meta: str) -> Document:
        return parse_page(build_page("\n".join(map(paragraph, lines)), **meta), URL)

    return make
