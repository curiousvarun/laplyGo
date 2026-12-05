# LaplyGo FastAPI Backend

Async FastAPI backend for **LaplyGo** — cloud sync, permanent daily archive,
Lap Sparks, analytics and LaplyGo Pro entitlements.

The frontend remains local-first. Guests keep using `localStorage`; signed-in
users can sync sessions and read entitlements, archive and analytics from this
API.

## Stack

- FastAPI + async route handlers
- Pydantic v2 + `pydantic-settings`
- SQLAlchemy 2.0 async engine (`asyncpg` in production, `aiosqlite` locally)
- Alembic migrations
- Argon2 password hashing + JWT bearer tokens
- Idempotent, signature-verified payment webhooks (Dodo Payments / Lemon Squeezy
  compatible)
- Pytest end-to-end API tests

## Project layout

```text
backend/
├── app/
│   ├── main.py                 App factory, CORS, lifespan, health checks
│   ├── core/
│   │   ├── config.py           Environment settings
│   │   └── security.py         JWT, Argon2, webhook signature verification
│   ├── db/
│   │   ├── base.py             Declarative base + naming conventions
│   │   └── session.py          Async engine and transactional get_db()
│   ├── models/                 User, FocusSession, DailyBuild, WebhookEvent, Payment
│   ├── schemas/                Pydantic request/response contracts
│   ├── services/
│   │   ├── sparks.py           Server-authoritative Spark rules
│   │   ├── daily.py            Atomic daily rollups + studio stages
│   │   ├── sessions.py         Create / list / idempotent batch sync / delete
│   │   ├── analytics.py        Today, archive, streaks and analytics
│   │   ├── entitlements.py     Free vs Pro feature matrix
│   │   ├── preferences.py      Defaults and preference merging
│   │   └── payments.py         Checkout metadata + webhook event processing
│   └── api/v1/routes/          Thin handlers: auth, users, sessions, studio, archive,
│                               analytics, billing, webhooks
├── alembic/                    Async migration environment + initial revision
├── tests/                      API integration tests
├── .env.example
├── alembic.ini
├── pyproject.toml
└── requirements.txt
```

## Quick start (SQLite, no database server)

Requires Python 3.11+.

```bash
cd backend

# Windows
python -m venv .venv
.venv\Scripts\activate

# macOS / Linux
# python3 -m venv .venv && source .venv/bin/activate

pip install -r requirements.txt

# Windows
copy .env.example .env
# macOS / Linux
# cp .env.example .env
```

The default `.env.example` uses:

```env
DATABASE_URL=sqlite+aiosqlite:///./laplygo.db
```

Generate a real JWT secret and place it in `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Apply the schema, then run the API:

```bash
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

- API docs: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- Health: <http://localhost:8000/health> and <http://localhost:8000/api/v1/health>

## PostgreSQL setup

Create the database:

```sql
CREATE USER laplygo WITH PASSWORD 'laplygo';
CREATE DATABASE laplygo OWNER laplygo;
```

Set `backend/.env`:

```env
DATABASE_URL=postgresql+asyncpg://laplygo:laplygo@localhost:5432/laplygo
```

Then:

```bash
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

`AUTO_CREATE_TABLES=true` can create tables on startup for a throwaway local
experiment, but **always use Alembic** for real deployments.

## Migrations

```bash
# Apply all migrations
alembic upgrade head

# Create a migration after changing models
alembic revision --autogenerate -m "describe the change"

# Roll back one revision
alembic downgrade -1
```

The async Alembic environment reads `DATABASE_URL` from `.env` /
environment variables.

## Testing

```bash
cd backend
pytest
```

Tests use an isolated SQLite file and cover:

- register / login / `GET /me`
- Spark awarding and duplicate `session_uuid` protection
- batch sync using the exact frontend session shape
- Today's Studio and analytics
- Free 7-day archive limit and Pro unlock
- preference/theme entitlement checks
- signed Standard Webhooks and generic HMAC webhooks
- webhook event idempotency and lifetime/monthly activation

## API overview

All routes are under `/api/v1`.

| Method | Endpoint | Auth | Purpose |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | No | Create account, return JWT |
| `POST` | `/auth/login` | No | Email/password login |
| `POST` | `/auth/token` | No | OAuth2 form login for Swagger Authorize |
| `GET` | `/me` | Bearer | Profile, Sparks, streak summary, features |
| `PATCH` | `/me/preferences` | Bearer | Default activity, audio mix, theme, goal, timezone |
| `POST` | `/sessions` | Bearer | Save one completed focus/break record |
| `GET` | `/sessions` | Bearer | List sessions (Free: last 7 days) |
| `POST` | `/sessions/sync` | Bearer | Batch offline sync with per-item results |
| `DELETE` | `/sessions/{session_uuid}` | Bearer | Delete one synced record |
| `DELETE` | `/sessions` | Bearer | Clear synced history |
| `GET` | `/studio/today` | Bearer | Today's focus, stage progress, Sparks and sessions |
| `GET` | `/archive` | Bearer | Daily builds + sessions (Free: 7 days, Pro: full) |
| `GET` | `/analytics/summary` | Bearer | Totals, streaks, top activities, focus/break ratio |
| `POST` | `/billing/checkout` | Bearer | Provider metadata for monthly/lifetime checkout |
| `POST` | `/webhooks/payments` | Signature | Verified, idempotent provider webhook |
| `GET` | `/health` | No | Database-backed health check |

Swagger's **Authorize** button uses `POST /api/v1/auth/token`; enter the account
email as the username.

## Session model and idempotency

A session row stores:

- `session_uuid` — the frontend's locally generated record `id`
- `run_id` — the frontend's `sessionId` (groups intervals and breaks)
- `session_type` — `focus` or `break`
- `activity_name`, `activity_id`, emoji/color
- `intention_note` (pre-session) and `summary_note` (proof of work)
- `focused_seconds`, `break_seconds`, `session_date`, timestamps, laps
- `sparks_awarded`

`(user_id, session_uuid)` is unique. Re-submitting the same record returns the
existing session with `created: false`, `duplicate: true` and **no** second
Spark award. The batch sync endpoint returns one result per item:
`created`, `duplicate` or `error`, so one malformed offline record cannot break
the whole batch.

The API accepts both canonical fields and the frontend's existing shape:

```json
{
  "id": "record-123",
  "sessionId": "run-456",
  "type": "focus",
  "presetLabel": "Coding",
  "presetId": "coding",
  "presetColor": "#0ea5e9",
  "durationMs": 1500000,
  "startTime": 1765000000000,
  "endTime": 1765001500000,
  "date": "2026-12-06",
  "laps": []
}
```

## Lap Sparks rules

Sparks are computed only on the server:

- fewer than **5 focused minutes** → 0 Sparks
- **1 Spark per started 15 focused minutes**, minimum 1 for a completed record
- **+3 deep-work bonus** for a single record of 90+ minutes
- capped at **30 Sparks per record**
- break records never earn Sparks

`lap_sparks` is updated atomically with `UPDATE users SET lap_sparks = ...`.
Deleting history does not claw back already-earned Sparks, so a balance can
never go negative.

## Daily Studio vs permanent archive

Every saved session atomically increments a `daily_builds` row for its
`session_date`. That row is the permanent daily rollup: focus seconds, break
seconds, session counts, Sparks earned and the current stage.

- `GET /studio/today` reads today's rollup (in the user's timezone) and returns
  the stage/progress, goal progress, streak and today's sessions.
- `GET /archive` reads permanent daily builds ordered newest first.
- **Free:** the last 7 days. Response includes `history_limited: true`,
  `history_limit_days: 7` and `locked_days`.
- **Pro:** complete history with `limit`/`offset` pagination.

The five studio stages match `src/data/studioStages.js`:
Quiet Foundation (0m), Desk Ignited (15m), In The Zone (45m), Midnight
Sanctuary (2h), Skyline Loft (5h+).

## Entitlements

`User` stores `is_pro`, `plan_type` (`free` / `monthly` / `lifetime`) and
`pro_expires_at` (nullable for free/lifetime). The server computes the effective
entitlement on reads and downgrades an expired monthly plan once.

| Feature | Free | Pro |
| --- | --- | --- |
| Cloud sync | Yes | Yes |
| Archive | Last 7 days | Full + pagination |
| Analytics | Last 7 days | Full history |
| Studio themes | Midnight Loft | All themes |
| AI insights / weekly summaries | No | Reserved hook enabled |

`PATCH /me/preferences` rejects a locked `studio_theme` with:

```json
{
  "detail": {
    "code": "pro_required",
    "message": "That studio theme is part of LaplyGo Pro.",
    "feature": "studio_themes"
  }
}
```

## Payment webhooks

### Checkout

`POST /api/v1/billing/checkout` returns plan price, provider, user metadata and
an optional hosted `checkout_url` (configure
`CHECKOUT_URL_MONTHLY` / `CHECKOUT_URL_LIFETIME`). The important part is the
metadata:

```json
{
  "user_id": "…",
  "plan_type": "monthly",
  "email": "user@example.com",
  "source": "laplygo"
}
```

Pass that metadata (or `user_id` / `plan_type` / `email`) into the provider's
checkout custom-data field. The webhook is the only code path that grants Pro.

### Webhook endpoint

`POST /api/v1/webhooks/payments`:

1. Reads the **raw request body**.
2. Verifies the signature before parsing/processing.
3. Inserts `event_id` into `webhook_events` **in the same transaction** as the
   entitlement update. Duplicate `event_id` retries return `status: "duplicate"`
   without double-granting or corrupting state.
4. Handles monthly activation/renewal/cancellation and one-time lifetime
   purchases, updates `users.is_pro` / `plan_type` / `pro_expires_at`, and writes
   a `payments` row.
5. Returns HTTP 500 on processing errors so the provider retries; the
   transaction rolls back and the event can be processed again.

Supported signature schemes:

- **Dodo Payments / Standard Webhooks**:
  `webhook-id`, `webhook-timestamp`, `webhook-signature: v1,<base64>` over
  `"{id}.{timestamp}.{raw_body}"`.
- **Lemon Squeezy**: hex HMAC-SHA256 of the raw body in `X-Signature`.
- **Generic**: hex or base64 HMAC-SHA256 in `X-Webhook-Signature`.

Configure the matching secret in `.env`:

```env
PAYMENT_PROVIDER=dodo
PAYMENT_WEBHOOK_SECRET=whsec_...
# or entity-specific:
DODO_WEBHOOK_SECRET=
LEMONSQUEEZY_WEBHOOK_SECRET=
```

For Dodo, set the webhook URL to:

```text
https://your-api.example.com/api/v1/webhooks/payments
```

Use `X-Payment-Provider: lemonsqueezy` (or set `PAYMENT_PROVIDER`) when the
signature scheme cannot be inferred from headers.

Plan inference uses metadata first, then `MONTHLY_PRODUCT_ID` /
`LIFETIME_PRODUCT_ID`, then event type. If no LaplyGo user matches, the event is
recorded and marked processed but no entitlement changes.

## Frontend integration (guest mode preserved)

1. Copy the root `.env.example` to `.env` and set:

   ```env
   VITE_API_URL=http://localhost:8000/api/v1
   ```

2. `src/services/api.js` is a ready client: token storage, register/login,
   `me`, sessions, sync, studio, archive, analytics and checkout.

3. Guests do nothing new. The client only issues a request when a signed-in
   action calls it.

4. When a user chooses a cloud account, bridge the local auth flow to the
   backend:

   ```js
   import api from './services/api.js'

   await api.register({
     email,
     password,
     displayName: name,
     timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
   })
   // or: await api.login({ email, password })
   ```

   A local account can be linked by attempting `login` first and `register` if
   the account does not exist yet.

5. To sync through the existing `useCloudSync` lifecycle, switch one import in
   `src/hooks/useCloudSync.js`:

   ```js
   // from
   import { pullCloud, pushCloud } from '../utils/cloudSync.js'
   // to
   import {
     pullCloud,
     pushCloud,
     clearCloudHistory,
   } from '../services/cloudSyncApi.js'
   ```

   The adapter mirrors the preview adapter's `pullCloud` / `pushCloud` /
   `clearCloudHistory` contract and converts between the localStorage session
   shape and the API.

6. Read entitlements and archive data anywhere in the React app:

   ```js
   const me = await api.me()
   if (me.is_pro) {
     const fullArchive = await api.archive({ limit: 100 })
   }
   ```

The frontend remains fully usable offline. If the API is unavailable,
`useCloudSync` keeps local data and shows the existing sync error state.

## Production checklist

- Set a strong `JWT_SECRET_KEY`; never ship the development default.
- Use PostgreSQL + `asyncpg` and run `alembic upgrade head` before deployment.
- Set exact `CORS_ORIGINS` for the Vercel/custom frontend domain.
- Set provider webhook secrets and `ALLOW_UNSIGNED_WEBHOOKS=false`.
- Serve behind HTTPS; do not rewrite the raw webhook body in a proxy.
- Back up the database (sessions, daily builds and payments are permanent).
- Add rate limiting / a WAF at the reverse proxy for auth and webhook routes.
- Use a process manager (systemd, Render, Fly.io, Railway, ECS) with multiple
  Uvicorn workers; the async engine is safe across workers.

## Future AI / analytics hooks

`GET /api/v1/analytics/summary` already returns a stable, machine-readable shape:
daily focus points, top activities, streaks, averages and focus/break ratio.
Future endpoints can add `GET /api/v1/insights/weekly` and
`GET /api/v1/insights/focus-patterns` without changing the session, daily-build
or entitlement schemas.
