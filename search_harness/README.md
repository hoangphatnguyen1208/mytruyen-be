# MyTruyen Search Harness

Set SEARXNG_SECRET to a randomly generated secret in the private Compose .env file. Run the private services with `docker compose up -d --build searxng search-harness` and run the updated BE on the same Compose network. Set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` (a chat model) in the Compose environment. The service uses result excerpts from the private SearXNG JSON API. OpenRouter handles LLM inference only. Provider credentials belong on the server.

The frontend can request catalog results as usual and independently call `POST /api/v1/search/ai`. Render catalog results as soon as they arrive. For an overview, show inline claims only when the status is answered; otherwise leave the catalog results visible and offer research. Research can show partial claims and the missing information. Render claim text as plain text with its source links beside it.

```json
{"query":"Tôi nhớ nhân vật chính tên Hàn Lập, đó là truyện nào?","mode":"research","history":[]}
```

For a follow-up, pass up to eight recent turns as objects with role (user or assistant) and content. Keep them in the browser session. Each request independently checks its sources. No conversation database is required.

Overview permits one web lookup. Research continues while a new query could resolve a gap. Both modes share a wall-clock deadline and a per-request estimated spending budget. Configure HARNESS_TIMEOUT_SECONDS, HARNESS_BUDGET_USD, HARNESS_INPUT_PER_MILLION and HARNESS_OUTPUT_PER_MILLION. Each model call reserves a conservative input/output allowance at the configured OpenRouter routing price ceilings. These are local reservations rather than provider invoices. An upstream outage before usable findings yields HTTP 503. Catalog search remains available independently.
