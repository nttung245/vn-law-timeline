"""Chấm bản trích so với nhãn.

Một thay đổi chỉ đúng khi cả hành động, đích và ngày đều đúng.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from vnlaw.changes.gold import Gold
from vnlaw.changes.schema import ChangeEvent, resolve_date
from vnlaw.documents import Document

Key = tuple[str, str, date | None]


@dataclass
class Tally:
    correct: int = 0
    extra: int = 0
    missed: int = 0

    @property
    def precision(self) -> float | None:
        return _ratio(self.correct, self.correct + self.extra)

    @property
    def recall(self) -> float | None:
        return _ratio(self.correct, self.correct + self.missed)

    @property
    def f1(self) -> float | None:
        return _ratio(2 * self.correct, 2 * self.correct + self.extra + self.missed)


@dataclass
class Report:
    total: Tally = field(default_factory=Tally)
    by_action: dict[str, Tally] = field(default_factory=dict)
    documents: int = 0
    exact_documents: int = 0
    unchanged: int = 0
    """Số văn bản không có thay đổi nào theo nhãn."""
    false_alarms: int = 0
    """Trong số đó, bao nhiêu văn bản bị trích ra thay đổi."""
    mistakes: list[tuple[str, str, Key]] = field(default_factory=list)

    def add(self, doc: Document, gold: Gold, predicted: list[ChangeEvent]) -> None:
        want = {(c.action.value, c.target, c.on or doc.effective_from) for c in gold.changes}
        got = {(e.action.value, e.target, resolve_date(e.effective, doc)) for e in predicted}
        self.documents += 1
        self.exact_documents += want == got
        if not want:
            self.unchanged += 1
            self.false_alarms += bool(got)
        groups = (("correct", want & got), ("extra", got - want), ("missed", want - got))
        for name, keys in groups:
            setattr(self.total, name, getattr(self.total, name) + len(keys))
            for action, count in Counter(k[0] for k in keys).items():
                tally = self.by_action.setdefault(action, Tally())
                setattr(tally, name, getattr(tally, name) + count)
            if name != "correct":
                self.mistakes += [(doc.number, name, k) for k in sorted(keys, key=str)]


def _ratio(part: int, whole: int) -> float | None:
    return part / whole if whole else None
