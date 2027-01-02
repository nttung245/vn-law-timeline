"""Đọc cách luật Việt Nam gọi tên điều khoản: "điểm a, b khoản 1 và khoản 3 Điều 5"."""

import re
from dataclasses import dataclass, replace

from vnlaw.documents import label

_NUMBER = r"\d+[a-zđ]?"
_ROMAN = r"(?:[IVXLC]+[a-zđ]?|\d+[a-zđ]?)"
_LEVELS = {
    "diem": (r"(?i:điểm)", r"[a-zđ]{1,2}\d?"),
    "khoan": (r"(?i:khoản)", _NUMBER),
    "dieu": (r"(?i:điều)", _NUMBER),
    "muc": (r"(?i:mục)", _ROMAN),
    "chuong": (r"(?i:chương)", _ROMAN),
    "phu-luc": (r"(?i:phụ lục)(?: số)?", _ROMAN),
    # Mẫu có thể mang mã chữ: "Mẫu TP-CC-35", "Mẫu B03-Q".
    "mau": (r"(?i:mẫu)(?: số)?", r"(?:[A-ZĐ]+-)*[A-ZĐ]*\d(?:[\w.-]*\w)?"),
}
_TOKEN = re.compile(
    "|".join(
        rf"(?P<{level.replace('-', '_')}>\b{word}\s+(?:{value})(?!\w)"
        rf"(?:(?:\s*,\s*|\s+và\s+|\s+hoặc\s+)(?:{value})(?![\w)]))*)"
        for level, (word, value) in _LEVELS.items()
    )
)


@dataclass(frozen=True)
class Ref:
    """Một điều khoản. Nấc nào chưa biết thì để None và lấy từ dòng cha."""

    dieu: str | None = None
    khoan: str | None = None
    diem: str | None = None
    other: str | None = None
    """Chương, mục, phụ lục hoặc mẫu, đã ở dạng mã."""

    def within(self, parent: "Ref | None") -> "Ref":
        """Điền các nấc ngoài còn thiếu theo dòng cha."""
        if parent is None or self.other or self.dieu:
            return self
        return replace(self, dieu=parent.dieu, khoan=self.khoan or parent.khoan)

    @property
    def id(self) -> str | None:
        if self.other:
            return self.other
        if not self.dieu:
            return None
        levels = (("dieu", self.dieu), ("khoan", self.khoan), ("diem", self.diem))
        return ".".join(label(level, value) for level, value in levels if value)


def parse_refs(text: str) -> list[Ref]:
    out: list[Ref] = []
    points: list[str] = []  # điểm đang chờ biết khoản
    waiting: list[Ref] = []  # khoản đang chờ biết Điều
    section: str | None = None  # mục đang chờ biết chương

    for token in _TOKEN.finditer(text):
        level = token.lastgroup.replace("_", "-")
        values = _values(level, token[0])
        if level == "diem":
            points += values
        elif level == "khoan":
            waiting += [Ref(khoan=values[0], diem=p) for p in points]
            waiting += [Ref(khoan=v) for v in (values[1:] if points else values)]
            points = []
        elif level == "dieu":
            waiting += [Ref(diem=p) for p in points]
            out += [replace(ref, dieu=values[0]) for ref in waiting]
            out += [Ref(dieu=v) for v in (values[1:] if waiting else values)]
            points, waiting = [], []
        elif level == "muc":
            section = label(level, values[0])
            out.append(Ref(other=section))
        elif level == "chuong" and section and out and out[-1].other == section:
            out[-1] = Ref(other=f"{label(level, values[0])}.{section}")
            section = None
        else:
            out += [Ref(other=label(level, v)) for v in values]
    return out + waiting + [Ref(diem=p) for p in points]


def only_refs(text: str) -> bool:
    """Đúng khi đoạn chữ chỉ gồm các điều khoản và từ nối, hoặc rỗng."""
    return not re.sub(r"[\s,]|\bvà\b", "", _TOKEN.sub("", text))


def _values(level: str, token: str) -> list[str]:
    word, value = _LEVELS[level]
    return re.findall(rf"(?<!\w)(?:{value})(?!\w)", re.sub(rf"^{word}\s+", "", token))
