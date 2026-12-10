## Summary
<!-- What problem does this PR solve and why? -->

## Changes
<!-- Bullet list grouped by service/module: app/, f2llm/, search_harness/, alembic/, .github/ -->
- 

## Data, Schema & Pipeline Impact
- [ ] No schema / migration changes
- [ ] Alembic migration included (verified single head & safe downgrade)
- [ ] Preserves query grain (no M:N fan-out) and compatible with PostgreSQL + SQLite tests
- [ ] Downstream impact checked (`mytruyen_search.book_embedding`, `embedding_outbox`, RabbitMQ, `search-harness`)

## Verification
<!-- Exact commands run and observed results -->
```bash
# paste commands and results
```

## Rollout & Rollback
- **Env / VPS config changes required:** None / (list new env vars or compose services)
- **Rollback plan:** Revert PR commit or redeploy previous image tag

## Self-Review Checklist
- [ ] Branch is up to date with `origin/master` and scoped to a single concern
- [ ] No secrets, `.env`, or local notes (`CLAUDE.md`, `CODEX_HISTORY.md`) staged
- [ ] Tests added/updated for new behavior and edge cases
