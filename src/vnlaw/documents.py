"""Văn bản đã tách thành từng đoạn, mỗi đoạn biết mình thuộc điều khoản nào."""

import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Kind = Literal["preamble", "article", "clause", "item", "content", "annex"]

# 293/2025/NĐ-CP, 55/2026/QĐ-TTg, 45/2019/QH14, và số hiệu cũ không có năm: 2099/QĐ-TTg
DOC_NUMBER = re.compile(r"\b\d+/(?:\d{4}/)?[A-ZĐ]\w*(?:-\w+)*")


class Paragraph(BaseModel):
    id: str
    """Mã điều khoản chứa đoạn này, ví dụ `dieu-5.khoan-3`. Rỗng ở phần mở đầu và phụ lục."""
    kind: Kind
    text: str
    quoted: bool = False
    """Đúng khi đoạn là lời văn mới được trích trong ngoặc kép, không phải lệnh sửa đổi."""


class Document(BaseModel):
    number: str
    title: str
    url: str
    issued: date
    effective_from: date | None
    effective_to: date | None
    paragraphs: list[Paragraph]

    @property
    def body(self) -> list[Paragraph]:
        """Các điều khoản, bỏ phần mở đầu, chữ ký và phụ lục."""
        return [p for p in self.paragraphs if p.kind not in ("preamble", "annex")]

    @property
    def slug(self) -> str:
        return slugify(self.number)


def slugify(number: str) -> str:
    """`293/2025/NĐ-CP` thành `293-2025-nd-cp`, dùng làm tên file."""
    return re.sub(r"[^a-z0-9]+", "-", fold(number)).strip("-")


def fold(text: str) -> str:
    """Chữ thường, bỏ dấu."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def label(level: str, value: str) -> str:
    """Một nấc trong mã điều khoản.

    Điểm "đ" ghi là `diem-dd`, vì bảng chữ cái luật có cả "d" lẫn "đ" và bỏ dấu sẽ làm
    hai điểm khác nhau trùng mã.
    """
    return f"{level}-{value.lower().replace('đ', 'dd')}"


def load(path: Path) -> Document:
    return Document.model_validate_json(path.read_text(encoding="utf-8"))


def save(doc: Document, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{doc.slug}.json"
    path.write_text(doc.model_dump_json(indent=1) + "\n", encoding="utf-8")
    return path
