import json

import httpx
import pytest
from fastapi import HTTPException

from search_harness.contract import SearchRequest
from search_harness.service import Settings, run_search


@pytest.fixture(autouse=True)
def offline_page_fetch(monkeypatch):
    from search_harness import retrieval

    async def fetch_page(_url):
        return "A story synopsis with enough relevant detail to verify claims safely."

    monkeypatch.setattr(retrieval, "fetch_page", fetch_page)


def config(**overrides):
    values = dict(openrouter_api_key="fake", openrouter_model="fixture",
                  harness_budget_usd=1)
    return Settings(**(values | overrides))


async def exercise(decisions, mode="research", reviews=None, empty_results=False, **settings):
    calls = []
    history = [{"role": "user", "content": "Tìm truyện tu tiên"}]

    def provider(request):
        if request.url.host == "searxng":
            assert request.method == "GET" and request.url.params["format"] == "json"
            assert "authorization" not in request.headers
            calls.append("web")
            row = {"title": "Work", "content": "Story synopsis",
                   "url": f"https://example.org/book/{calls.count('web')}"}
            return httpx.Response(200, json={"results": [] if empty_results else [row]})
        assert request.url.host == "openrouter.ai" and "tools" not in json.loads(request.content)
        calls.append(request.url.host)
        payload = json.loads(request.content)
        context = json.loads(payload["messages"][-1]["content"])
        assert context["history"] == history
        if context.get("task") == "verify":
            if reviews is not None:
                return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(next(reviews))}}]})
            checks = []
            for index, finding in enumerate(context["findings"]):
                source_id = finding["ids"][0]
                source = next(item for item in context["evidence"] if item["id"] == source_id)
                quote = source["excerpt"][:40]
                checks.append({"index": index, "verdict": "supported",
                               "citations": [{"id": source_id, "quote": quote}]})
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"checks": checks})}}]})
        decision = next(decisions)
        if isinstance(decision, int):
            return httpx.Response(decision)
        return httpx.Response(200, json={"choices":[{"message":{"content":json.dumps(decision)}}]})
    body = SearchRequest(query="Còn tác phẩm tương tự?", mode=mode, history=history)
    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
        return await run_search(body, config(**settings), client), calls


async def test_research_can_search_four_times_and_cite():
    steps = [{"next_query":f"truyện {i}"} for i in range(4)]
    result, calls = await exercise(iter(steps + [{"findings":[{"text":"Tác phẩm", "ids":[4]}]}]))
    assert result.searches == 4 and result.status == "answered"
    assert str(result.claims[0].sources[0].url).endswith("/book/4")
    assert calls[0] == "openrouter.ai"


async def test_overview_one_lookup_and_unknown_sources_rejected():
    result, calls = await exercise(iter([{"next_query":"truyện A"},
        {"next_query":"truyện B","findings":[{"text":"Unknown","ids":[9]}]}]), "overview")
    assert result.status == "insufficient" and not result.claims
    assert calls.count("web") == 1


async def test_partial_survives_provider_failure():
    result, _ = await exercise(iter([{"next_query":"truyện A"},
        {"findings":[{"text":"Tác phẩm", "ids":[1]}],"next_query":"tác giả"}, 429]))
    assert result.status == "partial" and result.claims and result.missing


async def test_budget_and_scope():
    result, calls = await exercise(iter([]), harness_budget_usd="0.00001")
    assert not calls and result.status == "insufficient"
    result, calls = await exercise(iter([{"off_topic": True}]))
    assert result.status == "off_topic" and len(calls) == 1
    with pytest.raises(HTTPException) as exc:
        await exercise(iter([429]))
    assert exc.value.status_code == 503


async def test_repeated_search_query_stops_without_duplicate_web_lookup():
    result, calls = await exercise(iter([
        {"next_query": "  cùng một truyện  "},
        {"next_query": "cùng một truyện", "missing": ["Thiếu nguồn thứ hai"]},
    ]))

    assert result.status == "insufficient"
    assert calls.count("web") == 1


def test_video_search_result_is_excluded_from_story_candidates():
    from search_harness.retrieval import _rank, _words

    rows = [{"title": "Truyện tu tiên Hàn Lập review", "url": "https://bilibili.tv/video/123",
             "content": "Đọc truyện tranh tu tiên với Hàn Lập"}]

    assert _rank(rows, set(_words("Truyện tu tiên Hàn Lập")), set()) == []


async def test_unresponsive_search_engines_returns_service_error():
    def provider(request):
        if request.url.host == "searxng":
            return httpx.Response(200, json={
                "results": [], "unresponsive_engines": ["google", "bing"]
            })
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"next_query":"truyện A"}'}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
        with pytest.raises(HTTPException) as exc:
            await run_search(SearchRequest(query="mô tả truyện", mode="research"), config(), client)

    assert exc.value.status_code == 503


def review(verdict, quote="Story synopsis", source=1):
    return {"checks": [{"index": 0, "verdict": verdict,
                        "citations": [{"id": source, "quote": quote}]}]}


async def test_unmatched_quote_cannot_support_a_claim():
    steps = iter([{"next_query": "truyện A"}, {"findings": [{"text": "A", "ids": [1]}]}])
    result, _ = await exercise(steps, "overview", reviews=iter([review("supported", "invented quote")]))
    assert result.status == "insufficient" and not result.claims


async def test_conflict_removes_old_claim_and_research_can_replan():
    steps = iter([
        {"next_query": "truyện A"},
        {"findings": [{"text": "A", "ids": [1]}], "next_query": "tác giả"},
        {"findings": [{"text": "A", "ids": [1]}]},
        {"next_query": "tên gốc"},
        {"findings": [{"text": "B", "ids": [3]}]},
    ])
    reviews = iter([review("supported"), review("conflict"), review("supported", source=3)])
    result, _ = await exercise(steps, reviews=reviews)
    assert result.searches == 3 and result.status == "answered"
    assert [claim.text for claim in result.claims] == ["B"]


async def test_no_stale_claim_on_conflict_and_upstream_error():
    steps = iter([
        {"next_query": "truyện A"},
        {"findings": [{"text": "A", "ids": [1]}], "next_query": "tác giả"},
        {"findings": [{"text": "A", "ids": [1]}]},
        429,
    ])
    with pytest.raises(HTTPException) as exc:
        await exercise(steps, reviews=iter([review("supported"), review("conflict")]))
    assert exc.value.status_code == 503


async def test_budget_exhaustion_cannot_publish_unreviewed_answer():
    steps = iter([{"next_query": "truyện A"}, {"findings": [{"text": "A", "ids": [1]}]}])
    result, calls = await exercise(steps, harness_input_per_million=0,
                                   harness_output_per_million=1, harness_budget_usd="0.006")
    assert calls == ["openrouter.ai", "web", "openrouter.ai"]
    assert result.status == "insufficient" and not result.claims and result.missing


async def test_no_new_evidence_limits_duplicate_work():
    steps = iter([{"next_query": q} for q in ("truyện A", "tên khác", "tìm tiếp")])
    result, calls = await exercise(steps, empty_results=True)
    assert result.status == "insufficient" and calls.count("web") == 2


async def ask_with_replies(*replies, **settings):
    from search_harness.reasoning import PLAN, Decision, Model

    requests = []

    def provider(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": replies[len(requests) - 1]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
        try:
            return await Model(config(**settings), client).ask(PLAN, {"query": "A"}, Decision), requests
        except Exception as error:
            return error, requests


@pytest.mark.parametrize("reply", [
    '{"next_query":"truyện A"}',
    '```json\n{"next_query":"truyện A"}\n```',
    'Đây là kết quả:\n{"next_query":"truyện A"}\nHy vọng hữu ích.',
])
async def test_json_reply_is_read_without_retry(reply):
    step, requests = await ask_with_replies(reply)
    assert step.next_query == "truyện A" and len(requests) == 1
    assert requests[0]["response_format"] == {"type": "json_object"}
    assert requests[0]["reasoning"] == {"effort": "low"}


@pytest.mark.parametrize("bad", [
    None, "", "Không rõ", '{"next_query":"truyện', '{"findings":[{"text":"A","ids":[1]}',
    '{"findings":[{"text":"A","ids":[]}]}',
])
async def test_malformed_reply_is_retried_once_with_more_room(bad):
    step, requests = await ask_with_replies(bad, '{"next_query":"truyện A"}')
    assert step.next_query == "truyện A" and len(requests) == 2
    assert requests[1]["max_tokens"] > requests[0]["max_tokens"]
    assert requests[1]["messages"][0]["content"] != requests[0]["messages"][0]["content"]
    assert requests[1]["messages"][1] == requests[0]["messages"][1]


async def test_malformed_reply_stops_after_one_retry_and_respects_budget():
    from search_harness.reasoning import BudgetExhausted

    error, requests = await ask_with_replies("hỏng", "vẫn hỏng")
    assert isinstance(error, ValueError) and len(requests) == 2
    # The budget covers the first attempt but not the larger second one.
    error, requests = await ask_with_replies(
        "hỏng", harness_input_per_million=0, harness_output_per_million=1, harness_budget_usd="0.003")
    assert isinstance(error, BudgetExhausted) and len(requests) == 1


async def test_malformed_review_is_retried_before_publishing_claims():
    steps = iter([{"next_query": "truyện A"}, {"findings": [{"text": "A", "ids": [1]}]}])
    result, calls = await exercise(steps, reviews=iter([{"checks": "ok"}, review("supported", "story synopsis")]))
    assert result.status == "answered" and [claim.text for claim in result.claims] == ["A"]
    assert calls.count("openrouter.ai") == 4


async def test_only_titles_named_in_verified_claims_are_returned():
    steps = iter([{"next_query": "truyện A"}, {
        "findings": [{"text": "Truyện là Phàm Nhân Tu Tiên", "ids": [1]}, {"text": "Hoặc Già Thiên", "ids": [1]}],
        "titles": ["Phàm nhân tu tiên", "Phàm nhân tu tiên", "Già Thiên", "Kiếm Lai"]}])
    checks = {"checks": [review("supported", "story synopsis")["checks"][0],
                         {"index": 1, "verdict": "unsupported"}]}
    result, _ = await exercise(steps, "overview", reviews=iter([checks]))
    assert len(result.claims) == 1 and result.titles == ["Phàm nhân tu tiên"]


def test_history_keeps_latest_correction():
    from search_harness.service import recent_history

    turns = [{"role": "user", "content": str(i) * 2000} for i in range(7)]
    turns.append({"role": "user", "content": "Đính chính tên nhân vật"})
    context = recent_history(SearchRequest(query="Truyện gì?", history=turns))
    assert sum(len(turn["content"]) for turn in context) <= 4000
    assert context[-2:] == turns[-2:]


async def test_be_calls_private_service_and_validates_public_contract(monkeypatch):
    from app.core.config import settings
    from app.main import app as backend
    from search_harness.service import app as harness

    def provider(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"off_topic":true}'}}]})

    path = settings.API_V1_STR + "/search/ai"
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(provider)) as provider_client,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=harness), base_url="http://harness") as private,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=backend), base_url="http://be") as public,
    ):
        monkeypatch.setattr(backend.state, "harness_client", private, raising=False)
        monkeypatch.setattr(harness.state, "settings", config(), raising=False)
        monkeypatch.setattr(harness.state, "client", provider_client, raising=False)
        response = await public.post(path, json={"query": "weather"})
        assert response.status_code == 200 and response.json()["status"] == "off_topic"
        assert (await public.post(path, json={"query": "  "})).status_code == 422
        harness.state.settings = config(openrouter_api_key=None)
        assert (await public.post(path, json={"query": "story"})).status_code == 503
