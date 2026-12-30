import json

import httpx
import pytest

from vnlaw.changes.llm import LlmExtractor
from vnlaw.ingest.vbpl import Forbidden, Vbpl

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


def llm(answer, prompts):
    def handle(request):
        prompts.append(json.loads(request.content)["messages"][1]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    return LlmExtractor("http://model/v1", "m", transport=httpx.MockTransport(handle))


def test_llm_reads_each_article_and_trims_quotes(make_doc):
    answer = (
        '<think>[nháp]</think>```json\n[{"source":"dieu-1","action":"amend",'
        '"target":"1/2020/NĐ-CP#dieu-4","evidence":"Sửa đổi Điều 4"}]\n```'
    )
    prompts = []
    model = llm(answer, prompts)
    doc = make_doc("Điều 1. Sửa đổi Điều 4 như sau:", "“" + "x" * 500 + "”.", "Điều 2. Thi hành")
    events = model.extract(doc)
    assert [e.target for e in events] == ["1/2020/NĐ-CP#dieu-4"] * 2
    assert len(prompts) == 2
    assert "x" * 200 not in prompts[0]


@pytest.mark.parametrize("answer", ["Không có thay đổi.", "[{}]", "[1, 2"])
def test_unreadable_answers_are_recorded_not_hidden(make_doc, answer):
    model = llm(answer, [])
    assert model.extract(make_doc("Điều 1. A")) == []
    assert model.rejected == [("99/2026/NĐ-CP#dieu-1", answer)]
