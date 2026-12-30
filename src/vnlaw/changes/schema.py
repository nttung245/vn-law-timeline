"""Một thay đổi mà văn bản này gây ra cho văn bản khác."""

from datetime import date, timedelta
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from vnlaw.documents import Document


class Action(StrEnum):
    AMEND = "amend"
    """Thay lời văn của điều khoản đã có: "Sửa đổi, bổ sung Điều 41 như sau"."""
    INSERT = "insert"
    """Thêm điều khoản mới: "Bổ sung Điều 44a vào sau Điều 44"."""
    REPLACE_TEXT = "replace_text"
    """Thay hoặc bỏ một cụm từ, phần còn lại giữ nguyên."""
    REPEAL = "repeal"
    """Bãi bỏ một phần của văn bản."""
    EXPIRE = "expire"
    """Cả văn bản hết hiệu lực."""


class SameAsSource(BaseModel):
    """Có hiệu lực cùng ngày với văn bản nguồn."""

    rule: Literal["same_as_source"] = "same_as_source"


class OnDate(BaseModel):
    """Văn bản ghi rõ một ngày riêng cho thay đổi này."""

    rule: Literal["on_date"] = "on_date"
    date: date


class DaysAfterIssue(BaseModel):
    """Văn bản tính từ ngày ký: "sau 45 ngày kể từ ngày ký"."""

    rule: Literal["days_after_issue"] = "days_after_issue"
    days: int


Effective = Annotated[SameAsSource | OnDate | DaysAfterIssue, Field(discriminator="rule")]


class ChangeEvent(BaseModel):
    source: str
    """Điều khoản ra lệnh thay đổi, ví dụ `dieu-5.khoan-3`."""
    action: Action
    target: str
    """Văn bản đích, kèm mã điều khoản sau dấu `#` nếu chỉ đổi một phần."""
    effective: Effective = Field(default_factory=SameAsSource)
    evidence: str
    """Trích nguyên văn từ văn bản nguồn."""


def resolve_date(effective: Effective, doc: Document) -> date | None:
    """Tính ngày từ quy tắc. Model chỉ chép quy tắc, không tự tính."""
    match effective:
        case OnDate():
            return effective.date
        case DaysAfterIssue():
            return doc.issued + timedelta(days=effective.days)
        case _:
            return doc.effective_from
