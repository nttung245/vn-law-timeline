"""Mốc so sánh: trích thay đổi bằng luật viết tay, không dùng model.

Mỗi lệnh sửa đổi trong luật thường mở đầu một dòng, và dòng con dựa vào dòng cha: "a) Sửa đổi
điểm b như sau" nằm dưới "2. Sửa đổi một số điểm của khoản 2 Điều 7". Vì vậy mỗi dòng để lại
ngữ cảnh gồm văn bản đích và điều khoản cho các dòng bên trong nó.
"""

import re
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from vnlaw.changes import refs as refs_module
from vnlaw.changes.refs import Ref, only_refs, parse_refs
from vnlaw.changes.schema import Action, ChangeEvent
from vnlaw.documents import DOC_NUMBER, Document, Paragraph

_LABEL = re.compile(r"^(?:Điều\s+\d+[a-zđ]?\.|\d+[a-zđ]?[.)]|[a-zđ]{1,2}\d?[.)])\s*")
_COMMAND = re.compile(r"^(Sửa đổi|Bổ sung|Thay thế|Thay cụm từ|Bãi bỏ|Hủy bỏ|Huỷ bỏ|Bỏ)\b")
# Câu đảo: "Khoản 4 Điều 19 được sửa đổi như sau", "Điều 17 sửa đổi, bổ sung như sau".
_PASSIVE = re.compile(
    r"^(?P<what>(?:điều|khoản|điểm|mục|chương|phụ lục|mẫu)\s.*?)\s+(?:được )?"
    r"(?P<verbs>(?:sửa đổi|bổ sung|thay thế)\b.*?)\s+như sau\b",
    re.I,
)
_QUOTED = re.compile(r"“[^”]*”|\"[^\"]*\"")
_PHRASE = re.compile(
    r"\b(?:cụm từ|từ|chữ|nội dung|quy định|công thức tính)(?: sau)?\s*:?\s*(?:“|\"|\x00)"
)
# "96/2020/TT- BTC": số hiệu bị gõ thừa dấu cách.
_SPLIT_NUMBER = re.compile(r"(\b\d+/\d{4}/[A-ZĐ]+)\s*[-–]\s*(?=[A-ZĐ]{2})")
# "Mẫu số 02/NG-LS" trông giống số hiệu văn bản.
_FORM_CODE = re.compile(r"(?i:mẫu)(?: số)? \d+/\S+")
_REPLACES = re.compile(r"\b(?:thay thế|bãi bỏ) (?=(?:các )?(?:Nghị định|Thông tư|Quyết định))")
_DESCRIPTION = re.compile(r"\b(?:hướng dẫn|quy định|sửa đổi|về)\b")
# "khoản 8 Điều 25 được sửa đổi bởi khoản 1 Điều 2 Thông tư số B": phần sau chỉ kể lịch sử.
_HISTORY = re.compile(r"\b(?:đã )?được (?:sửa đổi|bổ sung|thay thế)\b")
# Bãi bỏ một phần: "Danh mục … ban hành kèm theo Thông tư số ", "Phần B của Nghị định số ".
_PART_OF = re.compile(r"\b(?:kèm theo|của|tại|trong)\b")
# Tên chương, khi chương đó chuyển sang sửa một văn bản khác.
_CHAPTER_TITLE = re.compile(r"^(?:SỬA ĐỔI|BỔ SUNG|THAY THẾ|BÃI BỎ)\b")
_ENDS = re.compile(r"\bhết hiệu lực\b")
# Dòng dẫn của một danh sách: "các Nghị định sau đây hết hiệu lực:", "…, bãi bỏ các văn bản sau:".
_LIST_VERB = re.compile(r"\b(?:hết hiệu lực|bãi bỏ)\b", re.I)
_LIST_HEAD = re.compile(r"\bsau đây\b|:\s*$")
# Phần đứng trước số hiệu khi gọi tên một văn bản: "khoản 2 Điều 43 của Nghị định số ".
_NAME = re.compile(
    r"^\s*(?:-\s*)?(?:[Cc]ác\s+)?(?P<refs>.*?)\s*(?:\bcủa\s+)?"
    r"(?:Bộ luật|Luật|Pháp lệnh|Nghị quyết|Nghị định|Thông tư|Quyết định|Chỉ thị)\b"
    r"(?P<rest>[^;,]*)$"
)
_JOINED = re.compile(r",\s|\bvà\s(?:bãi bỏ\s)?")
_DAY = re.compile(r"ngày \d+(?:/\d+/\d+| tháng \d+ năm \d+)")
_NAMED_LAW = re.compile(r"\bcủa ((?:Bộ luật|Luật|Pháp lệnh) [^“”\"\d]+?)\s*(?:$|như sau|số )")


@dataclass(frozen=True)
class Context:
    document: str | None = None
    ref: Ref | None = None
    expiring: bool = False
    """Đúng khi đây là dòng dẫn của một danh sách văn bản hết hiệu lực."""


def version() -> str:
    """Tên kèm băm của chính code này, để biết một thay đổi do bản nào trích ra.

    Không dùng mã commit: mỗi lần triển khai việc khác sẽ thành một "phiên bản" mới dù regex y hệt.
    """
    code = b"".join(Path(f).read_bytes() for f in (__file__, refs_module.__file__))
    return f"regex@{sha256(code).hexdigest()[:7]}"


def extract(doc: Document) -> list[ChangeEvent]:
    events: list[ChangeEvent] = []
    contexts: dict[str, Context] = {"": Context(_amended_document(doc, doc.title))}
    for p in doc.body:
        if p.quoted:
            continue
        if p.kind == "content" and p.text.isupper() and _CHAPTER_TITLE.match(p.text):
            # Không đọc được số hiệu thì để trống: bỏ sót còn hơn gán cho văn bản ở chương trước.
            contexts = {"": Context(_amended_document(doc, p.text))}
            continue
        parent = _nearest(contexts, p)
        found, context = _read(doc, p, parent)
        events += found
        if p.kind != "content":
            contexts[p.id] = context
    return _unique(_without_old_wording(events))


def _without_old_wording(events: list[ChangeEvent]) -> list[ChangeEvent]:
    """Bỏ các lệnh "bãi bỏ" đúng điều khoản mà chính văn bản này vừa sửa, như ở Nghị định 81/2012.

    Chúng chỉ nói lời văn cũ không dùng nữa. Giữ lại thì điều khoản bị coi là đã chết.
    """
    amended = {e.target for e in events if e.action is Action.AMEND}
    return [e for e in events if e.action is not Action.REPEAL or e.target not in amended]


def _read(doc: Document, p: Paragraph, parent: Context) -> tuple[list[ChangeEvent], Context]:
    text = _SPLIT_NUMBER.sub(r"\1-", _LABEL.sub("", p.text))
    # Xóa chữ trong ngoặc kép để không đọc nhầm điều khoản nằm trong lời văn mới.
    bare = _QUOTED.sub("\x00", text)
    passive = _PASSIVE.match(bare)
    if passive and parse_refs(passive["what"]):
        amends = re.search(r"sửa đổi|thay thế", passive["verbs"])
        bare = f"{'Sửa đổi' if amends else 'Bổ sung'} {passive['what']} như sau"
    command = _COMMAND.match(bare)
    if not command:
        document = _amended_document(doc, bare) or parent.document
        expiring = bool(_LIST_VERB.search(bare)) and _heads_a_list(bare)
        return _expiries(doc, p, bare, parent.expiring), Context(document, parent.ref, expiring)

    head = re.split(r"\bnhư sau\b", bare)[0]
    current = ";".join(_HISTORY.split(part)[0] for part in head.split(";"))
    document = _amended_document(doc, current) or parent.document
    refs = [r.within(parent.ref) for r in _targets(current)]
    context = Context(document, refs[0] if refs else parent.ref)
    # "một số điều" sau số hiệu là tên của văn bản đích, không phải của dòng dẫn.
    if re.search(r"\bmột số\b", DOC_NUMBER.split(head)[0]) and not _PHRASE.search(head):
        return [], context  # Dòng dẫn, các thay đổi thật nằm ở dòng con.

    action = _action(head)
    if not refs and action is Action.REPEAL:
        context = replace(context, expiring=_heads_a_list(bare))
        return _repeals(doc, p, head), context
    if action is Action.REPEAL and len(_other_numbers(doc, current)) > 1:
        return _repeals_in_several(doc, p, current), context
    if not document:
        return [], context
    return [_event(p, action, f"{document}#{r.id}") for r in refs if r.id], context


def _repeals(doc: Document, p: Paragraph, head: str) -> list[ChangeEvent]:
    """Lệnh bãi bỏ không nêu điều khoản nào đọc được.

    Nếu câu nói tới một phần của văn bản thì để đích thiếu điều khoản. Bước kiểm sẽ đưa nó cho người
    duyệt, thay vì cả văn bản bị coi là hết hiệu lực.
    """
    found: dict[str, Action] = {}
    for part in head.split(";"):
        # Số hiệu sau "hướng dẫn", "quy định" chỉ mô tả văn bản bị bãi bỏ.
        names = _DESCRIPTION.split(part)[0]
        partial = _PART_OF.search(DOC_NUMBER.split(names)[0])
        for number in _other_numbers(doc, names):
            found.setdefault(number, Action.REPEAL if partial else Action.EXPIRE)
    return [_event(p, action, number) for number, action in found.items()]


def _repeals_in_several(doc: Document, p: Paragraph, head: str) -> list[ChangeEvent]:
    """ "Bãi bỏ Điều 26 của Nghị định số A, khoản 2 Điều 17 của Nghị định số B"."""
    return [
        _event(p, Action.REPEAL, f"{number}#{i}")
        for part in _COMMAND.sub("", head).split(";")
        for number, ids in _names(part)
        if number != doc.number
        for i in ids
    ]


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


def _heads_a_list(bare: str) -> bool:
    return bool(_LIST_HEAD.search(bare)) and not DOC_NUMBER.search(bare)


def _expiries(doc: Document, p: Paragraph, bare: str, listed: bool) -> list[ChangeEvent]:
    """Câu cho văn bản cũ hết hiệu lực, thường ở điều cuối cùng.

    `listed` đúng khi dòng dẫn bên trên đã nói "sau đây hết hiệu lực", nên dòng này chỉ còn tên.
    """
    found: list[tuple[str, list[str]]] = []
    for sentence in re.split(r"(?<=\.)\s+", bare):
        # "A; B; C hết hiệu lực": A và B chờ tới khi thấy động từ ở cuối.
        # "thay thế A; B; C": động từ ở đầu, các tên theo sau dùng chung.
        waiting: list[str] = []
        taking = listed
        for part in sentence.split(";"):
            ending, replacing = _ENDS.search(part), _REPLACES.search(part)
            if ending:
                scopes, waiting = [*waiting, part[: ending.start()]], []
            elif replacing:
                scopes, taking = [part[replacing.end() :]], True
            elif not _starts_with_a_name(part):
                waiting, taking = [], listed
                continue
            elif taking:
                scopes = [part]
            else:
                waiting.append(part)
                continue
            found += [name for scope in scopes for name in _names(scope)]
    return [
        event
        for number, ids in found
        if number != doc.number
        for event in (
            [_event(p, Action.REPEAL, f"{number}#{i}") for i in ids]
            or [_event(p, Action.EXPIRE, number)]
        )
    ]


def _names(scope: str) -> list[tuple[str, list[str]]]:
    """Các văn bản được gọi tên trong một phần câu, kèm điều khoản nếu chỉ nói tới một phần.

    Số hiệu nằm trong tên của văn bản khác thì bỏ: "Thông tư số A hướng dẫn Nghị định số B" chỉ
    gọi tên A.
    """
    out: list[tuple[str, list[str]]] = []
    before, inside = 0, False  # inside: số hiệu vừa qua nằm trong tên của văn bản khác
    for number in DOC_NUMBER.finditer(scope):
        between = scope[before : number.start()]
        lead = _next_name(between, inside) if out else between
        before, inside = number.end(), lead is None
        if lead is not None:
            out.append((number[0], [r.id for r in parse_refs(lead) if r.id]))
    return out


def _next_name(between: str, inside: bool) -> str | None:
    """Phần đứng trước số hiệu kế tiếp, nếu nó mở đầu một tên mới chứ không thuộc tên cũ."""
    for joint in _JOINED.finditer(between):
        described, lead = between[: joint.start()], between[joint.end() :]
        if not _is_name(lead):
            continue
        if inside:
            # "A được sửa đổi theo Luật số B, Luật số C": C đứng ngay sau B nên cùng nằm trong tên
            # của A. Có lời mô tả xen giữa, hoặc gọi hẳn tên luật, thì mới là văn bản khác.
            if lead.strip() == "Luật số":
                return None
            named_law = lead.startswith(("Luật", "Bộ luật", "Pháp lệnh"))
            words = re.search(r"[^\W\d_]|\)", _DAY.sub("", described))
            return lead if named_law or words else None
        # "quy định chi tiết khoản 3 Điều 37 và Điều 39 của Luật số B" vẫn đang mô tả văn bản A.
        return None if parse_refs(described) and parse_refs(lead) else lead
    return None


def _starts_with_a_name(part: str) -> bool:
    number = DOC_NUMBER.search(part)
    return bool(number) and _is_name(part[: number.start()])


def _is_name(lead: str) -> bool:
    name = _NAME.match(lead)
    return (
        bool(name)
        and only_refs(name["refs"])
        and not _DESCRIPTION.search(name["rest"])
        and "của" not in name["rest"].split()
    )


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
    text = _FORM_CODE.sub("", _SPLIT_NUMBER.sub(r"\1-", text))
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
