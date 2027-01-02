"""Trích thay đổi bằng LLM: trên Bedrock, qua Claude Code ở máy, hoặc API kiểu OpenAI như vLLM.

Model đọc từng Điều có từ khóa của lệnh thay đổi. Lời văn mới trong ngoặc kép bị cắt ngắn, vì nó
không chứa lệnh sửa đổi nhưng chiếm phần lớn độ dài.
"""

import json
import re
import subprocess
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Semaphore

import httpx
from pydantic import TypeAdapter, ValidationError

from vnlaw.changes import regex_baseline
from vnlaw.changes.schema import ChangeEvent
from vnlaw.documents import Document

QUOTE_LIMIT = 120
MAX_TOKENS = 8192
WORKERS = 24
"""Số Điều được hỏi cùng lúc. Một văn bản dài có hàng chục Điều, hỏi lần lượt thì rất lâu."""
_EVENTS = TypeAdapter(list[ChangeEvent])

# Điều không có từ nào ở đây thì không thể ra lệnh thay đổi, nên khỏi tốn tiền hỏi. Đo ngày
# 2027-01-01: bỏ được khoảng ba phần tư số Điều mà không mất thay đổi nào trong nhãn `dev`.
_ORDER = re.compile(
    r"sửa đổi|bổ sung|thay thế|thay cụm|thay bằng|thay cho|bỏ cụm|bỏ từ|bãi bỏ|h[uủ][yỷ] bỏ"
    r"|(hết|chấm dứt|ngưng) hiệu lực",
    re.I,
)

SYSTEM = """\
Bạn đọc một Điều của văn bản pháp luật Việt Nam và liệt kê những thay đổi mà chính Điều đó ra \
lệnh cho văn bản KHÁC.
Trả về đúng một mảng JSON, không kèm lời giải thích. Phần lớn các Điều không thay đổi gì: khi \
đó trả về [].

Dòng đầu là số hiệu và tên văn bản đang đọc. Mỗi dòng sau bắt đầu bằng mã điều khoản trong \
ngoặc vuông. Dòng có dấu » là lời văn mới được đưa vào văn bản khác: chỉ dùng để hiểu, không \
lấy thay đổi từ đó.

TÍNH là thay đổi khi có lệnh: "Sửa đổi, bổ sung ...", "Bổ sung ...", "Thay thế cụm từ ...", "Bỏ \
cụm từ ...", "Bãi bỏ ...", "... hết hiệu lực", "... thay thế Nghị định số ...".
KHÔNG tính:
- viện dẫn: "theo quy định tại khoản 2 Điều 122 của Bộ luật ...", "thực hiện theo Nghị định số \
..."
- quy định chuyển tiếp: "hồ sơ đã nộp thì tiếp tục thực hiện theo ..."
- câu dẫn chung "Sửa đổi, bổ sung một số điều của ..." khi bên dưới đã kể từng điều khoản
- chú thích kể lại lần sửa trước: "Khoản này được sửa đổi theo quy định tại ..."
- điều khoản của chính văn bản đang đọc

Mỗi phần tử: {"source": ..., "action": ..., "target": ..., "effective": ..., "evidence": ...}

source: mã trong ngoặc vuông của dòng ra lệnh, chép y nguyên.

action, xét lần lượt và dừng ở dòng đầu tiên đúng:
1. expire: CẢ một văn bản hết hiệu lực, bị bãi bỏ hoặc bị thay thế. target chỉ là số hiệu, \
không có dấu #.
2. replace_text: thay hoặc bỏ một cụm từ.
3. repeal: bãi bỏ MỘT PHẦN của văn bản. target luôn có dấu #.
4. insert: thêm điều khoản chưa từng có. target là mã của điều khoản MỚI.
5. amend: thay lời văn của điều khoản, phụ lục, bảng hoặc mẫu đã có. "Sửa đổi, bổ sung khoản 1" \
là amend.

target: <số hiệu>#<mã điều khoản>.
- Số hiệu chép đúng từng ký tự, kể cả chữ hoa và dấu. Điều không nhắc số hiệu thì lấy số hiệu \
của văn bản bị sửa ở dòng đầu. Không bao giờ dùng tên văn bản thay số hiệu, không tự nghĩ ra số \
hiệu.
- Mã viết thường, không dấu, nấc lớn đứng trước: dieu-15.khoan-7.diem-a. Điểm "đ" là diem-dd, \
điểm "d" là diem-d. Mã khác: phu-luc-i, chuong-iv, chuong-iii.muc-4a, mau-07, bang-2.
- Ghi đến nấc nhỏ nhất được gọi tên. Mỗi điều khoản đích là một phần tử: "Sửa đổi khoản 4 và \
khoản 5" là hai phần tử.

effective: {"rule": "same_as_source"} trong hầu hết trường hợp, kể cả "kể từ ngày Nghị định này \
có hiệu lực". Chỉ khi thay đổi có ngày riêng, khác ngày hiệu lực của văn bản đang đọc: {"rule": \
"on_date", "date": "YYYY-MM-DD"}. "Sau N ngày kể từ ngày ký": {"rule": "days_after_issue", \
"days": N}.

evidence: chép nguyên văn một đoạn liền nhau, tối đa 25 từ, lấy từ dòng ra lệnh, không thêm dấu \
ba chấm.

Ví dụ. Đầu vào:
<số hiệu A>: Nghị định sửa đổi, bổ sung một số điều của Nghị định số <số hiệu B>
[dieu-2] Điều 2. Sửa đổi, bổ sung một số khoản của Điều 9
[dieu-2.khoan-1] 1. Sửa đổi, bổ sung điểm đ khoản 3 như sau:
[dieu-2.khoan-1] » "đ) Có giấy xác nhận theo quy định tại khoản 1 Điều 4 của Luật Đầu tư."
[dieu-2.khoan-2] 2. Bãi bỏ khoản 5 và khoản 6.
[dieu-2.khoan-3] 3. Nghị định số <số hiệu C> hết hiệu lực kể từ ngày Nghị định này có hiệu lực.
Đầu ra:
[{"source": "dieu-2.khoan-1", "action": "amend", "target": "<số hiệu \
B>#dieu-9.khoan-3.diem-dd", "effective": {"rule": "same_as_source"}, "evidence": "Sửa đổi, bổ \
sung điểm đ khoản 3 như sau"},
{"source": "dieu-2.khoan-2", "action": "repeal", "target": "<số hiệu B>#dieu-9.khoan-5", \
"effective": {"rule": "same_as_source"}, "evidence": "Bãi bỏ khoản 5 và khoản 6"},
{"source": "dieu-2.khoan-2", "action": "repeal", "target": "<số hiệu B>#dieu-9.khoan-6", \
"effective": {"rule": "same_as_source"}, "evidence": "Bãi bỏ khoản 5 và khoản 6"},
{"source": "dieu-2.khoan-3", "action": "expire", "target": "<số hiệu C>", "effective": {"rule": \
"same_as_source"}, "evidence": "Nghị định số <số hiệu C> hết hiệu lực"}]"""


@dataclass
class Answer:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0


Ask = Callable[[str, str], Answer]
"""Gửi chỉ dẫn và nội dung một Điều, nhận câu trả lời."""


class LlmExtractor:
    def __init__(self, ask: Ask):
        self._ask_model = ask
        self._pool = ThreadPoolExecutor(WORKERS)
        self.answers: list[Answer] = []
        self.rejected: list[tuple[str, str]] = []
        """Các câu trả lời không đọc được, kèm mã Điều."""

    def extract(self, doc: Document) -> list[ChangeEvent]:
        found = self._pool.map(lambda article: self._ask(doc, *article), _articles(doc))
        return [event for events in found for event in events]

    def _ask(self, doc: Document, article: str, text: str) -> list[ChangeEvent]:
        answer = self._ask_model(SYSTEM, f"{_heading(doc)}\n\n{text}")
        self.answers.append(answer)
        try:
            return _EVENTS.validate_python(_json_array(answer.text))
        except (ValueError, ValidationError):
            self.rejected.append((f"{doc.number}#{article}", answer.text))
            return []


def openai_style(
    base_url: str, model: str, api_key: str = "", transport: httpx.BaseTransport | None = None
) -> Ask:
    http = httpx.Client(
        base_url=base_url.rstrip("/") + "/",
        headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        timeout=300,
        transport=transport,
    )

    def ask(system: str, text: str) -> Answer:
        response = http.post(
            "chat/completions",
            json={
                "model": model,
                "temperature": 0,
                "max_tokens": MAX_TOKENS,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": text},
                ],
            },
        )
        response.raise_for_status()
        body = response.json()
        usage = body.get("usage") or {}
        return Answer(
            body["choices"][0]["message"]["content"] or "",
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
        )

    return ask


def bedrock(model: str, region: str, client=None) -> Ask:
    if client is None:
        # Nạp ở đây vì boto3 là phần cài thêm.
        import boto3
        from botocore.config import Config

        retries = {"max_attempts": 5, "mode": "adaptive"}
        config = Config(retries=retries, read_timeout=300, max_pool_connections=32)
        client = boto3.client("bedrock-runtime", region_name=region, config=config)
    settings = {"maxTokens": MAX_TOKENS}
    if "anthropic." not in model:  # Claude đời mới từ chối tham số này.
        settings["temperature"] = 0

    def ask(system: str, text: str) -> Answer:
        response = client.converse(
            modelId=model,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": text}]}],
            inferenceConfig=settings,
        )
        # Model có suy luận trả thêm khối không có "text".
        parts = (block.get("text", "") for block in response["output"]["message"]["content"])
        usage = response["usage"]
        return Answer("".join(parts), usage["inputTokens"], usage["outputTokens"])

    return ask


def claude_code(model: str, command: str = "claude") -> Ask:
    """Hỏi Claude qua Claude Code đã đăng nhập ở máy, không cần tài khoản API hay Bedrock.

    Tắt hết công cụ và cấu hình riêng, và chạy ở thư mục trống, để model chỉ thấy đúng những gì các
    model khác được thấy. Chỉ dùng để chấm điểm: điều khoản của Anthropic không cho lấy câu trả lời
    của Claude để huấn luyện model khác.
    """
    at_once = Semaphore(4)  # Mỗi lần gọi là một tiến trình vài trăm MB.
    options = ["--tools", "", "--setting-sources", "", "--strict-mcp-config"]
    options += ["--no-session-persistence", "--output-format", "json"]

    def ask(system: str, text: str) -> Answer:
        with at_once, TemporaryDirectory() as empty:
            done = subprocess.run(
                [command, "-p", "--model", model, "--system-prompt", system, *options],
                input=text,
                capture_output=True,
                text=True,
                cwd=empty,
                timeout=600,
            )
        try:
            reply = json.loads(done.stdout)
        except ValueError:
            reply = {"is_error": True, "result": (done.stdout + done.stderr)[-300:]}
        if reply["is_error"]:
            raise RuntimeError(f"Claude Code báo lỗi: {reply.get('result')}")
        usage = reply["usage"]
        cached = usage["cache_read_input_tokens"] + usage["cache_creation_input_tokens"]
        return Answer(reply["result"], usage["input_tokens"] + cached, usage["output_tokens"])

    return ask


def saved(ask: Ask, folder: Path) -> Ask:
    """Hỏi một lần rồi dùng lại câu trả lời, vì model trả lời mỗi lần một khác và hỏi lại tốn tiền.

    Đổi prompt hoặc đổi nội dung Điều thì thành câu hỏi mới. Mỗi model cần một thư mục riêng.
    """

    def ask_once(system: str, text: str) -> Answer:
        path = folder / f"{sha256(f'{system}\0{text}'.encode()).hexdigest()[:24]}.json"
        if path.exists():
            return Answer(**json.loads(path.read_text(encoding="utf-8")))
        answer = ask(system, text)
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(answer), ensure_ascii=False), encoding="utf-8")
        return answer

    return ask_once


def _heading(doc: Document) -> str:
    """Tên văn bản, kèm số hiệu của luật bị sửa nếu tên chỉ gọi luật đó bằng chữ.

    vbpl.vn ghi "Luật sửa đổi Luật Bảo hiểm xã hội số 53/2026/QH16", trong đó số hiệu là của chính
    luật sửa đổi. Không nói rõ thì cả Haiku lẫn Opus đều ghi mọi thay đổi cho nhầm luật.
    """
    heading = f"{doc.number}: {doc.title}"
    amended = regex_baseline._amended_document(doc, doc.title)
    if amended and amended not in doc.title:
        heading += f"\nVăn bản bị sửa có số hiệu {amended}."
    return heading


def _articles(doc: Document) -> Iterator[tuple[str, str]]:
    for article, group in groupby(doc.body, key=lambda p: p.id.split(".")[0]):
        lines, ordered = [], False
        for p in group:
            if p.quoted:
                text = p.text[:QUOTE_LIMIT] + "…" if len(p.text) > QUOTE_LIMIT else p.text
                lines.append(f"[{p.id}] » {text}")
            else:
                ordered = ordered or bool(_ORDER.search(p.text))
                lines.append(f"[{p.id}] {p.text}")
        if ordered:
            yield article, "\n".join(lines)


def _json_array(answer: str) -> list:
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S)
    start, end = answer.find("["), answer.rfind("]")
    if start < 0 or end < start:
        raise ValueError("không có mảng JSON")
    return json.loads(answer[start : end + 1])
