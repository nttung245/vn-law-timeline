"""Mốc so sánh: trích thay đổi bằng luật viết tay, không dùng model.

Mỗi lệnh sửa đổi trong luật thường mở đầu một dòng, và dòng con dựa vào dòng cha: "a) Sửa đổi
điểm b như sau" nằm dưới "2. Sửa đổi một số điểm của khoản 2 Điều 7". Vì vậy mỗi dòng để lại
ngữ cảnh gồm văn bản đích và điều khoản cho các dòng bên trong nó.
"""

import re
from dataclasses import dataclass

from vnlaw.changes.refs import Ref, parse_refs
from vnlaw.changes.schema import Action, ChangeEvent
from vnlaw.documents import DOC_NUMBER, Document, Paragraph

_LABEL = re.compile(r"^(?:Điều\s+\d+[a-zđ]?\.|\d+[a-zđ]?[.)]|[a-zđ]{1,2}\d?[.)])\s*")
_COMMAND = re.compile(r"^(Sửa đổi|Bổ sung|Thay thế|Thay cụm từ|Bãi bỏ|Hủy bỏ|Huỷ bỏ|Bỏ)\b")
_QUOTED = re.compile(r"“[^”]*”|\"[^\"]*\"")
_PHRASE = re.compile(r"\b(?:cụm từ|từ|chữ)\s*(?:“|\"|\x00)")
_REPLACES = re.compile(r"\bthay thế (?=(?:các )?(?:Nghị định|Thông tư|Quyết định))")
_DESCRIPTION = re.compile(r"\b(?:hướng dẫn|quy định|sửa đổi|về)\b")
_NAMED_LAW = re.compile(r"\bcủa ((?:Bộ luật|Luật|Pháp lệnh) [^“”\"\d]+?)\s*(?:$|như sau|số )")


@dataclass(frozen=True)
class Context:
    document: str | None = None
    ref: Ref | None = None


def extract(doc: Document) -> list[ChangeEvent]:
    events: list[ChangeEvent] = []
    contexts: dict[str, Context] = {"": Context(_amended_document(doc, doc.title))}
    for p in doc.body:
        if p.quoted:
            continue
        parent = _nearest(contexts, p)
        found, context = _read(doc, p, parent)
        events += found
        if p.kind != "content":
            contexts[p.id] = context
    return _unique(events)


def _read(doc: Document, p: Paragraph, parent: Context) -> tuple[list[ChangeEvent], Context]:
    text = _LABEL.sub("", p.text)
    # Xóa chữ trong ngoặc kép để không đọc nhầm điều khoản nằm trong lời văn mới.
    bare = _QUOTED.sub("\x00", text)
    document = _amended_document(doc, bare) or parent.document

    command = _COMMAND.match(bare)
    if not command:
        return _expiries(doc, p, bare), Context(document, parent.ref)

    head = re.split(r"\bnhư sau\b", bare)[0]
    refs = [r.within(parent.ref) for r in _targets(head)]
    context = Context(document, refs[0] if refs else parent.ref)
    # "một số điều" sau số hiệu là tên của văn bản đích, không phải của dòng dẫn.
    if re.search(r"\bmột số\b", DOC_NUMBER.split(head)[0]) and not _PHRASE.search(head):
        return [], context  # Dòng dẫn, các thay đổi thật nằm ở dòng con.

    action = _action(head)
    if not refs and action is Action.REPEAL:
        # Số hiệu sau "hướng dẫn", "quy định" chỉ mô tả văn bản bị bãi bỏ.
        names = [_DESCRIPTION.split(part)[0] for part in head.split(";")]
        numbers = _other_numbers(doc, ";".join(names))
        return [_event(p, Action.EXPIRE, n) for n in numbers], context
    if not document:
        return [], context
    return [_event(p, action, f"{document}#{r.id}") for r in refs if r.id], context


def _action(head: str) -> Action:
    if _PHRASE.search(head):
        return Action.REPLACE_TEXT
    if head.startswith("Bổ sung"):
        return Action.INSERT
    if head.startswith(("Bãi bỏ", "Hủy bỏ", "Huỷ bỏ", "Bỏ")):
        return Action.REPEAL
    return Action.AMEND


def _targets(head: str) -> list[Ref]:
    if head.startswith("Bổ sung"):
        new, *anchor = re.split(r"\b(?:vào )?(?:ngay )?sau\b", head, maxsplit=1)
        around = parse_refs(anchor[0])[:1] if anchor else []
        return [r.within(around[0] if around else None) for r in parse_refs(new)]
    if _PHRASE.search(head):
        return parse_refs(re.split(r"\btại\b", head, maxsplit=1)[-1])
    return parse_refs(re.split(r"\bbằng\b", head, maxsplit=1)[0])


def _expiries(doc: Document, p: Paragraph, bare: str) -> list[ChangeEvent]:
    """Câu cho văn bản cũ hết hiệu lực, thường ở điều cuối cùng."""
    events = []
    for sentence in re.split(r"(?<=[.;])\s+", bare):
        ending = re.search(r"\bhết hiệu lực\b", sentence)
        replacing = _REPLACES.search(sentence)
        if ending:
            scope = sentence[: ending.start()]
        elif replacing:
            scope = sentence[replacing.end() :]
        else:
            continue
        # Điều khoản đứng ngay trước số hiệu nào thì thuộc văn bản đó.
        before = 0
        for number in DOC_NUMBER.finditer(scope):
            ids = [r.id for r in parse_refs(scope[before : number.start()]) if r.id]
            before = number.end()
            if number[0] == doc.number:
                continue
            events += [_event(p, Action.REPEAL, f"{number[0]}#{i}") for i in ids] or [
                _event(p, Action.EXPIRE, number[0])
            ]
    return events


def _amended_document(doc: Document, text: str) -> str | None:
    numbers = _other_numbers(doc, text)
    if numbers:
        return numbers[0]
    law = _NAMED_LAW.search(text)
    if not law:
        return None
    # Luật thường chỉ được gọi bằng tên; số hiệu nằm đâu đó trong văn bản.
    named = re.compile(re.escape(law[1].strip()) + r" số (\d+/\d{4}/\w+)", re.I)
    return next((m[1] for p in doc.paragraphs if (m := named.search(p.text))), None)


def _other_numbers(doc: Document, text: str) -> list[str]:
    return [n for n in dict.fromkeys(DOC_NUMBER.findall(text)) if n != doc.number]


def _nearest(contexts: dict[str, Context], p: Paragraph) -> Context:
    parts = p.id.split(".")
    outer = parts if p.kind == "content" else parts[:-1]
    while outer:
        if ".".join(outer) in contexts:
            return contexts[".".join(outer)]
        outer = outer[:-1]
    return contexts[""]


def _event(p: Paragraph, action: Action, target: str) -> ChangeEvent:
    return ChangeEvent(source=p.id, action=action, target=target, evidence=p.text[:300])


def _unique(events: list[ChangeEvent]) -> list[ChangeEvent]:
    return list({(e.action, e.target): e for e in reversed(events)}.values())[::-1]
