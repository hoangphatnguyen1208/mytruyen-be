# MyTruyen Search Harness

Set SEARXNG_SECRET to a randomly generated secret in the private Compose .env file. Run the private services with `docker compose up -d --build searxng search-harness` and run the updated BE on the same Compose network. Set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` (a chat model) in the Compose environment. OpenRouter handles planning and claim review. Web queries go to the private SearXNG JSON API. Provider credentials belong on the server.

The frontend can request catalog results as usual and independently call `POST /api/v1/search/ai`. Render catalog results as soon as they arrive. For an overview, show inline claims only when the status is answered; otherwise leave the catalog results visible and offer research. Research can show partial claims and the missing information. Render claim text as plain text with its source links beside it.

```json
{"query":"Tôi nhớ nhân vật chính tên Hàn Lập, đó là truyện nào?","mode":"research","history":[]}
```

For a follow-up, pass up to eight recent turns as objects with role (user or assistant) and content. Keep them in the browser session. The harness keeps the most recent 4,000 characters for context, with the current query supplied separately. Each request independently checks its sources. No conversation database is required.

## Evidence handling

- Each lookup ranks at most 30 candidates using title and passage overlap, story signals and host diversity. The harness removes duplicate URLs and common tracking parameters, keeps up to five hits and reads the top three in parallel.
- Reads use public HTTP(S) addresses on default ports, validated DNS and a pinned connection. Each page has a five-second timeout and a 512 KiB download limit. A matching passage from HTML or plain text replaces the search snippet when available. Pages requiring JavaScript, login or unsupported encoding may only yield a snippet.
- A separate model call checks proposed claims against the current evidence, including possible contradictions. Each published claim needs a source with a matching quotation. This checks attribution mechanically. Semantic support still depends on the reviewer model. Review calls consume the same budget as planning.
- The current evidence window holds up to nine sources. Research can try a new query after a failed review. Repeated queries stop the loop, and after two consecutive searches with no new usable sources the planner gets a final synthesis turn.
- Model calls request JSON mode with low reasoning effort, since reasoning tokens use the same completion limit, and the harness ignores code fences or prose around the object. A malformed or truncated reply is retried once with a larger completion limit, within the same deadline and budget.

Overview permits one web lookup. Research continues while a new query could resolve a gap. Both modes share a wall-clock deadline and a per-request estimated spending budget. Configure HARNESS_TIMEOUT_SECONDS, HARNESS_BUDGET_USD, HARNESS_INPUT_PER_MILLION and HARNESS_OUTPUT_PER_MILLION. Each model call reserves an input/output allowance at the configured OpenRouter routing price ceilings. When available, the reported usage cost replaces that reservation. An upstream outage before usable findings yields HTTP 503. Catalog search remains available independently.
