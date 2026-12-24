# Beta account API contract (Phase 8A, checkpoint 2)

Status: **Proposed**, implemented on branch `feat/beta-readiness` (backend). Clients (web, Brew Bench iOS) may build on
it; changes after this commit are announced in this file. All paths are under the same origin as the rest of `/api/v1`.

Conventions (unchanged from `docs/identity-and-workspaces.md`):
* Errors: `{"detail": "...", "code": "<machine_code>"}`; validation errors (422) carry
  `{"detail": "...", "code": "validation_error", "errors": [{"in":"body","field":"...","code":"...","message":"..."}]}`.
* Unsafe methods need `X-BeanLog-CSRF: 1`, **except** when the request carries `Authorization: Bearer ...`.
  Public endpoints without a bearer token (recovery redeem, register, login) therefore need the header from native clients too.
* Native clients send `Authorization: Bearer blat_...`; browsers use the HttpOnly cookies.
* Responses are `Cache-Control: no-store`. Request bodies are capped (16 KiB on `/api/v1/auth/*`, 256 KiB elsewhere).

## 1. Password recovery (operator-issued, no e-mail is sent)

The operator verifies the person out of band, runs `python -m app.identity.admin issue-recovery --email E [--minutes 60]`
on the host and passes the printed token to the person (shown once, never stored in plain text). The token
looks like `blrc_...` (256-bit), **expires after 60 minutes by default (1 to 240 allowed), works once**, and issuing a new one
for the same account invalidates the older unused ones.

### `POST /api/v1/auth/recovery/redeem` (public)
Request: `{"token": "blrc_...", "new_password": "..."}` (both strings, `token` max 200, `new_password` max 1024; unknown fields refused).

| Status | `code` | When |
|---|---|---|
| 204 | - | Password replaced. **Every** session and refresh token of the account is revoked (the caller is not signed in afterwards: call `/auth/login`), the sign-in lockout is cleared, the token is spent. |
| 403 | `recovery_invalid` | Unknown, malformed, expired, already used, superseded or the account is disabled. One generic answer for all of them. |
| 422 | `validation_error` | `new_password` fails the policy (field `new_password`, codes as for `/auth/password`: e.g. `password_too_short`, `password_too_common`, `password_matches_email`). The token is **not** spent; the same token can be retried until it expires. |
| 429 | `too_many_attempts` | More than 10 failed attempts per client address per 15 minutes. `Retry-After` header (seconds). |
| 403 | `csrf_header_missing` | Missing `X-BeanLog-CSRF: 1` (no bearer token on this endpoint). |

The endpoint never reveals whether an e-mail address has an account.

## 2. Invites bound to an e-mail

`create-invite --email E` (the operator CLI now requires `--email`, or `--any-email` for the old unbound behaviour) stores the
normalised address with the invite. `POST /api/v1/auth/register` is unchanged in shape; **the e-mail in the request must match
the invite's e-mail** (case-insensitive, NFKC-normalised), otherwise the answer is the same generic
`403 invite_invalid` as for an unknown invite, counts against the client's registration budget and leaves the invite unused.
Invites created before this change (no address) keep accepting any e-mail until they expire. `GET /api/v1/auth/config` is unchanged.

## 3. Delete the account (App Store guideline 5.1.1(v))

### `DELETE /api/v1/account` (authenticated)
Request body (JSON, also on DELETE): `{"password": "<current password>"}`.

| Status | `code` | When |
|---|---|---|
| 204 | - | The account, its workspace data (coffees, bags, ledger, brews, ratings, equipment, recipes, tastings, visits, sync cursors and operations, idempotency keys), photo files, feedback entries and screenshots, sessions and refresh tokens are permanently deleted. Cookies are cleared. The workspace row stays as an anonymous empty tombstone (no data, no member). Backups taken earlier keep the data until they rotate (see the privacy notice). |
| 422 | `validation_error` (field `password`, code `password_incorrect`) | Wrong password. Nothing is deleted. |
| 429 | `too_many_attempts` | The password check shares the sign-in budget (5 wrong passwords per 15 minutes per account). |
| 401 | `not_authenticated`, `access_expired`, `session_invalid` | As everywhere. |

After a 204 the client must discard all local data and tokens. Re-registering the same e-mail later needs a new invite and
creates an empty workspace. Deletion is irreversible and takes effect immediately for every device of the account.

## 4. Export my data

### `GET /api/v1/account/export` (authenticated)
`200 application/json`, `Content-Disposition: attachment; filename="beanlog-export.json"`:
```
{ "format": "beanlog-export-v1", "exported_at": "<UTC ISO>",
  "account": {"email", "display_name", "created_at"}, "workspace": {"name"},
  "tables": { "<table>": [ {<column>: <value>, ...}, ... ], ... },      // only the caller's workspace, empty tables omitted
  "photos": [ {"storage_key", "table", "content_type", "byte_size", "sha256", "file_url"} ] }  // file_url is the existing authenticated photo file route
```
The document also carries `"feedback"`: the feedback the account sent (`id, at, kind, message, app, app_version, platform, screenshot_files`). No password hash, token, session, invite or other account's data is ever included.

### `GET /api/v1/account/export?format=zip`
`200 application/zip` (`beanlog-export.zip`): `export.json` (same document) plus `photos/<storage_key>` for every photo file that exists and `feedback/<id>.<ext>` for feedback screenshots.

Errors: the usual 401s; `403 cross_site_request` when `Sec-Fetch-Site` is cross-site or same-site; at most 3 exports per account per 15 minutes (`429 too_many_attempts`, `Retry-After`); at most 2 exports at once on the server (`503 export_busy`, `Retry-After`); a zip over 200 MB is refused with `413 export_too_large` (use the JSON form and fetch photos one by one through `file_url`). In both forms a JSON document over 32 MiB is refused with the same error; the operator's `export-account` has no limit. Both caps apply to the bytes actually written. Rows are fetched one at a time and each value is loaded whole: memory per row is assumed bounded by the existing API field limits (and request body caps); rows written around the API (operator import, restore, hand edits) are not covered, and the database's own memory is not claimed. All database rows of one export come from a single snapshot; a photo file removed after that stays listed in the manifest but is absent from the zip. An export reflects the account as of its final identity check; a deletion that commits after that check, whether before the response starts (including the `413` refusal) or while the download streams, still delivers that one export or that `413` (accepted limit). A token refresh that completes during a long export makes that export fail with 401.

## 5. Operator CLI (unchanged unless noted)
`issue-recovery --email E [--minutes N]` (new), `create-invite [--email E | --any-email] [--days N] [--note T]` (changed),
`reset-password`, `export-account`, `delete-account` (now also on PostgreSQL), `list-invites`, `revoke-invite`, `unlock-account`.

## 6. Production HTTP behaviour (S-5, for client and ingress authors)
In production `/docs`, `/redoc` and `/openapi.json` answer 404. Every response carries `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY` (HTML pages additionally a `Content-Security-Policy` with `frame-ancestors 'none'`); HSTS is sent only
when `BEANLOG_PUBLIC_BASE_URL` is `https://...`. Unhandled errors answer `500 {"detail": "Internal server error.", "code": "internal_error"}`
with no internals.
