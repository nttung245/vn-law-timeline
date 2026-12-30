"""Đọc trang văn bản của vbpl.vn.

Trang là ứng dụng Next.js. Dữ liệu nằm trong các lệnh `self.__next_f.push`: phần thông tin
là JSON, còn toàn văn là một khối HTML riêng được trỏ tới bằng `$<mã>`.
"""

import json
import re
import unicodedata

from selectolax.lexbor import LexborHTMLParser

from vnlaw.documents import Document, Paragraph, label

_PUSH = re.compile(r'self\.__next_f\.push\((\[1,".*?"\])\)</script>', re.S)
_KINDS = {
    "prov-article": "article",
    "prov-clause": "clause",
    "prov-item": "item",
    "prov-content": "content",
}
_NUMBERING = {
    "article": ("dieu", re.compile(r"Điều\s+(\d+[a-zđ]?)\s*[.:]")),
    "clause": ("khoan", re.compile(r"(\d+[a-zđ]?)\s*[.)]")),
    "item": ("diem", re.compile(r"([a-zđ]{1,2}\d?)\s*[.)]")),
}
_OPEN, _CLOSE = '“"', '”"'


class ParseError(Exception):
    """Trang không có cấu trúc mong đợi. Thường là do vbpl.vn đổi giao diện."""


class NoFullText(ParseError):
    """vbpl.vn chỉ có thông tin hoặc bản scan, không có toàn văn dạng chữ."""


def parse_page(html: str, url: str) -> Document:
    payload = "".join(json.loads(chunk)[1] for chunk in _PUSH.findall(html))
    meta = _metadata(payload)
    paragraphs = _paragraphs(_body(payload))
    if not any(p.kind == "article" for p in paragraphs):
        raise ParseError(f"không tách được điều nào: {url}")
    return Document(
        number=_clean(meta["docNum"]),
        title=_clean(meta["title"]),
        url=url,
        issued=meta["issueDate"][:10],
        effective_from=(meta.get("effFrom") or "")[:10] or None,
        effective_to=(meta.get("effTo") or "")[:10] or None,
        paragraphs=paragraphs,
    )


def _metadata(payload: str) -> dict:
    marker = '"initialDoc":'
    start = payload.find(marker)
    if start < 0:
        raise ParseError("không có initialDoc")
    meta, _ = json.JSONDecoder().raw_decode(payload, start + len(marker))
    if not isinstance(meta, dict) or not meta.get("docNum") or not meta.get("issueDate"):
        raise ParseError("initialDoc thiếu số hiệu hoặc ngày ban hành")
    return meta


def _body(payload: str) -> str:
    ref = re.search(r'"documentContent":\{"id":"[^"]*","content":"\$([0-9a-f]+)"', payload)
    row = ref and re.search(rf"(?<![0-9a-f]){ref[1]}:T([0-9a-f]+),", payload)
    if not row:
        raise NoFullText("trang không kèm toàn văn")
    # Độ dài ghi trong trang tính theo byte UTF-8, không theo ký tự.
    return payload[row.end() :].encode()[: int(row[1], 16)].decode("utf-8", "ignore")


def _paragraphs(body: str) -> list[Paragraph]:
    marked = any(f'class="{name}' in body for name in _KINDS)
    out: list[Paragraph] = []
    at: dict[str, str] = {}
    in_quote = signed = False
    for node in LexborHTMLParser(body).css("p"):
        text = _clean(node.text())
        if not text:
            continue
        name = (node.attributes.get("class") or "").split(" ")[0]
        kind = _KINDS.get(name, "content") if marked else _guess_kind(text)
        if text.startswith("Nơi nhận"):
            signed, at = True, {}
        quoted = in_quote or text[0] in _OPEN
        if quoted:
            # Đoạn trích kết thúc bằng ngoặc đóng, có thể kèm dấu câu của câu bên ngoài.
            tail = text.rstrip(" .;,")
            in_quote = not (tail and tail[-1] in _CLOSE and len(tail) > 1)
            kind = "content"
        elif kind in _NUMBERING:
            level, pattern = _NUMBERING[kind]
            number = pattern.match(text)
            if number:
                at = {k: v for k, v in at.items() if _outer(k, level)}
                at[level] = label(level, number[1])
            else:
                kind = "content"
        if at:
            signed = False
        else:
            kind = "annex" if signed else "preamble"
        out.append(Paragraph(id=".".join(at.values()), kind=kind, text=text, quoted=quoted))
    return out


def _guess_kind(text: str) -> str:
    """Văn bản cũ không được đánh dấu điều khoản, nên dựa vào cách đánh số đầu dòng."""
    return next((k for k, (_, number) in _NUMBERING.items() if number.match(text)), "content")


def _outer(level: str, inner: str) -> bool:
    order = ("dieu", "khoan", "diem")
    return order.index(level) < order.index(inner)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()
