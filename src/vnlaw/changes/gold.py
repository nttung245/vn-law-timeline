"""Nhãn viết tay, mỗi dòng một thay đổi.

    reviewed: yes
    target: 174/2024/NĐ-CP

    amend   #dieu-41        dieu-1
    insert  #dieu-44a       dieu-4
    expire  74/2024/NĐ-CP   dieu-5.khoan-2   2026-01-01

Ba cột là hành động, đích, nguồn. Cột thứ tư là ngày, chỉ ghi khi khác ngày hiệu lực của văn
bản. Đích bắt đầu bằng `#` thì thuộc văn bản ở dòng `target`.
"""

from datetime import date
from pathlib import Path

from pydantic import BaseModel

from vnlaw.changes.schema import Action
from vnlaw.documents import Document


class GoldError(Exception):
    pass


class GoldChange(BaseModel):
    action: Action
    target: str
    source: str
    on: date | None = None


class Gold(BaseModel):
    reviewed: bool
    changes: list[GoldChange]


def load_gold(path: Path) -> Gold:
    reviewed, default = False, ""
    changes = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("//")[0].strip()
        if not line:
            continue
        key, colon, value = line.partition(":")
        if colon and key in ("reviewed", "target"):
            if key == "reviewed":
                reviewed = value.strip() == "yes"
            else:
                default = value.strip()
            continue
        columns = line.split()
        if len(columns) not in (3, 4):
            raise GoldError(f"{path.name}:{number}: cần 3 hoặc 4 cột, có {len(columns)}")
        action, target, source, *on = columns
        if target.startswith("#"):
            if not default:
                raise GoldError(f"{path.name}:{number}: thiếu dòng target cho {target}")
            target = default + target
        try:
            changes.append(
                GoldChange(action=action, target=target, source=source, on=on[0] if on else None)
            )
        except ValueError as error:
            raise GoldError(f"{path.name}:{number}: {error}") from error
    return Gold(reviewed=reviewed, changes=changes)


TRIGGERS = ("sửa đổi", "bổ sung", "thay thế", "bãi bỏ", "hủy bỏ", "huỷ bỏ", "hết hiệu lực")


def draft(doc: Document) -> str:
    """File nhãn trống, kèm các câu đáng đọc kỹ.

    Cố ý không điền sẵn kết quả của regex: người gán nhãn dễ đồng ý với gợi ý có sẵn, và khi đó
    tập kiểm tra sẽ thiên vị chính regex.
    """
    lines = [
        f"// {doc.number}: {doc.title}",
        f"// {doc.url}",
        f"// có hiệu lực từ {doc.effective_from}",
        "reviewed: no",
        "target:",
        "",
        "// Câu có từ khóa, chỉ để tìm nhanh. Vẫn cần đọc điều cuối cùng.",
    ]
    lines += [
        f"// {p.id}: {p.text[:200]}"
        for p in doc.body
        if not p.quoted and any(t in p.text.lower() for t in TRIGGERS)
    ]
    return "\n".join(lines) + "\n"
