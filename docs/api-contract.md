# TallyTrail API contract v1.8

Status: approved for build, 14 Dec 2026.

Changes in v1.8: an upload is late if its unit is already closed **or revealed** (§8).

Changes in v1.7: automatic reveal covers only units with at least one upload (§9).

Changes in v1.6: a platform admin approves an organisation's second-admin invite while the org has only one admin (§7).

Changes in v1.5: `UPLOAD_REJECTED` payload names `error_code`; oversized images are refused while streaming (§8).

Changes in v1.4: invite accept lists `ACCOUNT_DISABLED` and `CONFLICT`; code matching maps I/L → 1 and O → 0 (§7).

Changes in v1.3: free-text reasons are permanent (§1.9); uploads only during POLLING or CLOSED (§8);
`pu_code` stored as its number (§8).

Changes in v1.2: signed-link routes added to §13; invite rules clarified (open-invite conflict, revoke
conflict, lazy expiry); org names unique case-insensitively; suspend allowed from PENDING or APPROVED.

Changes in v1.1: `POST /auth/logout` is public and authorised by the refresh token alone (§4, §13);
stored emails are always lowercase (§1.1). This file is the single source of truth for every
endpoint. Backend, web and mobile implement it exactly. Changes need team approval and a
version bump at the top of this file.

---

## 1. Conventions

### 1.1 Base

- Base path: `/api/v1`. JSON in and out (`Content-Type: application/json`), except `POST /uploads` (multipart).
- All field names are `snake_case`. Enum values are `UPPER_SNAKE`.
- Timestamps: ISO 8601 UTC with `Z` and microseconds, e.g. `"2026-12-13T09:15:02.123456Z"`.
- IDs: UUID v4 strings, except `ledger_seq` (integer).
- Polling-unit IDs: `SIM-#####` (from the starter data), e.g. `"SIM-00012"`.
- Emails are normalised (trimmed, lowercased) on input and stored lowercase; lookups compare exactly.

### 1.2 Authentication

- `Authorization: Bearer <access_token>` on every endpoint except those marked **Public**.
- Access token: JWT HS256, lifetime 15 minutes. Claims: `sub` (user id), `org` (org id),
  `role`, `pse` (pseudonym), `iat`, `exp`, `jti`.
- Refresh token: opaque random 32 bytes, base64url, lifetime 7 days, single use (rotated on refresh).

### 1.3 Roles

| Role | Description |
| --- | --- |
| `PLATFORM_ADMIN` | TallyTrail operator. Belongs to the PLATFORM organisation. |
| `ORG_ADMIN` | Admin of an INEC, PARTY or OBSERVER organisation. |
| `OFFICER` | Uploader. Source role comes from the organisation type: INEC officer, party agent, or observer. |

"Officer of unit X" means an `OFFICER` with an active assignment to unit X in the current election.

### 1.4 Lists and pagination

Lists return:

```json
{ "items": [ ... ], "next_cursor": "eyJpZCI6IjEyMyJ9" }
```

- Query params: `limit` (default 50, max 200), `cursor` (opaque, from the previous page).
- `next_cursor` is `null` on the last page.

### 1.5 Errors

Every error uses one shape:

```json
{
  "error": {
    "code": "SAME_APPROVER",
    "message": "The admin who proposed an invite cannot approve it.",
    "request_id": "8f1c2e7a-3b0d-4b8e-9a51-6c2f0d9e4a11",
    "details": null
  }
}
```

`details` is `null` or, for `VALIDATION_FAILED`, a list: `[{"field": "pin", "issue": "must be 6 digits"}]`.
Every response carries header `X-Request-ID` with the same value.

| Code | HTTP | Meaning |
| --- | --- | --- |
| `VALIDATION_FAILED` | 422 | Body, query or path failed validation |
| `AUTH_REQUIRED` | 401 | Missing, invalid or expired access token |
| `INVALID_CREDENTIALS` | 401 | Wrong identifier or secret (never says which) |
| `REFRESH_INVALID` | 401 | Refresh token unknown, used, revoked or expired |
| `FORBIDDEN` | 403 | Authenticated but role or scope does not allow this |
| `ORG_PENDING` | 403 | Caller's organisation is not yet approved |
| `ACCOUNT_DISABLED` | 403 | User is inactive |
| `NOT_FOUND` | 404 | Resource does not exist **or is not visible to the caller** |
| `NOT_REVEALED` | 409 | Unit report requested before the unit is revealed |
| `CONFLICT` | 409 | State changed concurrently; retry after reloading |
| `SAME_APPROVER` | 409 | Proposer tried to approve their own invite |
| `INVITE_NOT_APPROVABLE` | 409 | Invite is not in PROPOSED state |
| `INVITE_CODE_INVALID` | 400 | Code unknown, expired, revoked or already used |
| `ROSTER_FROZEN` | 409 | After freeze, a reason (≥ 10 chars) is required |
| `ALREADY_ASSIGNED` | 409 | The org already has an active uploader for this unit |
| `NOT_ASSIGNED` | 403 | Officer is not assigned to this unit |
| `DEVICE_REVOKED` | 403 | Signing device is revoked or unknown |
| `DEVICE_LIMIT` | 409 | User already has an active device (revoke it first) |
| `SIGNATURE_INVALID` | 400 | Capture signature or image hash does not verify |
| `METADATA_PRESENT` | 400 | Image contains EXIF location or device metadata |
| `IMAGE_INVALID` | 400 | Not a JPEG/PNG, unreadable, or larger than 8 MB |
| `DUPLICATE_IMAGE` | 409 | Same image already uploaded for this unit |
| `UNIT_ALREADY_CLOSED` | 409 | Unit already closed or revealed |
| `ALREADY_RESPONDED` | 409 | User already confirmed or disputed this closure |
| `ELECTION_NOT_ACTIVE` | 409 | Action not allowed in the current election phase |
| `RATE_LIMITED` | 429 | Too many requests; header `Retry-After` in seconds |
| `INTERNAL` | 500 | Unexpected error (details logged, never returned) |

### 1.6 Rate limits

| Scope | Limit |
| --- | --- |
| `POST /auth/login` | 5 failed attempts per 15 min per identifier, and per IP |
| `POST /orgs/requests`, `POST /invites/accept` | 10 per hour per IP |
| `POST /uploads` | 30 per minute per user |
| Other authenticated writes | 120 per minute per user |
| Public reads | 300 per minute per IP |

### 1.7 Canonical JSON (used for signatures and hashes)

Bytes produced from a JSON value by:

- object keys sorted by Unicode code point, at every level;
- no whitespace between tokens;
- strings UTF-8, non-ASCII characters written as-is (no `\u` escapes except those JSON requires);
- numbers are integers only (no floats anywhere in signed data); `null` allowed.

Python: `json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
JS: stringify with keys sorted recursively, then UTF-8 encode.

### 1.8 Keys and signatures

| Item | Algorithm | Encoding |
| --- | --- | --- |
| Device key | ECDSA P-256 | Public key as JWK `{"kty":"EC","crv":"P-256","x":"…","y":"…"}` |
| Device key fingerprint | RFC 7638 JWK thumbprint (SHA-256) | base64url, no padding |
| Device signature | ECDSA P-256 over **SHA-256(canonical bytes)** | 64-byte `r‖s`, low-S, base64url no padding |
| Server key | Ed25519 | Public key raw 32 bytes, base64url |
| Server signature | Ed25519 over canonical bytes | 64 bytes, base64url no padding |
| Hashes | SHA-256 | lowercase hex (64 chars) |

### 1.9 Free-text reasons are permanent

Reasons and notes (suspend reason, invite and assignment revoke reasons, post-freeze invite reason, closure
dispute note) are written into the ledger, which can never be edited. They must not contain personal details
(names, phone numbers, addresses). Interfaces show this hint beside every reason field. Max 500 characters.

---

## 2. Shared objects

### 2.1 User (self view, `UserMe`)

```json
{
  "id": "5c7e2d1a-9f4b-4c3e-8a2d-1b6f0e9c7d55",
  "pseudonym": "OFF-3a9c1f",
  "display_name": "Amina Bello",
  "email": null,
  "phone": "+2348030000001",
  "role": "OFFICER",
  "org": {
    "id": "0b8f4e2c-6a1d-4f7e-9c3b-2d5a8e1f0c44",
    "name": "INEC Demo",
    "type": "INEC",
    "status": "APPROVED",
    "party_label": null
  },
  "assignments": [
    {
      "id": "a1f0c9e8-7d6b-4a5c-9e3f-2b1d0c8a7e66",
      "election_id": "e3d2c1b0-a9f8-4e7d-8c6b-5a4f3e2d1c77",
      "pu_id": "SIM-00012",
      "unit": { "pu_id": "SIM-00012", "state": "Benue", "lga": "Benue LGA-1", "ward": "Benue L1-W3", "registered_voters": 718 },
      "is_post_freeze": false,
      "assigned_at": "2026-12-10T08:00:00.000000Z"
    }
  ],
  "active_device": { "id": "d9e8f7a6-b5c4-4d3e-8f2a-1b0c9d8e7f88", "key_fingerprint": "q2m3…", "registered_at": "2026-12-10T08:05:12.000000Z" }
}
```

`assignments` is `[]` for admins. `active_device` is `null` if none.

### 2.2 Organisation (`Org`)

```json
{ "id": "…", "name": "Party A Demo", "type": "PARTY", "status": "APPROVED", "party_label": "A", "created_at": "…", "approved_at": "…" }
```

`type`: `PLATFORM | INEC | PARTY | OBSERVER`. `status`: `PENDING | APPROVED | SUSPENDED`.
`party_label`: `A`–`E` for PARTY, otherwise `null`.

### 2.3 Election (`Election`)

```json
{
  "id": "e3d2c1b0-a9f8-4e7d-8c6b-5a4f3e2d1c77",
  "name": "Demo Governorship Election 2026",
  "polls_open_at": "2026-12-14T07:30:00.000000Z",
  "polls_close_at": "2026-12-14T13:30:00.000000Z",
  "roster_freeze_at": "2026-12-12T07:30:00.000000Z",
  "auto_reveal_after_hours": 24,
  "phase": "FROZEN"
}
```

`phase` is computed from the current time:
`BEFORE_FREEZE` (now < freeze) → `FROZEN` (freeze ≤ now < open) → `POLLING` (open ≤ now < close) → `CLOSED` (now ≥ close).

### 2.4 Unit (`Unit`)

```json
{ "pu_id": "SIM-00012", "zone": "North Central", "state": "Benue", "lga": "Benue LGA-1", "ward": "Benue L1-W3", "settlement": "rural", "registered_voters": 718, "network_coverage": "2G" }
```

### 2.5 Invite (`Invite`)

```json
{
  "id": "7b6a5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c99",
  "org_id": "…",
  "election_id": "…",
  "role": "OFFICER",
  "invitee_name": "Amina Bello",
  "invitee_email": null,
  "invitee_phone": "+2348030000001",
  "pu_id": "SIM-00012",
  "status": "PROPOSED",
  "proposed_by": "ADM-77b2e0",
  "approved_by": null,
  "approved_at": null,
  "is_post_freeze": false,
  "reason": null,
  "expires_at": "2026-12-12T22:00:00.000000Z",
  "accepted_by": null,
  "accepted_at": null,
  "created_at": "2026-12-10T22:00:00.000000Z"
}
```

`role`: `OFFICER | ORG_ADMIN`. For `ORG_ADMIN`, `pu_id` and `election_id` are `null`.
`status`: `PROPOSED | APPROVED | ACCEPTED | EXPIRED | REVOKED`.
`proposed_by`, `approved_by`, `accepted_by` are pseudonyms.

### 2.6 Flag (`Flag`)

```json
{
  "id": "f0e1d2c3-b4a5-4968-8776-5a4b3c2d1e00",
  "pu_id": "SIM-00043",
  "upload_id": "…",
  "check_code": "SUM_IDENTITY",
  "rule_version": "1.0.0",
  "severity": "HIGH",
  "status": "OPEN",
  "explanation": "Party votes (696) plus rejected votes (3) give 699, but accredited voters are 488. The difference is 211.",
  "benign_causes": [
    "An arithmetic slip when the form was filled in",
    "A digit misread by OCR"
  ],
  "details": { "votes_sum": 696, "rejected": 3, "accredited": 488, "difference": 211 },
  "created_at": "…"
}
```

`upload_id` is `null` for unit-level flags. `severity`: `INFO | LOW | MEDIUM | HIGH`.
`status` is always `OPEN` in this build (flags are immutable records; no status changes are exposed).
`check_code` values are listed in `docs/spec.md` (Business logic) and in §9 of this file.

### 2.7 Receipt (`Receipt`)

Returned by `POST /uploads`, stored by the phone as proof.

```json
{
  "receipt": {
    "upload_id": "3c2b1a09-8f7e-4d6c-9b5a-4f3e2d1c0b11",
    "election_id": "…",
    "pu_id": "SIM-00012",
    "image_sha256": "9f2c…e1",
    "client_capture_id": "6a5b4c3d-2e1f-4a0b-9c8d-7e6f5a4b3c22",
    "uploader": "OFF-3a9c1f",
    "server_received_at": "2026-12-14T13:52:10.482113Z",
    "ledger_seq": 1842,
    "ledger_entry_hash": "b41e…77"
  },
  "key_id": "srv-2026-12",
  "server_signature": "base64url…"
}
```

`server_signature` = Ed25519 signature over the canonical bytes of the `receipt` object.

---

## 3. Health

### GET `/health` — Public

200
```json
{ "status": "ok", "db": "ok", "queue_depth": 3, "version": "1.0.0" }
```
If the database is unreachable: 503 with `"status": "degraded", "db": "down"`.

---

## 4. Auth

### POST `/auth/login` — Public

Request
```json
{ "identifier": "amina@example.com", "secret": "correct horse battery staple" }
```
- `identifier`: email or E.164 phone. `secret`: password (admins) or 6-digit PIN (officers).

200
```json
{
  "access_token": "eyJ…",
  "token_type": "Bearer",
  "expires_in": 900,
  "refresh_token": "Zm9v…",
  "refresh_expires_in": 604800,
  "user": { "…UserMe…": "see 2.1" }
}
```
Errors: `INVALID_CREDENTIALS`, `ACCOUNT_DISABLED`, `RATE_LIMITED`, `VALIDATION_FAILED`.
Users of a `PENDING` org **can** log in (so they can see their status) but every write returns `ORG_PENDING`.
Ledger: `LOGIN` (success only; payload `{ "user": pseudonym }`).

### POST `/auth/refresh` — Public

Request `{ "refresh_token": "Zm9v…" }`
200: same body as login. The old refresh token is revoked.
Reusing a revoked token revokes **all** of that user's refresh tokens. Errors: `REFRESH_INVALID`.

### POST `/auth/logout` — Public

Request `{ "refresh_token": "Zm9v…" }` → 204. Holding the refresh token is the authority: no access token is
needed, so a client whose access token has expired can still log out. A live token is revoked; an unknown,
expired or already revoked token still returns 204. No ledger entry.

### GET `/me` — Any

200: `UserMe` (2.1).

---

## 5. Organisations (platform)

### POST `/orgs/requests` — Public

Request
```json
{
  "name": "Observer Group Lagos",
  "type": "OBSERVER",
  "party_label": null,
  "admin": { "display_name": "Funke Adeyemi", "email": "funke@example.org", "password": "at-least-12-chars" }
}
```
- `type`: `INEC | PARTY | OBSERVER`. `party_label` required for PARTY (A–E, unique among PARTY orgs), else `null`.
- `password`: 12–128 characters.

201
```json
{ "org": { "…Org…": "status PENDING" }, "admin": { "pseudonym": "ADM-77b2e0" } }
```
Errors: `VALIDATION_FAILED`, `CONFLICT` (name taken, compared case-insensitively; email taken; party label taken —
`details` names the field), `RATE_LIMITED` (10 requests per hour per IP, counting every attempt).
Ledger: `ORG_REQUESTED`.

### GET `/platform/orgs?status=PENDING` — PLATFORM_ADMIN

200: `{ "items": [Org], "next_cursor": null }`. `status` filter optional.

### POST `/platform/orgs/{org_id}/approve` — PLATFORM_ADMIN

200: `Org` with `status: "APPROVED"`. Errors: `NOT_FOUND`, `CONFLICT` (not PENDING). Ledger: `ORG_APPROVED`.

### POST `/platform/orgs/{org_id}/suspend` — PLATFORM_ADMIN

Request `{ "reason": "at least 10 characters" }` → 200 `Org` with `status: "SUSPENDED"`. Allowed from PENDING or
APPROVED; already SUSPENDED → `CONFLICT`. All refresh tokens of the org's users are revoked.
Suspended org users get `ACCOUNT_DISABLED` on every call. Ledger: `ORG_SUSPENDED`.

---

## 6. Elections

### GET `/elections/current` — Public

200: `Election` (2.3). 404 if none exists.

### POST `/platform/elections` — PLATFORM_ADMIN

Request
```json
{
  "name": "Demo Governorship Election 2026",
  "polls_open_at": "2026-12-14T07:30:00Z",
  "polls_close_at": "2026-12-14T13:30:00Z",
  "roster_freeze_at": null,
  "auto_reveal_after_hours": 24
}
```
- `roster_freeze_at` `null` → `polls_open_at − 48 h`. Must satisfy freeze < open < close.
- `auto_reveal_after_hours`: 1–168.

201: `Election`. Only one election may exist in this build (`CONFLICT` otherwise). Ledger: `ELECTION_CREATED`.

### PATCH `/platform/elections/{election_id}` — PLATFORM_ADMIN

Request: any subset of the create fields. Times cannot be changed once `phase` is `POLLING` or later
(`ELECTION_NOT_ACTIVE`). 200: `Election`. Ledger: `ELECTION_UPDATED` (payload holds old and new values).

---

## 7. Roster: invites, assignments, devices

### POST `/org/invites` — ORG_ADMIN (approved org)

Request (officer)
```json
{
  "role": "OFFICER",
  "election_id": "e3d2c1b0-a9f8-4e7d-8c6b-5a4f3e2d1c77",
  "invitee_name": "Amina Bello",
  "invitee_email": null,
  "invitee_phone": "+2348030000001",
  "pu_id": "SIM-00012",
  "reason": null
}
```
Request (second admin)
```json
{ "role": "ORG_ADMIN", "invitee_name": "Tunde Okafor", "invitee_email": "tunde@example.org", "invitee_phone": null, "reason": null }
```
Rules:
- One of `invitee_email` / `invitee_phone` required. Phone in E.164.
- OFFICER: `election_id` and `pu_id` required; unit must exist; org must not already have an active
  assignment for that unit (`ALREADY_ASSIGNED`).
- After `roster_freeze_at`: `reason` with ≥ 10 non-space characters is required (`ROSTER_FROZEN`), and the
  invite is created with `is_post_freeze: true`.
- `expires_at` = now + 48 h.
- An open invite (PROPOSED or APPROVED, not expired) for the same org and unit → `CONFLICT`.
- `invitee_email` / `invitee_phone` already used by an existing user → `CONFLICT` (`details` names the field).

201: `Invite` with `status: "PROPOSED"`. Ledger: `INVITE_PROPOSED`.

**Expiry is lazy:** a PROPOSED or APPROVED invite past `expires_at` is reported as `EXPIRED` on every read and is
persisted as `EXPIRED` when an approve, revoke or accept touches it. No ledger entry for expiry.

### GET `/org/invites?status=PROPOSED` — ORG_ADMIN

200: `{ "items": [Invite], "next_cursor": … }`. Own org only.

### POST `/org/invites/{invite_id}/approve` — ORG_ADMIN, different from the proposer

200
```json
{ "invite": { "…Invite…": "status APPROVED" }, "one_time_code": "TT-7KQ2-M9XD-4RPA" }
```
- Code: `TT-` + 12 characters from Crockford base32 (no I, L, O, U), grouped 4-4-4. Stored only as SHA-256.
  Returned **only in this response**, never again.
- Approval does not extend `expires_at`.

Errors: `SAME_APPROVER`, `INVITE_NOT_APPROVABLE`, `NOT_FOUND`, `ROSTER_FROZEN` (post-freeze invite with no reason).
Ledger: `INVITE_APPROVED` (payload never contains the code).

### POST `/platform/invites/{invite_id}/approve` — PLATFORM_ADMIN

Bootstrap for the two-person rule: a new organisation starts with one admin, who cannot approve their own invite.
Allowed only when the invite's `role` is `ORG_ADMIN` **and** the organisation has exactly one active ORG_ADMIN.
Same response, rules and ledger entry (`INVITE_APPROVED`, payload adds `"via": "platform"`) as the org approve route.
Errors: `NOT_FOUND`, `INVITE_NOT_APPROVABLE`, `FORBIDDEN` (officer invite, or the org already has two or more admins —
then a second org admin must approve), `ROSTER_FROZEN` does not apply to admin invites.

### GET `/platform/invites?status=PROPOSED&role=ORG_ADMIN` — PLATFORM_ADMIN

Lists admin invites awaiting platform approval (only those that qualify under the rule above). Same `Invite` items and pagination.

### POST `/org/invites/{invite_id}/revoke` — ORG_ADMIN

Request `{ "reason": "optional text" }` → 200 `Invite` with `status: "REVOKED"`. Only PROPOSED or APPROVED
(otherwise `CONFLICT`).
Ledger: `INVITE_REVOKED`.

### POST `/invites/accept` — Public

Request (officer)
```json
{ "code": "TT-7KQ2-M9XD-4RPA", "secret": "482913" }
```
- OFFICER invite: `secret` = 6-digit PIN (not all the same digit, not 123456 or 654321).
- ORG_ADMIN invite: `secret` = password, 12–128 characters.
- Code is matched case-insensitively with dashes and spaces ignored; `I` and `L` are read as `1`, `O` as `0`
  (Crockford base32), so a hand-copied code still works.

201: same body as `POST /auth/login` (the new user is logged in).
Effects: creates the user (pseudonym `OFF-xxxxxx` or `ADM-xxxxxx`, 6 lowercase hex), and for OFFICER the
assignment (copying `is_post_freeze`). Invite becomes `ACCEPTED`.
Errors: `INVITE_CODE_INVALID`, `ALREADY_ASSIGNED`, `VALIDATION_FAILED`, `RATE_LIMITED`,
`ACCOUNT_DISABLED` (the org is no longer approved), `CONFLICT` (the email or phone was registered by someone else
after the invite was proposed; `details` names the field). Accepting does not write a `LOGIN` entry;
`INVITE_ACCEPTED` records it.
Ledger: `INVITE_ACCEPTED`, `ASSIGNMENT_CREATED`.

### GET `/org/assignments` — ORG_ADMIN

200
```json
{
  "items": [
    {
      "id": "…", "pu_id": "SIM-00012", "unit": { "…Unit…": "" },
      "user": { "pseudonym": "OFF-3a9c1f", "display_name": "Amina Bello", "phone": "+2348030000001", "email": null },
      "is_post_freeze": false, "assigned_at": "…", "revoked_at": null
    }
  ],
  "next_cursor": null
}
```
Query: `active=true|false` (default true), `pu_id`.

### POST `/org/assignments/{assignment_id}/revoke` — ORG_ADMIN

Request `{ "reason": "at least 10 characters" }` → 200 assignment object with `revoked_at` set.
Also revokes that user's active device. Ledger: `ASSIGNMENT_REVOKED`.

### POST `/devices` — OFFICER

Request
```json
{ "public_key_jwk": { "kty": "EC", "crv": "P-256", "x": "f83OJ3D2xF1Bg8vub9tLe1gHMzV76e8Tus9uPHvRVEU", "y": "x_FEzRu9m36HLN_tue659LNpXW6pCyStikYjKIWI5a0" } }
```
201
```json
{ "id": "d9e8f7a6-…", "key_fingerprint": "q2m3…", "registered_at": "…" }
```
One active device per user (`DEVICE_LIMIT`). Invalid key → `VALIDATION_FAILED`. Ledger: `DEVICE_REGISTERED`.

### DELETE `/devices/{device_id}` — device owner, or ORG_ADMIN of the owner's org

204. Ledger: `DEVICE_REVOKED`.

---

## 8. Uploads

### POST `/uploads` — OFFICER of the unit

`multipart/form-data` with three parts:

| Part | Type | Notes |
| --- | --- | --- |
| `image` | file | JPEG or PNG, ≤ 8 MB, **no EXIF location or device metadata** |
| `capture` | string | JSON of the capture record below |
| `signature` | string | Device signature over SHA-256 of canonical(`capture`) |

Capture record
```json
{
  "version": 1,
  "client_capture_id": "6a5b4c3d-2e1f-4a0b-9c8d-7e6f5a4b3c22",
  "election_id": "e3d2c1b0-a9f8-4e7d-8c6b-5a4f3e2d1c77",
  "pu_id": "SIM-00012",
  "image_sha256": "9f2c…e1",
  "typed": { "pu_code": "SIM-00012", "accredited": 300, "total_valid": 292, "rejected": 8, "total_cast": 300 },
  "device_time": "2026-12-14T13:40:01.000000Z",
  "key_fingerprint": "q2m3…"
}
```

Server checks, in this order (first failure wins):
1. Auth; caller is OFFICER; org APPROVED; election `phase` is `POLLING` or `CLOSED` (else `ELECTION_NOT_ACTIVE`).
2. `capture` parses and validates (integers ≥ 0, `pu_code` matches `^SIM-\d{5}$`).
3. `key_fingerprint` belongs to the caller's **active** device → else `DEVICE_REVOKED`.
4. Signature verifies → else `SIGNATURE_INVALID`.
5. SHA-256 of the received image bytes equals `image_sha256` → else `SIGNATURE_INVALID`.
6. Image is a readable JPEG/PNG ≤ 8 MB → else `IMAGE_INVALID`.
7. Image has no EXIF GPS or device tags → else `METADATA_PRESENT`. (The phone strips metadata
   **before** hashing and signing. The server stores the bytes unchanged so the signed hash stays valid.)
8. Caller has an active assignment to `pu_id` in `election_id` → else `NOT_ASSIGNED`.
9. Same `client_capture_id` from this user already accepted → return **200** with the original
   response (idempotent retry). Same image hash already uploaded **for this unit** → `DUPLICATE_IMAGE`.

Then: store image, compute perceptual hash, set `is_late` if the unit is already closed or revealed (including an
automatic reveal), create the
upload with status `QUEUED`, append ledger `UPLOAD`, sign the receipt, enqueue job `EXTRACT`.

201
```json
{
  "upload": {
    "id": "3c2b1a09-…",
    "pu_id": "SIM-00012",
    "source": "INEC",
    "status": "QUEUED",
    "is_late": false,
    "server_received_at": "2026-12-14T13:52:10.482113Z"
  },
  "receipt": { "…Receipt…": "see 2.7" }
}
```
Rejections after step 2 also append ledger `UPLOAD_REJECTED` with payload
`{"error_code", "pu_id", "key_fingerprint", "client_capture_id"}` (no image stored). An image larger than 8 MB is
refused while it streams, so `IMAGE_INVALID` for size can arrive right after step 4, before steps 5–6.

### GET `/uploads/{upload_id}` — the uploader, or ORG_ADMIN of the same org

200
```json
{
  "id": "3c2b1a09-…",
  "pu_id": "SIM-00012",
  "source": "INEC",
  "uploader": "OFF-3a9c1f",
  "status": "EXTRACTED",
  "is_late": false,
  "server_received_at": "…",
  "device_time": "…",
  "image_sha256": "9f2c…e1",
  "image_url": "/api/v1/uploads/3c2b1a09-…/image?token=…",
  "typed": { "pu_code": "SIM-00012", "accredited": 300, "total_valid": 292, "rejected": 8, "total_cast": 300 },
  "fields": [
    { "field": "accredited", "read1": 300, "read2": 300, "words": 300, "typed": 300, "final": 300, "confidence": "HIGH", "verified": true },
    { "field": "votes_A", "read1": 63, "read2": 63, "words": 63, "typed": null, "final": 63, "confidence": "HIGH", "verified": true }
  ],
  "flags": [ { "…Flag…": "" } ]
}
```
- `status`: `QUEUED | PROCESSING | EXTRACTED | FAILED`. `fields` is `[]` until `EXTRACTED`.
- `field` values: `pu_code` (stored as its number, e.g. 12; rendered in every value slot as `"SIM-00012"`), `registered`, `accredited`, `votes_A` … `votes_E`,
  `rejected`, `total_valid`, `total_cast`.
- `image_url` is a short-lived (10 min) signed link.

Not visible to other orgs → `NOT_FOUND`.

### GET `/uploads/{upload_id}/image?token=…` — holder of a valid image token

200 image bytes with the stored content type. Expired or wrong token → `NOT_FOUND`.

### GET `/org/uploads` — ORG_ADMIN

Query: `pu_id`, `status`, `has_flags=true|false`. 200: `{ "items": [ upload summary ], "next_cursor": … }`
where a summary is `{ id, pu_id, uploader, status, is_late, server_received_at, flag_count, max_severity }`.

---

## 9. Units, closure and reveal

### GET `/org/units` — ORG_ADMIN

Query: `state`, `lga`, `ward`, `assigned=true|false`.
200
```json
{
  "items": [
    {
      "unit": { "…Unit…": "" },
      "assignment": { "pseudonym": "OFF-3a9c1f", "display_name": "Amina Bello", "assigned_at": "…", "is_post_freeze": false },
      "my_upload_count": 1,
      "my_flag_count": 2,
      "closed": true,
      "revealed": false
    }
  ],
  "next_cursor": null
}
```
`assignment` is `null` when the org has no active uploader for that unit. Counts cover the caller's org only.

### POST `/units/{pu_id}/close` — INEC OFFICER of the unit

Request `{}`. Allowed only when election `phase` is `POLLING` or `CLOSED` (`ELECTION_NOT_ACTIVE`).
200
```json
{ "pu_id": "SIM-00012", "closed_at": "…", "closed_by": "OFF-3a9c1f", "revealed_at": "…" }
```
Closing reveals the unit immediately (enqueues `COMPARE_UNIT`). Errors: `NOT_ASSIGNED`, `UNIT_ALREADY_CLOSED`.
Ledger: `UNIT_CLOSED`, `UNIT_REVEALED`.

### POST `/units/{pu_id}/closure-confirmations` — PARTY or OBSERVER OFFICER of the unit

Request
```json
{ "verdict": "DISPUTE", "note": "Officer closed before our agent's copy was signed." }
```
`verdict`: `CONFIRM | DISPUTE`. `note` ≤ 500 chars, required for DISPUTE.
201 `{ "pu_id": "SIM-00012", "verdict": "DISPUTE", "created_at": "…" }`.
A DISPUTE creates flag `CLOSURE_DISPUTED`. Allowed before or after closure (a dispute before closure means
"not finished yet" and is recorded the same way). Errors: `NOT_ASSIGNED`, `ALREADY_RESPONDED`.
Ledger: `CLOSURE_CONFIRMED` or `CLOSURE_DISPUTED`.

### Automatic reveal (worker, no endpoint)

At `polls_close_at + auto_reveal_after_hours`, every unrevealed unit **that has at least one upload** is revealed with
flag `NOT_CLOSED_BY_OFFICER`. Units with no uploads stay unrevealed and appear in `/public/units` as `OPEN` with zero copies. Ledger: `UNIT_REVEALED` with `{ "auto": true }`.

### Check codes (for reference)

Per copy: `OVERVOTE`, `SUM_IDENTITY`, `ROUND_NUMBERS`, `DUPLICATE_OF_NEIGHBOUR`, `WORDS_MISMATCH`,
`TYPED_VS_OCR`, `UNIT_CODE_MISMATCH`, `IMAGE_REUSED`, `PARTY_SUM_UNVERIFIED`, `POST_FREEZE_ASSIGNMENT`, `OUTLIER`.
Per unit: `COPY_MISMATCH`, `IREV_MISMATCH`, `NOT_CLOSED_BY_OFFICER`, `CLOSURE_DISPUTED`, `SINGLE_SOURCE`, `COLLATION_MISMATCH`.

---

## 10. Public

No authentication. Never returns organisation names, uploader pseudonyms, names, emails or phones.
Never returns vote totals summed across units.

### GET `/public/units`

Query: `state`, `lga`, `ward`, `status`, `limit`, `cursor`.
200
```json
{
  "items": [
    {
      "pu_id": "SIM-00012",
      "state": "Benue", "lga": "Benue LGA-1", "ward": "Benue L1-W3",
      "copies": { "INEC": 1, "PARTY": 2, "OBSERVER": 1, "IREV_MOCK": 1 },
      "closed": true,
      "revealed": true,
      "status": "DISCREPANCY",
      "witness_count": 2,
      "flag_count": 3
    }
  ],
  "next_cursor": "…"
}
```
- `status`: `OPEN | CONSISTENT_OBSERVED | CONSISTENT_NOT_OBSERVED | DISCREPANCY | SINGLE_SOURCE`.
- Before reveal: `status` is `OPEN`, `witness_count` and `flag_count` are `null`; `copies` is still shown.
- `witness_count`: number of distinct source roles (INEC, PARTY, OBSERVER) whose copies agree on all verified fields.

### GET `/public/units/{pu_id}/report`

409 `NOT_REVEALED` before reveal. 200 after:
```json
{
  "unit": { "…Unit…": "" },
  "status": "DISCREPANCY",
  "revealed_at": "…",
  "revealed_automatically": false,
  "witness": { "count": 2, "agreeing_roles": ["PARTY", "OBSERVER"] },
  "copies": [
    { "label": "INEC", "role": "INEC", "is_late": false, "received_at": "…",
      "fields": { "accredited": { "value": 300, "verified": true }, "votes_A": { "value": 163, "verified": true } } },
    { "label": "Party 1", "role": "PARTY", "is_late": false, "received_at": "…", "fields": { "…": "" } },
    { "label": "Party 2", "role": "PARTY", "is_late": true, "received_at": "…", "fields": { "…": "" } },
    { "label": "Observer 1", "role": "OBSERVER", "is_late": false, "received_at": "…", "fields": { "…": "" } },
    { "label": "IReV (mock)", "role": "IREV_MOCK", "is_late": false, "received_at": "…", "fields": { "…": "" } }
  ],
  "differences": [
    { "field": "votes_A", "values": [ { "label": "INEC", "value": 163 }, { "label": "Party 1", "value": 63 }, { "label": "Party 2", "value": 63 }, { "label": "Observer 1", "value": 63 } ] }
  ],
  "flags": [ { "check_code": "COPY_MISMATCH", "severity": "HIGH", "explanation": "…", "benign_causes": ["…"], "details": { } } ],
  "evidence": { "ledger_from_seq": 1801, "ledger_to_seq": 1907, "merkle_root_id": 42 }
}
```
- Party copies are labelled `Party 1`, `Party 2` in order of receipt, **never by party letter**.
- Unverified field values appear with `"verified": false` and are excluded from `differences`.

### GET `/public/merkle-roots`

200
```json
{ "items": [ { "id": 42, "from_seq": 1801, "to_seq": 1907, "root": "a3f1…9c", "key_id": "srv-2026-12", "server_signature": "…", "published_at": "…", "anchor_url": "https://github.com/…/commit/…" } ], "next_cursor": null }
```
`anchor_url` is `null` until the root is committed publicly.

### GET `/public/server-key`

200 `{ "key_id": "srv-2026-12", "algorithm": "Ed25519", "public_key": "base64url…" }`

---

## 11. Evidence exports

### POST `/org/exports` — ORG_ADMIN

Request `{ "pu_ids": ["SIM-00012"] }` (`null` or omitted = all units the org uploaded for).
202 `{ "id": "…", "status": "PENDING", "created_at": "…" }`. Enqueues job `BUILD_EXPORT`. Ledger: `EXPORT_REQUESTED`.

### GET `/org/exports/{export_id}` — ORG_ADMIN of the same org

200 `{ "id": "…", "status": "READY", "created_at": "…", "ready_at": "…", "sha256": "…", "size_bytes": 1048576, "download_url": "/api/v1/org/exports/…/download?token=…" }`
`status`: `PENDING | READY | FAILED`. `download_url` is `null` unless READY.

### GET `/org/exports/{export_id}/download?token=…`

200 `application/zip`. Bundle layout is defined in task BE-18.

---

## 12. Mock IReV service (separate service, port 8100)

Not part of `/api/v1`. Serves synthetic INEC copies only.

- `GET /irev/units/{pu_id}` → `{ "pu_id": "SIM-00012", "status": "UPLOADED", "image_url": "/irev/images/SIM-00012.jpg", "uploaded_at": "…" }`
  `status`: `UPLOADED | PENDING | CANCELLED | NOT_CONDUCTED`; `image_url` `null` unless UPLOADED.
- `GET /irev/images/{file}` → JPEG bytes (as written by the generator). Deferred: see `tasks/DEFERRED.md`.

TallyTrail's worker ingests these as uploads with `source: "IREV_MOCK"`.

---

## 13. Endpoint and role matrix

| Endpoint | Public | OFFICER | ORG_ADMIN | PLATFORM_ADMIN |
| --- | --- | --- | --- | --- |
| GET /health | ✓ | ✓ | ✓ | ✓ |
| POST /auth/login, /auth/refresh, /auth/logout | ✓ | ✓ | ✓ | ✓ |
| GET /me |  | ✓ | ✓ | ✓ |
| POST /orgs/requests | ✓ |  |  |  |
| GET /platform/orgs, POST approve/suspend |  |  |  | ✓ |
| GET /elections/current | ✓ | ✓ | ✓ | ✓ |
| POST/PATCH /platform/elections |  |  |  | ✓ |
| /org/invites (all) |  |  | ✓ |  |
| GET /platform/invites, POST /platform/invites/{id}/approve |  |  |  | ✓ |
| POST /invites/accept | ✓ |  |  |  |
| /org/assignments (all) |  |  | ✓ |  |
| POST /devices |  | ✓ |  |  |
| DELETE /devices/{id} |  | own | own org |  |
| POST /uploads |  | ✓ (assigned) |  |  |
| GET /uploads/{id}/image?token=… | signed link |  |  |  |
| GET /org/exports/{id}/download?token=… | signed link |  |  |  |
| GET /uploads/{id} |  | own | own org |  |
| GET /org/uploads, /org/units, /org/exports |  |  | ✓ |  |
| POST /units/{pu_id}/close |  | INEC, assigned |  |  |
| POST /units/{pu_id}/closure-confirmations |  | PARTY/OBSERVER, assigned |  |  |
| /public/* | ✓ | ✓ | ✓ | ✓ |

"Signed link" routes are declared `public()` in code: the short-lived token in the query string is the authority.

## 14. Ledger event types

`LOGIN`, `ORG_REQUESTED`, `ORG_APPROVED`, `ORG_SUSPENDED`, `ELECTION_CREATED`, `ELECTION_UPDATED`,
`INVITE_PROPOSED`, `INVITE_APPROVED`, `INVITE_REVOKED`, `INVITE_ACCEPTED`, `ASSIGNMENT_CREATED`,
`ASSIGNMENT_REVOKED`, `DEVICE_REGISTERED`, `DEVICE_REVOKED`, `UPLOAD`, `UPLOAD_REJECTED`, `EXTRACTION`,
`FLAG`, `UNIT_CLOSED`, `CLOSURE_CONFIRMED`, `CLOSURE_DISPUTED`, `UNIT_REVEALED`, `EXPORT_REQUESTED`,
`EXPORT_READY`, `MERKLE_ROOT`.
