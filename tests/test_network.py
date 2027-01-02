import json
import sys
from datetime import date

import httpx
import pytest

from vnlaw.changes.llm import Answer, LlmExtractor, bedrock, claude_code, openai_style, saved
from vnlaw.ingest.vbpl import Entry, Forbidden, Vbpl

ROBOTS = "User-Agent: *\nAllow: /\nDisallow: /api/\nDisallow: /Pages/\n"


def site(seen):
    def handle(request):
        seen.append(request.url.path)
        return httpx.Response(200, text=ROBOTS if request.url.path == "/robots.txt" else "trang")

    return Vbpl(delay=2, transport=httpx.MockTransport(handle), sleep=lambda s: seen.append(s))


def test_crawler_reads_robots_once_and_waits_after_every_request():
    seen = []
    client = site(seen)
    client.get("https://vbpl.vn/van-ban/a")
    client.get("https://vbpl.vn/van-ban/b")
    assert seen == ["/robots.txt", 2, "/van-ban/a", 2, "/van-ban/b", 2]


def test_crawler_never_requests_what_robots_forbids():
    seen = []
    with pytest.raises(Forbidden):
        site(seen).get("https://vbpl.vn/api/doc/1")
    assert "/api/doc/1" not in seen


def flaky(*answers):
    answers, waits = list(answers), []

    def handle(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        return httpx.Response(answers.pop(0), text="trang")

    return Vbpl(delay=0, transport=httpx.MockTransport(handle), sleep=waits.append), waits


def test_temporary_errors_are_retried_then_reported():
    client, waits = flaky(503, 200)
    assert client.get("https://vbpl.vn/a") == "trang"
    assert 5 in waits
    client, _ = flaky(503, 503, 503)
    with pytest.raises(httpx.HTTPStatusError):
        client.get("https://vbpl.vn/a")


def test_a_missing_page_is_not_retried():
    client, waits = flaky(404)
    with pytest.raises(httpx.HTTPStatusError):
        client.get("https://vbpl.vn/a")
    assert 5 not in waits


def test_sitemap_entries_have_an_id_and_a_date():
    url = "https://vbpl.vn/van-ban/chi-tiet/luat-a--72a3-11f1"
    xml = f"<url><loc>{url}</loc><lastmod>2026-12-29</lastmod></url>"

    def handle(request):
        return httpx.Response(200, text=ROBOTS if request.url.path == "/robots.txt" else xml)

    client = Vbpl(transport=httpx.MockTransport(handle), sleep=lambda s: None)
    assert client.entries()[0] == Entry(url, date(2026, 12, 29))
    assert client.entries()[0].id == "72a3-11f1"


def llm(answer, prompts):
    def handle(request):
        prompts.append(json.loads(request.content)["messages"][1]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    return LlmExtractor(openai_style("http://model/v1", "m", transport=httpx.MockTransport(handle)))


def test_llm_reads_each_article_and_trims_quotes(make_doc):
    answer = (
        '<think>[nháp]</think>```json\n[{"source":"dieu-1","action":"amend",'
        '"target":"1/2020/NĐ-CP#dieu-4","evidence":"Sửa đổi Điều 4"}]\n```'
    )
    prompts = []
    model = llm(answer, prompts)
    doc = make_doc(
        "Điều 1. Sửa đổi Điều 4 như sau:", "“" + "x" * 500 + "”.", "Điều 2. Bãi bỏ Điều 4"
    )
    events = model.extract(doc)
    assert [e.target for e in events] == ["1/2020/NĐ-CP#dieu-4"] * 2
    assert len(prompts) == 2
    assert "x" * 200 not in prompts[0]


@pytest.mark.parametrize("answer", ["Không có thay đổi.", "[{}]", "[1, 2"])
def test_unreadable_answers_are_recorded_not_hidden(make_doc, answer):
    model = llm(answer, [])
    assert model.extract(make_doc("Điều 1. Bãi bỏ Điều 4")) == []
    assert model.rejected == [("99/2026/NĐ-CP#dieu-1", answer)]


def test_llm_is_only_asked_about_articles_that_order_a_change(make_doc):
    prompts = []
    doc = make_doc(
        "Điều 1. Phạm vi",
        "Điều 2. Sửa đổi Điều 4 như sau:",
        "“Điều 4. Nội dung”.",
        "Điều 3. Trách nhiệm thi hành",
    )
    llm("[]", prompts).extract(doc)
    assert len(prompts) == 1
    assert "[dieu-2] Điều 2. Sửa đổi Điều 4 như sau:" in prompts[0]
    assert "[dieu-2] » “Điều 4. Nội dung”." in prompts[0]


class FakeBedrock:
    def __init__(self):
        self.calls = []

    def converse(self, **call):
        self.calls.append(call)
        blocks = [{"reasoningContent": {"reasoningText": {"text": "[nháp]"}}}, {"text": "[]"}]
        return {
            "output": {"message": {"content": blocks}},
            "usage": {"inputTokens": 1200, "outputTokens": 5},
        }


def test_bedrock_answers_skip_reasoning_and_count_tokens(make_doc):
    client = FakeBedrock()
    model = LlmExtractor(bedrock("deepseek.v3.2", "us-east-1", client))
    assert model.extract(make_doc("Điều 1. Bãi bỏ Điều 4")) == []
    assert model.rejected == []
    assert [(a.tokens_in, a.tokens_out) for a in model.answers] == [(1200, 5)]
    assert client.calls[0]["inferenceConfig"] == {"maxTokens": 8192, "temperature": 0}


def test_claude_is_not_sent_a_temperature():
    client = FakeBedrock()
    bedrock("us.anthropic.claude-haiku-5-5", "us-east-1", client)("chỉ dẫn", "nội dung")
    assert "temperature" not in client.calls[0]["inferenceConfig"]


@pytest.fixture
def claude(tmp_path):
    """Một lệnh `claude` giả: ghi lại cách nó được gọi và trả lời như thật."""

    def make(reply, code=0):
        script = tmp_path / "claude"
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys\n"
            "seen = {'args': sys.argv[1:], 'text': sys.stdin.read(), 'files': os.listdir('.')}\n"
            f"pathlib.Path({str(tmp_path / 'seen.json')!r}).write_text(json.dumps(seen))\n"
            f"print({json.dumps(reply)!r})\n"
            f"sys.exit({code})\n"
        )
        script.chmod(0o755)
        return str(script), tmp_path / "seen.json"

    return make


def test_claude_code_sees_only_the_prompt_and_the_article(claude):
    usage = {"input_tokens": 2, "output_tokens": 7}
    usage |= {"cache_read_input_tokens": 30, "cache_creation_input_tokens": 400}
    command, seen = claude({"is_error": False, "result": "[]", "usage": usage})
    answer = claude_code("claude-haiku-5-5", command)("chỉ dẫn", "nội dung")
    assert answer == Answer("[]", 432, 7)
    call = json.loads(seen.read_text())
    assert (call["text"], call["files"]) == ("nội dung", [])
    assert call["args"][call["args"].index("--tools") + 1] == ""
    assert call["args"][call["args"].index("--system-prompt") + 1] == "chỉ dẫn"


def test_a_failed_claude_call_stops_the_scoring(claude):
    command, _ = claude({"is_error": True, "result": "hết hạn mức"})
    with pytest.raises(RuntimeError, match="hết hạn mức"):
        claude_code("claude-haiku-5-5", command)("chỉ dẫn", "nội dung")


def test_a_saved_answer_is_reused_until_the_question_changes(tmp_path):
    asked = []

    def ask(system, text):
        asked.append(text)
        return Answer(f"lần {len(asked)}", 1, 2)

    once = saved(ask, tmp_path / "model")
    assert once("p", "a") == once("p", "a") == Answer("lần 1", 1, 2)
    assert once("prompt mới", "a").text == "lần 2"
    assert saved(ask, tmp_path / "model-khac")("p", "a").text == "lần 3"


def test_the_model_is_told_the_number_of_a_law_named_only_in_words(make_doc):  # 53/2026/QH16
    headings = []

    def ask(system, text):
        headings.append(text.split("\n\n")[0])
        return Answer("[]")

    lines = (
        "Căn cứ Luật Bảo hiểm xã hội số 41/2024/QH15;",
        "Điều 1. Sửa đổi, bổ sung một số điều của Luật Bảo hiểm xã hội",
        "1. Sửa đổi khoản 1 Điều 2 như sau:",
    )
    name = "Luật Sửa đổi, bổ sung một số điều của Luật Bảo hiểm xã hội số 53/2026/QH16"
    LlmExtractor(ask).extract(make_doc(*lines, docNum="53/2026/QH16", title=name))
    named = "Nghị định sửa đổi Nghị định số 1/2020/NĐ-CP"
    LlmExtractor(ask).extract(make_doc(*lines, docNum="2/2026/NĐ-CP", title=named))
    assert headings == [
        f"53/2026/QH16: {name}\nVăn bản bị sửa có số hiệu 41/2024/QH15.",
        f"2/2026/NĐ-CP: {named}",
    ]
