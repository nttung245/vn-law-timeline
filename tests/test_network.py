import json
from datetime import date

import httpx
import pytest

from vnlaw.changes.llm import LlmExtractor, bedrock, openai_style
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
