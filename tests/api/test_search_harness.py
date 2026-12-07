import json

import httpx
import pytest
from fastapi import HTTPException

from search_harness.contract import SearchRequest
from search_harness.service import Settings, run_search


def config(**overrides):
    values = dict(openrouter_api_key="fake", openrouter_model="fixture",
                  harness_budget_usd=1)
    return Settings(**(values | overrides))


async def exercise(decisions, mode="research", **settings):
    calls = []
    history = [{"role": "user", "content": "Tìm truyện tu tiên"}]
    def provider(request):
        assert request.url.host == "openrouter.ai"
        payload = json.loads(request.content)
        if "tools" in payload:
            calls.append("web")
            tool, = payload["tools"]
            assert tool["type"] == "openrouter:web_search" and tool["parameters"]["max_uses"] == 1
            cite = {"type": "url_citation", "url_citation": {"title": "Work",
                    "content": "Story synopsis", "url": f"https://example.org/book/{calls.count('web')}"}}
            return httpx.Response(200, json={"choices": [{"message": {"annotations": [cite]}}]})
        calls.append(request.url.host)
        context = json.loads(json.loads(request.content)["messages"][-1]["content"])
        assert context["history"] == history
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
