"""Sáu bước của DAG `vbpl_daily`: tìm mới, tải, tách, trích, kiểm, đối soát.

Mỗi bước đọc kết quả của bước trước từ ổ đĩa và ghi kết quả của mình, vì trên Kubernetes mỗi bước
là một pod riêng, không chung bộ nhớ. Chạy lại một bước, hoặc cả ngày, phải cho đúng kết quả cũ:

- danh sách văn bản của một ngày chỉ lập một lần rồi giữ nguyên;
- trang đã tải thì không tải lại;
- các bước còn lại xóa kết quả cũ của mình rồi làm lại từ đầu;
- `state.json` chỉ đổi ở bước cuối, khi mọi văn bản đã có kết cục.

    state.json                  mỗi văn bản đã xử lý tới bản sửa ngày nào
    raw/<mã>/<băm>.html         HTML gốc, không bao giờ sửa
    changes/<mã>.json           thay đổi đã qua kiểm
    review/<mã>.json            thay đổi chờ người duyệt
    runs/<ngày>/                kết quả trung gian, phiên bản bộ trích và summary.json
"""

import hashlib
import json
import os
import shutil
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from vnlaw.changes import regex_baseline
from vnlaw.changes.check import problems
from vnlaw.changes.schema import ChangeEvent
from vnlaw.documents import Document
from vnlaw.ingest.parse import NoFullText, parse_page
from vnlaw.ingest.vbpl import Entry, Vbpl

MAX_CONSECUTIVE_FAILURES = 5
_EVENTS = TypeAdapter(list[ChangeEvent])


class SourceDown(Exception):
    """Nhiều trang liên tiếp không tải được, nên dừng để thử lại sau."""


class SourceChanged(Exception):
    """Phần lớn văn bản không đọc được, khả năng cao là vbpl.vn đã đổi giao diện."""


class LostDocuments(Exception):
    """Có văn bản tìm thấy nhưng không có kết cục nào."""


@dataclass(frozen=True)
class Run:
    root: Path
    day: date

    @property
    def folder(self) -> Path:
        return self.root / "runs" / self.day.isoformat()

    def found(self) -> list[Entry]:
        rows = _read(self.folder / "found.json")
        return [Entry(r["url"], date.fromisoformat(r["modified"])) for r in rows]

    def outputs(self, step: str) -> Iterator[tuple[str, Any]]:
        """Kết quả của một bước, theo mã văn bản."""
        for path in sorted((self.folder / step).glob("*.json")):
            yield path.stem, _read(path)

    def save(self, step: str, doc_id: str, value: Any) -> None:
        _write(self.folder / step / f"{doc_id}.json", value)

    def fail(self, step: str, doc_id: str, error: Exception) -> None:
        reason = f"{type(error).__name__}: {error}"
        self.save(f"errors/{step}", doc_id, {"step": step, "reason": reason[:500]})

    def reset(self, step: str) -> None:
        shutil.rmtree(self.folder / step, ignore_errors=True)
        self.reset_errors(step)

    def reset_errors(self, step: str) -> None:
        shutil.rmtree(self.folder / "errors" / step, ignore_errors=True)


def run(step: str, day: date, root: Path, site: Vbpl | None = None) -> dict[str, int]:
    """Chạy một bước và trả về vài con số để xem trên giao diện."""
    return STEPS[step](Run(root, day), site or Vbpl())


def find(run: Run, site: Vbpl) -> dict[str, int]:
    if (run.folder / "found.json").exists():
        return {"found": len(run.found())}
    state_path = run.root / "state.json"
    if not state_path.exists():
        # Lần đầu chỉ lấy từ hôm qua. Nạp toàn bộ văn bản cũ là việc khác, mất nhiều giờ.
        _write(state_path, {"since": str(run.day - timedelta(days=1)), "seen": {}})
    state = _read(state_path)
    entries = site.entries()
    if not entries:
        raise SourceChanged("sitemap không có văn bản nào")
    new = sorted({e for e in entries if _is_new(e, state)})
    _write(run.folder / "found.json", [{"url": e.url, "modified": str(e.modified)} for e in new])
    return {"found": len(new), "in_sitemap": len(entries)}


def _is_new(entry: Entry, state: dict) -> bool:
    seen = state["seen"].get(entry.id)
    if seen is None:
        return str(entry.modified) >= state["since"]
    # Sitemap chỉ ghi ngày, không ghi giờ. Văn bản xử lý đúng ngày nó được sửa có thể còn bị sửa
    # tiếp trong hôm đó, nên hôm sau xem lại một lần.
    return str(entry.modified) > seen["modified"] or str(entry.modified) >= seen["checked"]


def fetch(run: Run, site: Vbpl) -> dict[str, int]:
    run.reset_errors("fetch")
    done = {doc_id for doc_id, _ in run.outputs("fetch")}
    failed = in_a_row = 0
    for entry in run.found():
        if entry.id in done:
            continue
        try:
            html = site.get(entry.url)
        except Exception as error:
            run.fail("fetch", entry.id, error)
            failed, in_a_row = failed + 1, in_a_row + 1
            if in_a_row == MAX_CONSECUTIVE_FAILURES:
                raise SourceDown(f"{in_a_row} trang liên tiếp không tải được") from error
            continue
        in_a_row = 0
        raw = Path("raw", entry.id, f"{hashlib.sha256(html.encode()).hexdigest()[:16]}.html")
        if not (run.root / raw).exists():
            write_text(run.root / raw, html)
        run.save("fetch", entry.id, {"url": entry.url, "raw": str(raw)})
    return {"fetched": len(run.found()) - failed, "already_there": len(done), "failed": failed}


def parse(run: Run, site: Vbpl) -> dict[str, int]:
    def one(page: dict) -> Any:
        html = (run.root / page["raw"]).read_text(encoding="utf-8")
        return parse_page(html, page["url"]).model_dump(mode="json")

    return _each(run, "fetch", "parse", one)


def extract(run: Run, site: Vbpl) -> dict[str, int]:
    def one(doc: dict) -> Any:
        events = regex_baseline.extract(Document.model_validate(doc))
        return _EVENTS.dump_python(events, mode="json")

    result = _each(run, "parse", "extract", one)
    _write(run.folder / "extractor.json", regex_baseline.version())
    return result


def check(run: Run, site: Vbpl) -> dict[str, int]:
    documents = {doc_id: Document.model_validate(d) for doc_id, d in run.outputs("parse")}
    run.reset("check")
    totals: Counter[str] = Counter(accepted=0, review=0)
    for doc_id, events in run.outputs("extract"):
        accepted, review = [], []
        for event in events:
            found = problems(ChangeEvent.model_validate(event), documents[doc_id])
            if found:
                review.append(event | {"problems": found})
            else:
                accepted.append(event)
        run.save("check", doc_id, {"accepted": accepted, "review": review})
        totals.update(accepted=len(accepted), review=len(review))
    return dict(totals)


def reconcile(run: Run, site: Vbpl) -> dict[str, int]:
    """Mỗi văn bản tìm thấy phải có đúng một kết cục. Sau đó mới công bố và ghi nhớ."""
    entries = {e.id: e for e in run.found()}
    checked = dict(run.outputs("check"))
    errors = {
        doc_id: error
        for step in ("fetch", "parse", "extract")
        for doc_id, error in run.outputs(f"errors/{step}")
    }
    lost = entries.keys() - checked.keys() - errors.keys()
    if lost:
        raise LostDocuments(", ".join(sorted(lost)))

    outcomes = {i: _outcome(checked.get(i), errors.get(i)) for i in entries}
    unreadable = sum(o == "unreadable" for o in outcomes.values())
    if unreadable >= MAX_CONSECUTIVE_FAILURES and unreadable > len(entries) / 2:
        raise SourceChanged(f"{unreadable}/{len(entries)} văn bản không đọc được")

    # Chạy lại một ngày cũ không được đè kết quả của văn bản đã xử lý lại ở ngày sau.
    state = _read(run.root / "state.json")
    newer = {i for i in entries if state["seen"].get(i, {}).get("checked", "") > str(run.day)}
    documents = dict(run.outputs("parse"))
    for doc_id, result in checked.items():
        if doc_id in newer:
            continue
        doc = documents[doc_id]
        about = {k: doc[k] for k in ("number", "title", "url", "issued", "effective_from")}
        for kind, events in (("changes", result["accepted"]), ("review", result["review"])):
            path = run.root / kind / f"{doc_id}.json"
            if events:
                _write(path, about | {"events": events})
            else:
                path.unlink(missing_ok=True)

    # Trang chưa tải được thì không ghi nhớ, nên lần chạy sau tự tìm thấy lại.
    for doc_id, entry in entries.items():
        if outcomes[doc_id] != "not_fetched" and doc_id not in newer:
            state["seen"][doc_id] = {"modified": str(entry.modified), "checked": str(run.day)}
    _write(run.root / "state.json", state)

    summary = {
        "found": len(entries),
        **{o: 0 for o in ("done", "review", "no_text", "unreadable", "not_fetched")},
        **Counter(outcomes.values()),
        "changes": sum(len(r["accepted"]) for r in checked.values()),
    }
    failures = {i: errors[i]["reason"] for i in sorted(errors)}
    _write(run.folder / "summary.json", summary | {"failures": failures})
    return summary


def _outcome(checked: dict | None, error: dict | None) -> str:
    if checked:
        return "review" if checked["review"] else "done"
    if error["step"] == "fetch":
        return "not_fetched"
    return "no_text" if error["reason"].startswith(NoFullText.__name__) else "unreadable"


STEPS: dict[str, Callable[[Run, Vbpl], dict[str, int]]] = {
    "find": find,
    "fetch": fetch,
    "parse": parse,
    "extract": extract,
    "check": check,
    "reconcile": reconcile,
}


def _each(run: Run, source: str, step: str, work: Callable[[Any], Any]) -> dict[str, int]:
    """Làm cùng một việc cho từng văn bản. Văn bản lỗi được ghi lại, không làm hỏng cả lô."""
    run.reset(step)
    done = failed = 0
    for doc_id, value in run.outputs(source):
        try:
            run.save(step, doc_id, work(value))
            done += 1
        except Exception as error:
            run.fail(step, doc_id, error)
            failed += 1
    return {"done": done, "failed": failed}


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value: Any) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n")


def write_text(path: Path, text: str) -> None:
    """Ghi ra file tạm rồi đổi tên, để pod chết giữa chừng không để lại file dở dang."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)
