# CLAUDE.md — TallyTrail

You are building **TallyTrail** for Team Prime Logic (#AI4Elections Hackathon, Track 2).
Read this file fully at the start of every session. It overrides your defaults.

## 1. What TallyTrail is

A result-sheet integrity platform. INEC officers, party agents and observers each upload a
photo of the same polling unit's result sheet (Form EC8A). Uploads are sealed: no organisation
can see another's figures until the unit is revealed. TallyTrail reads each sheet (OCR), runs
exact arithmetic rules, compares the copies, explains every discrepancy in plain language, and
records every action in a tamper-evident ledger that anyone can verify offline.

It **never** declares results, shows totals by party, predicts winners, or accuses anyone.
All data is synthetic.

## 2. Sources of truth (in this order)

1. `docs/api-contract.md`: every endpoint, request, response, error code and role. Implement it **exactly**.
2. `docs/schema.sql`: the database design. SQLAlchemy models and Alembic migrations must produce it.
3. `docs/spec.md`: the product specification (behaviour, rules, edge cases).
4. The task prompt for the current task (`tasks/<ID>.md`).

If two sources disagree, **stop and report the conflict**. Do not pick one silently.

## 3. Golden rules

1. **Do not guess.** If something is not specified, ask in your report or follow the closest
   explicit rule and list it under "Assumptions". Never invent endpoints, fields or behaviour.
2. **Do not deviate.** If you believe the spec or contract is wrong or could be better, finish
   the task as written, then explain your recommendation under "Recommendations". Only change
   the design when the user approves.
3. **Stay in scope.** Build only what the current task lists. Do not refactor unrelated code.
4. **Every task ends green:** `ruff check`, `ruff format --check`, `mypy`, and `pytest` all pass.
5. **Every state change writes a ledger entry in the same database transaction** (see §8).
6. **Never log or return secrets:** passwords, PINs, one-time codes (except the single approval
   response that returns the code), tokens, private keys.

## 4. Stack (fixed)

| Area | Choice |
| --- | --- |
| Language | Python 3.12 |
| API | FastAPI, Uvicorn, python-multipart (multipart uploads) |
| Database | PostgreSQL 16, SQLAlchemy 2.0 **async** + asyncpg, Alembic |
| Validation | Pydantic v2, pydantic-settings |
| Auth | argon2-cffi (Argon2id), PyJWT (HS256 access tokens) |
| Crypto | `cryptography` (Ed25519 server keys, ECDSA P-256 verification) |
| Images | Pillow, imagehash |
| HTTP client | httpx (OCR providers; also used by tests) |
| Tests | pytest, pytest-asyncio, httpx `AsyncClient`, real Postgres (no DB mocks) |
| Tooling | uv, ruff (lint + format), mypy (strict on `app/`) |
| Infra | Docker Compose |

Do not add a dependency that is not listed without asking first (explain why in your report).

## 5. Repository layout

```
tallytrail/
  backend/
    pyproject.toml
    alembic.ini
    migrations/              Alembic versions
    app/
      main.py                app factory, routers, middleware
      core/                  config, logging, errors, time, ids, canonical json, crypto helpers
      db/                    base, session, models/ (one module per aggregate)
      api/
        deps.py              auth, db session, role guards, org scoping
        v1/                  one router module per resource (auth.py, orgs.py, invites.py, ...)
      schemas/               Pydantic request/response models, mirroring the contract
      services/              business rules (no HTTP, no raw SQL strings)
      repositories/          database queries only
      ledger/                append, verify, merkle
      worker/                job runner and job handlers
    tests/
      conftest.py
      unit/
      integration/
  mobile/  web/  generator/  verify/  mock-irev/  mock-api/
  docs/    data/   tasks/
  docker-compose.yml
```

## 6. Architecture rules

- **Layers:** routers → services → repositories. Routers handle HTTP only (parse, call one
  service, map result to a response schema). Services hold business rules and transactions.
  Repositories hold queries. A router never imports a repository.
- **Transactions:** one transaction per request, opened in the service layer
  (`async with session.begin()`). The ledger append happens inside it.
- **Organisation scoping:** every query on org-owned data (uploads, fields, flags, invites,
  assignments, exports) takes the caller's `org_id` from the auth context, never from the request.
- **Response schemas** are explicit Pydantic models. Never return ORM objects.
- **Pure functions** for anything that decides: rule checks, reconciliation, canonical JSON,
  hashing, Merkle trees. They take values and return values; they are unit-tested without a DB.

## 7. Conventions

- **IDs:** UUID v4 for every primary key, except the bigserial keys `ledger_entries.seq`, `jobs.id`,
  `merkle_roots.id` and `flag_events.id` (ordered, internal sequences).
- **Time:** timezone-aware UTC everywhere. JSON timestamps are ISO 8601 with `Z`,
  e.g. `2026-12-13T09:15:02.123456Z`. Use `app.core.time.utcnow()`; never `datetime.now()`.
- **Public identity:** outside a user's own organisation, people appear only as pseudonyms
  (`OFF-3a9c1f`, `ADM-77b2e0`). Never expose names, emails or phones across organisations.
- **Errors:** raise `AppError(code, message, status)` from services; one exception handler
  renders `{"error": {"code", "message", "request_id", "details"?}}`. Codes are listed in the contract.
- **Naming:** snake_case for Python and JSON fields; UPPER_SNAKE for enum values and error codes.
- **Config:** all settings via environment variables read by `app.core.config.Settings`.
  Document each in `.env.example`. No secret defaults in code.
- **Type hints** on every function. No `Any` in `app/` unless justified in a comment.
- **Docstrings** on public service functions: one line saying what it does and what it raises.

## 8. Ledger rule

Every create, update or decision (login, invite proposed or approved, upload, extraction,
flag, closure, reveal, export, revocation) calls `ledger.append(session, event_type, actor, payload)`
inside the same transaction. If the ledger write fails, the whole action rolls back.
`actor` is a pseudonym or `"system"`. Payloads never contain secrets or names.

**Exemptions (no ledger entry):** session-token housekeeping (`/auth/refresh`, `/auth/logout`),
failed logins (they are rate-limit counters, not decisions), rate-limit counter writes, lazy invite
expiry (derived from `expires_at`), job-queue bookkeeping (claim, retry, done — the handlers record
their own decisions), rebuilding the `unit_summaries` cache (derived from flags that are recorded), and operator seed commands (`load-units`, `create-platform-admin`). `LOGIN` on success **is** recorded.

## 9. Testing rules

- Tests run against a real Postgres database `tallytrail_test` (created by Docker Compose).
- **Isolation (since HK-02):** each test runs inside one outer transaction that is rolled back; service
  `session.begin()` calls become savepoints. Import `create_app`, `get_sessionmaker` and `get_engine` from
  `tests.db`, never from `app.*`, in tests.
- Mark a test `@pytest.mark.committing` **only** if it needs real commits (concurrency across sessions,
  subprocesses, sequence values). Those run on a truncated database instead. Mark slow tests `@pytest.mark.slow`.
- Use `make test-fast` while working; run `make test` before the report.
- Name tests after behaviour: `test_self_approval_is_refused`.
- Every "Done when" item in the task prompt becomes at least one named test.
- No network calls in tests. External services (OCR) are faked behind an interface.

## 10. Git

- Branch per task: `be-08-invites`. Conventional commits with the task ID:
  `feat(BE-08): approve invite with second admin`.
- Never commit `.env`, keys, or generated images.

## 11. Report at the end of every task

Reply with exactly these sections:

1. **Built:** files created or changed, one line each.
2. **Tests:** the command you ran and the result (counts).
3. **Done-when checklist:** each item from the task with ✅ or ❌.
4. **Assumptions:** anything you decided that the docs did not state.
5. **Recommendations:** changes you think would improve the design (not applied).
6. **Next:** anything the next task must know.
