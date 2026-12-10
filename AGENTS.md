# MyTruyen Backend — Agent Guidelines

## 1. Repository Layout
- `app/`: FastAPI backend (SQLModel, PostgreSQL, asyncpg, RabbitMQ, ARQ, `app/dashboard/` Data Platform observability).
- `f2llm/`: Standalone F2LLM semantic search / pgvector embedding service (`f2llm/src/`, `f2llm/tools/catalog/`, `f2llm/deploy/`).
- `search_harness/`: Private AI story search service (OpenRouter LLM + private SearXNG).
- `alembic/`: Database migrations (must keep a single Alembic head).
- `tests/`: Backend test suite (runs on in-memory SQLite via `tests/conftest.py`).

## 2. Hard Guardrails
- **Keep temporarily disabled features intact**: Do NOT delete legacy/paused endpoints or utilities unless explicitly asked (e.g. `/api/v1/search/meili`, `/hybrid`, `/audio`, `/youtube`, `audio_transcription.py`, `youtube_downloader.py`, `arq.py`, `rabbitmq.py`).
- **Data Platform SQL integrity**:
  - Preserve book grain (`1 row / book`) in analytics/dashboard queries by pre-aggregating child tables in CTEs and querying M:N bridge tables (`book_genre_link`, `book_tag_link`) separately to avoid fan-out.
  - Keep core queries compatible with both PostgreSQL (production) and SQLite (tests). Guard PostgreSQL-only schemas (`mytruyen_search.*`) by dialect and `to_regclass(...)` checks.
- **Security & Privacy**:
  - Escape all dynamic values in HTML/SVG outputs (`html.escape` in Python, `textContent` / DOM APIs in JS — never unsafe `innerHTML`).
  - Never expose unpublished data or admin-only endpoints without `CurrentAdmin`.
  - Never commit `.env`, secrets, `CLAUDE.md`, or `CODEX_HISTORY.md`.

## 3. Git, Branching & PR Standard
- **Never push directly to `master` or `main`** and avoid `[skip ci]` on `master`. Always work on a short-lived branch created from `origin/master` (`feat/<topic>`, `fix/<topic>`, `refactor/<topic>`, `chore/<topic>`).
- **Scope**: Keep each PR focused on a single concern (separate repo cleanup/refactors from feature work when practical).
- **Commits & PR titles**: Use Conventional Commits (`feat(dashboard): ...`, `fix(search): ...`, `chore(repo): ...`).
- **Opening a PR**:
  1. Run relevant tests (`pytest` for touched modules, `f2llm` pytest if `f2llm/` changed) and validate YAML/JS syntax if touched.
  2. Fill out `.github/pull_request_template.md` with real verification outputs and open the PR via `gh pr create --base master`.
  3. Never merge a PR automatically without explicit user approval.
