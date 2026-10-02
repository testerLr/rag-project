# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

An internal team tool: upload documents → chunk & embed → index into a vector DB → answer questions over them with RAG. FastAPI backend + Vue 3 frontend.

**All five milestones are built.** M1 skeleton (login/users/KB CRUD) → M2 ingestion (upload → parse → chunk → embed → pgvector, arq worker, document status machine) → M3 retrieval & QA (two-stage retrieval with rerank, `<think>` stripping, SSE streaming, citations) → M4 frontend (drag-drop upload with progress, batch operations, QA page, user management) → M5 close-out (integration tests, Chinese validation errors, deployment docs).

Note what is *not* here: there is **no object-storage middleware**. Original files land on the local filesystem behind the `ObjectStore` protocol (`app/storage/objects.py`); MinIO was dropped on 2026-10-02 because the deployment environment could not pull the image. Also no `qa_logs` table — Q&A writes structured logs only, by design (design doc §5, "关于不建 qa_logs 表").

Authoritative docs:
- `docs/superpowers/specs/2026-10-01-rag-platform-design.md` — the approved design (tech choices, data model, permissions, all five milestones)
- `docs/superpowers/plans/2026-10-01-m1-skeleton.md` — M1
- `docs/superpowers/plans/2026-10-01-m2-ingestion.md` — M2
- `docs/superpowers/plans/2026-10-01-m3-retrieval-qa.md` — M3
- `docs/superpowers/plans/2026-10-02-m4-frontend-complete.md` — M4
- `docs/superpowers/plans/2026-10-02-m5-close-out.md` — M5
- `docs/部署说明.md` — 新机器从零到能用，含 nginx 的 SSE 配置与故障排查表
- `docs/M1-验收与中间件清单.md` — what middleware is needed, how to run it, and every verification still outstanding (§6 = M3, §7 = M4, §8 = M5)
- `.superpowers/sdd/progress.md` — git-ignored working ledger: per-task history, every deferred verification, known residual issues

## Commands

Backend (`cd backend`; use `.venv/bin/python` on Linux/macOS):

```bash
.venv/Scripts/pip install -e ".[dev]"        # first time
.venv/Scripts/alembic upgrade head           # create schema — required before uvicorn
.venv/Scripts/uvicorn app.main:app --reload  # http://localhost:8000
.venv/Scripts/arq app.worker.WorkerSettings  # separate terminal — ingestion worker
.venv/Scripts/pytest -v
.venv/Scripts/pytest tests/test_auth_api.py::test_login_with_wrong_password_returns_401 -v  # single test
```

**Run the Docker-free subset first when iterating** — it takes ~11s instead of ~10min (the DB
files retry container startup and time out):

```bash
.venv/Scripts/pytest tests/test_security.py tests/test_health.py tests/test_config.py \
  tests/test_logging_setup.py tests/test_chunking.py tests/test_embedding.py \
  tests/test_parsers_docx.py tests/test_parsers_pdf.py tests/test_parsers_text.py \
  tests/test_parsers_url.py tests/test_rerank.py tests/test_retrieval.py \
  tests/test_think_filter.py tests/test_prompt.py tests/test_chat_client.py \
  tests/test_qa.py tests/test_storage_objects.py tests/test_sse_framing.py -q
```

Frontend (`cd frontend`):

```bash
npm install
npm run dev                       # http://localhost:5173, proxies /api → :8000
npm test                          # vitest run
npx vitest run src/api/client.test.ts        # single file
npx vitest run -t 'localStorage 里有 token'  # single test by name
npm run build                     # vue-tsc -b && vite build
```

Middleware: `docker compose up -d` brings up postgres (`pgvector/pgvector:pg17`) and redis. That is the whole list — Redis drives the arq worker, and there is no MinIO.

**Most backend tests need Postgres.** `tests/conftest.py` starts a `pgvector/pgvector:pg17` testcontainer unless `TEST_DATABASE_URL` is set, so everything touching the DB (`test_auth_api.py`, `test_users_api.py`, `test_knowledge_bases_api.py`, `test_documents_api.py`, `test_ingestion.py`, `test_chat_api.py`, `test_migrations.py`, `test_vector_store.py`, `test_worker.py`, …) fails at container startup without Docker. The Docker-free list above is the usable smoke check on a machine without Docker.

## Backend architecture

Layered, one direction: `config` → `db` → `models` → `schemas` → `deps` → `routers`.

- `app/config.py` is the **only** place that reads environment variables. Everything else imports the `settings` singleton. Chat and embeddings come from **two different vendors** (MiniMax / Alibaba Bailian), so there is no single `OPENAI_BASE_URL` — keys and base URLs are prefixed per purpose.
- `app/db.py` owns the async engine, `SessionFactory` and the `get_session` dependency. All DB access is async — never introduce a sync `Session`.
- `app/deps.py` is the auth seam, and the file to read before adding any protected route. `CurrentUser` = any logged-in user; `AdminUser` = admin-only, raising 403. Both are `Annotated[...]` aliases used as parameter types.
- `app/security.py` — pwdlib password hashing, PyJWT encode/decode. `verify_password` returns `False` (not raises) on a malformed stored hash, so storage corruption yields a 401 rather than a 500.
- `app/seed.py` — `ensure_admin_user()`, run from the FastAPI `lifespan` on **every startup**. It is idempotent by username: promotes an existing same-named non-admin, no-ops if an admin already exists, and only inserts when there is no admin at all. Because it runs at startup, **the database must exist and be migrated or `uvicorn` will not boot.**
- `app/main.py` mounts routers under `/api/...` and defines `/api/health`.
- `app/providers.py` is where external resources (object store, embedder, vector store, reranker, chat client, task queue) are assembled as FastAPI dependencies. Tests replace them with `dependency_overrides`. **Never add caching to these factories** — overrides match by dependency object identity, so `@lru_cache` makes tests silently hit the real thing.
- `app/services/` holds the pipeline, all of it testable without HTTP or Redis: `parsers/` → `chunking` → `embedding` → `vector_store` (ingestion), and `retrieval` → `rerank` → `prompt` → `think_filter` → `chat` → `qa` (QA). `routers/chat.py` only translates the `QaEvent` stream into SSE.
- `app/routers/chat.py` is the only streaming route. Two things there are load-bearing: it **closes its DB session before returning the `StreamingResponse`** (a `yield` dependency is torn down only after the body completes, which for a stream is minutes), and it handles `asyncio.CancelledError` separately so a client disconnect actually cancels the upstream LLM call.

### Rules the codebase enforces

- Every API path is prefixed `/api`. Every error is FastAPI's `{"detail": "..."}` with `detail` as **Chinese natural language** — the frontend shows these strings to users verbatim, so English or code-like messages are a bug. This includes 422s: `app/main.py` registers a `RequestValidationError` handler that runs pydantic's errors through `humanize_validation_errors()` (`app/errors.py`), so `detail` is a Chinese **string**, not FastAPI's default array. Front-end validation is UX, not the defence — new forms still get the backend's wording, so route any new validation error type through that mapping.
- Roles are exactly `"admin"` / `"user"`, always via `UserRole.X.value`. Never write the literal.
- `passlib` and `python-jose` are **banned** (unmaintained); use `pwdlib` and `PyJWT`.
- UUID primary keys; `DateTime(timezone=True)` with `server_default=func.now()`.
- Login must return the **same** message for unknown-username and wrong-password, and must check the password *before* `is_active`, so a wrong password cannot reveal that an account exists.
- Permission model: knowledge bases are **shared**. Any logged-in user may read; only admins may create/update/delete. Documents follow the same split.
- **`retrieve()` converts cosine distance to similarity once**, at `app/services/retrieval.py`, and the rest of the chain compares similarity (higher = better). Recall returns *distance*; the reranker returns *relevance*. They point in opposite directions and mixing them silently reorders results — the one place this is allowed to happen is that single line.
- **The reranker's `index` is untrusted input.** It comes from an external service, so `retrieve()` bounds-checks it (`0 <= index < len(candidates)`) and drops out-of-range hits with an ERROR log. A too-large index used to raise `IndexError` out of the QA route; a **negative** one was worse — Python wraps it, so the answer cited the wrong chunk with no error at all. Never index the candidate list with a reranker result directly.
- **Two score fields are logged for every question** (`hits[].similarity` and `hits[].rerank_score`). There is no `qa_logs` table by design, so the log line is the only way to tell "retrieval missed it" from "the model answered badly." Keep it complete.
- Documents carry `progress` (0–100). It is **stage granularity**, not a smooth estimate: 15 parsing / 40 chunking / 45→95 by embedding batch / 100 ready. A failed document **keeps** the progress it reached so the UI can show where it died.
- Users: `PATCH /api/users/{id}` refuses to deactivate the caller's own account (400) and refuses to remove the last active admin (409). The UI greys those controls out, but the backend is the only judge.

### Two patterns worth copying, not reinventing

**Concurrency backstop.** A unique-constraint route does a `SELECT` pre-check for the friendly 409, *and* wraps its `commit()` in `try/except IntegrityError` that rolls back and raises a byte-identical 409 — otherwise two concurrent requests both pass the pre-check and the loser returns 500. Implemented in `routers/users.py` (create) and `routers/knowledge_bases.py` (create and rename). Follow it for any new unique column.

**PATCH semantics.** Both update handlers branch on pydantic's `model_fields_set` — key *presence* means intent to set. An explicit `null` is honored only for nullable columns (`description`); for NOT NULL columns it is ignored rather than written. Plain `is not None` checks cannot clear a field and are the bug this replaced.

### Migrations

Every migration here is **hand-written**, because autogenerate needs a live database. The chain is `0001` initial schema → `0002` pgvector extension (its `downgrade()` is deliberately a no-op, for the reason in the file) → `0003` documents/chunks → `0004` documents.progress.

**Run `alembic history` before adding a migration.** Two files with the same `revision` string produce "Revision N is present more than once" or a split head, and neither is obvious from the file you just wrote. M4's migration started life as `0003` and had to be renumbered.

`tests/conftest.py` builds the schema with `Base.metadata.create_all`, not `alembic upgrade head` — so a wrong migration passes every DB test. `tests/test_migrations.py` closes that hole by asserting `compare_metadata` finds no drift; run it whenever models change.

**A migration that does anything beyond table DDL must be mirrored in the `engine` fixture.** Migration 0002 is the worked example — it creates the pgvector extension, but tests never run migrations, so `conftest.py` creates it too. Skip that and you get the worst failure shape: the drift test passes while every test touching a vector column fails.

## Frontend architecture

- `src/api/client.ts` — the single axios instance (`baseURL: '/api'`), the token interceptor, `extractErrorMessage`, and `handleUnauthorized()` / `extractDetail()`. Token lives in `localStorage` under `TOKEN_KEY`. On 401 the interceptor clears the token and calls the handler registered from `main.ts` (which redirects to login). `extractErrorMessage` understands the backend's `detail` in both string and 422-array form — **use it, don't write another error extractor.** Requests that bypass axios (only `api/chat.ts` does, because SSE needs `fetch`) must call `handleUnauthorized()` and `extractDetail()` themselves.
- `src/api/*.ts` — thin typed wrappers, one per backend resource.
- `src/stores/auth.ts` — Pinia store; `isAdmin` is derived from `user.role === 'admin'`. Admin-only UI is gated on it.
- `src/stores/chat.ts` — survives route changes on purpose: the conversation and the last retrieval summary (`lastMeta`) persist while you browse elsewhere.
- `src/utils/sse.ts` — incremental SSE frame parser. Network chunks have nothing to do with frame boundaries, so it buffers and only emits on a blank line. Reuse it; don't hand-roll `split('\n\n')` on a stream.
- `src/router/index.ts` — routes `login`, `chat` (the default page), `kbs`, `documents`, `users`. `documents` and `users` carry `meta: { adminOnly: true }`; the guard redirects unauthenticated users to `login` with a `redirect` query param, and re-fetches the user via `fetchMe()` when the store is empty (so `isAdmin` is correct after a page refresh).
- **Batch operations are front-end loops over the single-item endpoints** (`DocumentListView.vue`), not a batch API. They use per-item error collection so a partial failure names the files that failed.

### The `@` alias needs two declarations

`@/...` resolves only if **both** exist: `resolve.alias` in `vite.config.ts` (for the bundler) and `paths` in `tsconfig.app.json` (for tsc/vue-tsc). Having only the first silently breaks type-checking.

## Traps

- **`npx vue-tsc --noEmit` (no `-p`) checks zero files and exits 0.** The scaffold's `tsconfig.json` is solution-style (`"files": []` + project references), so this is a false clean. Use `npm run build` (`vue-tsc -b`) or `npx vue-tsc -p tsconfig.app.json --noEmit`.
- **Don't access `.path` on `app.routes`** — FastAPI 0.142.2 wraps included routers in lazy `_IncludedRouter` objects that raise `AttributeError`. Inspect `app.openapi()['paths']` instead.
- **`import app.seed` rebinds the name `app`** to the package, breaking `from app.main import app`. Import the package module first if you need both.
- Dev-time `.env` uses `POSTGRES_HOST=localhost` / `REDIS_HOST=localhost`, correct only while the app runs on the host and middleware in Compose. Containerizing the backend requires changing these to the service names.
