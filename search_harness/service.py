import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request

from .contract import Claim, SearchRequest, SearchResult
from .reasoning import PLAN, VERIFY, BudgetExhausted, Decision, Model, Review, Settings, checked_claims
from .retrieval import retrieve


def recent_history(body: SearchRequest) -> list[dict]:
    remaining = 4000
    turns = []
    for turn in reversed(body.history):
        if not remaining:
            break
        text = turn.content[-remaining:]
        turns.append({"role": turn.role, "content": text})
        remaining -= len(text)
    return list(reversed(turns))


def merge_evidence(previous: list[dict], incoming: list[dict], claims: list[Claim]) -> list[dict]:
    # Keep cited excerpts across follow-ups, leaving room for new material.
    cited = {str(source.url) for claim in claims for source in claim.sources}
    pinned = [item for item in previous if item["url"] in cited][:4]
    others = [item for item in previous if item not in pinned]
    return (pinned + incoming + others)[:9]


async def verify(model: Model, context: dict, step: Decision, result: SearchResult) -> bool:
    """Replace the draft with checked findings. Return whether any finding was rejected."""
    evidence = context["evidence"]
    visible_ids = {item["id"] for item in evidence}
    findings = [finding for finding in step.findings if visible_ids.issuperset(finding.ids)]
    missing = list(step.missing)
    claims = []
    if findings:
        request = dict(context, task="verify", findings=[item.model_dump() for item in findings])
        review = await model.ask(VERIFY, request, Review)
        claims = checked_claims(findings, evidence, review)
        if any(check.verdict == "conflict" for check in review.checks):
            missing.append("Các nguồn mâu thuẫn về một số chi tiết của truyện.")
    rejected = len(claims) < len(step.findings)
    if rejected:
        missing.append("Một số nhận định chưa có nguồn đối chiếu đáng tin cậy.")
    result.claims = claims
    result.titles = [title for title in dict.fromkeys(step.titles)
                     if any(title.casefold() in claim.text.casefold() for claim in claims)]
    result.missing = missing
    result.assumptions = step.assumptions
    return rejected


async def run_search(body: SearchRequest, config: Settings, client: httpx.AsyncClient):
    model = Model(config, client)
    result = SearchResult(status="insufficient")
    context = {"query": body.query, "mode": body.mode, "history": recent_history(body), "evidence": []}
    queries = []
    seen = set()
    no_progress = 0
    try:
        async with asyncio.timeout(config.harness_timeout_seconds):
            while True:
                can_search = (body.mode == "research" or not queries) and no_progress < 2
                plan = dict(context, task="plan", previous_queries=queries[-8:], can_search=can_search,
                            gaps=result.missing)
                step = await model.ask(PLAN, plan, Decision)
                if step.off_topic:
                    return SearchResult(status="off_topic", searches=len(queries))
                rejected = await verify(model, context, step, result)
                query = " ".join(step.next_query.split())
                if rejected and not query and can_search and body.mode == "research" and context["evidence"]:
                    # One chance per evidence batch to resolve a reviewer's objections.
                    plan.update(gaps=result.missing, retry_rejected=True)
                    retry = await model.ask(PLAN, plan, Decision)
                    query = " ".join(retry.next_query.split())
                if not query:
                    if result.claims:
                        result.status = "partial" if result.missing else "answered"
                    elif not result.missing:
                        result.missing.append("Chưa tìm được nguồn trực tiếp về truyện phù hợp.")
                    return result
                if not can_search or query.casefold() in queries:
                    break
                queries.append(query.casefold())
                result.searches = len(queries)
                incoming = await retrieve(client, config.searxng_url, query, seen)
                for item in incoming:
                    seen.add(item["url"])
                    item["id"] = len(seen)
                no_progress = 0 if incoming else no_progress + 1
                context["evidence"] = merge_evidence(context["evidence"], incoming, result.claims)
    except BudgetExhausted:
        result.missing.append("Đã hết ngân sách để kiểm chứng thêm.")
    except (httpx.HTTPError, TimeoutError, KeyError, IndexError, ValueError, TypeError, AttributeError):
        if not result.claims:
            raise HTTPException(503, "Dịch vụ nghiên cứu chưa thể hoàn tất yêu cầu.") from None
    result.status = "partial" if result.claims else "insufficient"
    result.missing = result.missing or ["Chưa đủ bằng chứng để kết luận các phần còn lại."]
    return result


@asynccontextmanager
async def lifespan(app):
    app.state.settings = Settings()
    async with httpx.AsyncClient(timeout=30) as client:
        app.state.client = client
        yield


app = FastAPI(title="MyTruyen Search Harness", lifespan=lifespan)


@app.post("/search", response_model=SearchResult)
async def search(body: SearchRequest, request: Request):
    config = request.app.state.settings
    if not (config.openrouter_model and config.openrouter_api_key):
        raise HTTPException(503, "Chưa cấu hình nhà cung cấp AI Search.")
    return await run_search(body, config, request.app.state.client)


@app.get("/health")
async def health():
    return {"status": "ok"}
