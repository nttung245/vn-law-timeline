"""Trích thay đổi bằng một model có API kiểu OpenAI: vLLM, Bedrock Mantle, hoặc tương tự.

Model đọc từng Điều. Lời văn mới trong ngoặc kép bị cắt ngắn, vì nó không chứa lệnh sửa đổi
nhưng chiếm phần lớn độ dài.
"""

import json
import re
from collections.abc import Iterator
from itertools import groupby

import httpx
from pydantic import TypeAdapter, ValidationError

from vnlaw.changes.schema import ChangeEvent
from vnlaw.documents import Document

QUOTE_LIMIT = 120
_EVENTS = TypeAdapter(list[ChangeEvent])

SYSTEM = """\
Bạn đọc một Điều của văn bản pháp luật Việt Nam và liệt kê những thay đổi mà Điều đó gây ra cho \
văn bản KHÁC. Trả về đúng một mảng JSON, không kèm lời giải thích. Không có thay đổi thì trả về [].

Mỗi phần tử có dạng:
{"source": "dieu-5.khoan-3", "action": "repeal", "target": "128/2025/NĐ-CP#dieu-15.khoan-7", \
"effective": {"rule": "same_as_source"}, "evidence": "Bãi bỏ khoản 7 Điều 15"}

action:
- amend: thay lời văn của điều khoản đã có
- insert: thêm điều khoản mới, target là mã của điều khoản mới
- replace_text: thay hoặc bỏ một cụm từ
- repeal: bãi bỏ một phần văn bản
- expire: cả văn bản hết hiệu lực, target chỉ gồm số hiệu, không có dấu #

target: mã không dấu, viết thường, từ ngoài vào trong: dieu-15.khoan-7.diem-a. Điểm "đ" ghi là \
diem-dd. Dạng khác: phu-luc-i, chuong-iv, chuong-iii.muc-4a, mau-07.
effective: {"rule": "same_as_source"} nếu không ghi ngày riêng; {"rule": "on_date", "date": \
"2026-07-01"} nếu có; {"rule": "days_after_issue", "days": 45} nếu tính từ ngày ký.
evidence: trích nguyên văn, đủ ngắn để chỉ ra thay đổi.
Mỗi điều khoản đích là một phần tử riêng."""


class LlmExtractor:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        transport: httpx.BaseTransport | None = None,
    ):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=300,
            transport=transport,
        )
        self._model = model
        self.rejected: list[tuple[str, str]] = []
        """Các câu trả lời không đọc được, kèm mã Điều."""

    def extract(self, doc: Document) -> list[ChangeEvent]:
        return [e for article, text in _articles(doc) for e in self._ask(doc, article, text)]

    def _ask(self, doc: Document, article: str, text: str) -> list[ChangeEvent]:
        response = self._http.post(
            "chat/completions",
            json={
                "model": self._model,
                "temperature": 0,
                "max_tokens": 8192,
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"{doc.number}: {doc.title}\n\n{text}"},
                ],
            },
        )
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"] or ""
        try:
            return _EVENTS.validate_python(_json_array(answer))
        except (ValueError, ValidationError):
            self.rejected.append((f"{doc.number}#{article}", answer))
            return []


def _articles(doc: Document) -> Iterator[tuple[str, str]]:
    for article, group in groupby(doc.body, key=lambda p: p.id.split(".")[0]):
        lines = [
            p.text[:QUOTE_LIMIT] + "…" if p.quoted and len(p.text) > QUOTE_LIMIT else p.text
            for p in group
        ]
        yield article, "\n".join(lines)


def _json_array(answer: str) -> list:
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S)
    start, end = answer.find("["), answer.rfind("]")
    if start < 0 or end < start:
        raise ValueError("không có mảng JSON")
    return json.loads(answer[start : end + 1])
