# TallyTrail mock API

A throwaway server that returns the example responses from `docs/api-contract.md`, so the web and
mobile apps can be built before the real backend is ready. It has no storage, no real validation and
no real signatures, and it is never deployed. All data is synthetic.

## Run

```sh
docker compose --profile mock up mock-api     # http://localhost:8090/api/v1/...
# or, without Docker:
cd mock-api && uv run uvicorn mock_api.main:app --port 8090 --reload
```

## Behaviour

- Every endpoint in contract §3–§11 exists under `/api/v1`, with the contract's success status.
- **Fixtures:** each response body is read from `fixtures/<method>_<resource>.json` on every request,
  so you can edit them without restarting. IDs are fixed UUIDs.
- **Auth:** any `Authorization: Bearer <anything>` is accepted. Routes the contract does not mark
  Public return `401 AUTH_REQUIRED` without one.
- **Demo logins** (`POST /auth/login`, any secret):

  | identifier | role |
  | --- | --- |
  | `officer@demo` | `OFFICER` |
  | `admin@demo` | `ORG_ADMIN` |
  | `platform@demo` | `PLATFORM_ADMIN` |

  Any other identifier returns `401 INVALID_CREDENTIALS`. `GET /me` returns the user for the access
  token you got from login, or the officer for any other token.
- **Error simulation:** send `X-Mock-Error: <CODE>` (any code from contract §1.5) to get that error in
  the contract's shape and status. `RATE_LIMITED` adds `Retry-After: 60`.
- **Uploads:** `POST /uploads` must be `multipart/form-data`; the parts are not checked.
- **Receipts:** the example receipt is signed with a fixed, public demo key, and it verifies against
  `GET /public/server-key`. The key is published and must never be used anywhere else.
- **Binary routes:** `GET /uploads/{id}/image` returns a generated grey PNG, and
  `GET /org/exports/{id}/download` returns a small zip.
- CORS allows every origin. Every response has an `X-Request-ID` header.

## Test

```sh
cd mock-api && uv run pytest
```
