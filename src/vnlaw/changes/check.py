"""Kiểm một thay đổi bằng code, không hỏi model."""

import re

from vnlaw.changes.schema import Action, ChangeEvent, resolve_date
from vnlaw.documents import DOC_NUMBER, Document

_LEVEL = r"(?:dieu|khoan|diem|muc|chuong|phu-luc|mau)-[\w.-]+?"
_PROVISION = re.compile(rf"{_LEVEL}(?:\.{_LEVEL})*")


def problems(event: ChangeEvent, doc: Document) -> list[str]:
    """Các lý do để đưa bản ghi cho người duyệt. Rỗng nghĩa là đạt."""
    found = []
    source = [p.text for p in doc.paragraphs if p.id == event.source]
    if not source:
        found.append(f"không có điều khoản nguồn {event.source}")
    elif not any(_flat(event.evidence) in _flat(text) for text in source):
        found.append("câu dẫn chứng không có nguyên văn trong điều khoản nguồn")

    number, _, provision = event.target.partition("#")
    if not DOC_NUMBER.fullmatch(number):
        found.append(f"số hiệu văn bản đích không hợp lệ: {number}")
    elif number == doc.number:
        found.append("văn bản tự sửa chính nó")
    if event.action is Action.EXPIRE and provision:
        found.append("expire chỉ dùng cho cả văn bản, một phần thì dùng repeal")
    if event.action is not Action.EXPIRE and not _PROVISION.fullmatch(provision):
        found.append(f"mã điều khoản đích không hợp lệ: {provision or '(trống)'}")

    when = resolve_date(event.effective, doc)
    if when is None:
        found.append("chưa biết ngày hiệu lực")
    elif when < doc.issued:
        found.append(f"có hiệu lực {when}, trước ngày ban hành {doc.issued}")
    return found


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()
