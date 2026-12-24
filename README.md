# DigiVasool

Loan collection and borrower management for small lenders. Admins, field
collectors and borrowers all use one mobile app interface that runs from a web URL.
On a desktop browser the same phone-sized app is shown, centered.

## Structure

```text
backend/   FastAPI API (OTP login, loans, payments, borrowers, expenses, staff)
web/       React + Vite mobile web app (the app you deploy)
mobile/    Earlier Expo prototype (not maintained; uses the old header auth)
```

Multi-tenant: many independent finance organisations share one app, one backend and one database,
with every record scoped to its organisation (application filters + Postgres row-level security).
See [docs/MULTI_TENANT_MIGRATION.md](docs/MULTI_TENANT_MIGRATION.md) for the architecture, the
production migration runbook and what is still manual.

Subscriptions (7-day trial, Monthly/Annual plans via Razorpay, three lifetime-free numbers, read-only mode, platform
dashboard) and the Phase 2 security hardening: see [docs/SUBSCRIPTIONS_AND_SECURITY.md](docs/SUBSCRIPTIONS_AND_SECURITY.md).

Roles:

- **Owner**: the organisation's first admin; also adds admins, transfers ownership, deletes the organisation.
- **Admin**: dashboard, borrowers (add / view / edit / delete), loans, collections,
  ledger, expenses, reports, staff, recycle bin, and approval of access requests.
- **Collector**: customer list, record payments (including ₹0 / not paid), GPay
  proof, receipts, and history.
- **Borrower**: own loan, outstanding balance, and payment history.

## Run locally

```bash
# 1. Backend (Python 3.9+)
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # then fill in values (see below)
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8001

# 2. Web app, production build (served by the backend at http://localhost:8001)
cd web && npm install && VITE_API_BASE_URL= npm run build

#    …or the dev server with hot reload at http://localhost:5173 (proxies /api to :8001)
cd web && npm run dev
```

For local testing without a real SMS gateway, set `OTP_DEV_MODE=true` in
`backend/.env` — the OTP is then also returned in the API response / shown on
screen. There is no browser-only demo mode: every login and every screen always
calls the real backend and reads/writes the real database.

## Data and security

- **Storage.** Supabase Postgres (`DB_BACKEND=supabase` + `DATABASE_URL`, the
  Session pooler connection string). `DB_BACKEND=sqlite` is only for tests and
  throwaway local databases. Nothing is kept only in memory, so data survives restarts.
- **Sessions.** Login issues a signed session token (`AUTH_SECRET`). Every
  endpoint checks the role on the server.
- **Deleting a borrower.** This is a soft delete (`is_deleted`, `deleted_at`,
  `deleted_by`). Loans, payments, receipts and the audit log are kept. Records
  with payment history can never be permanently erased.
- **Duplicate protection.** Payments and new loans accept an `Idempotency-Key`
  header, so retries after a double tap or slow network are not recorded twice.
- **Audit fields.** Records carry `created_by`/`updated_by`, and every change is
  written to the audit log.

## Production checklist (`backend/.env`)

| Setting | Production value |
|---|---|
| `AUTH_SECRET` | long random string (see `.env.example`) |
| `OTP_DEV_MODE` | `false`, and connect an SMS gateway in `services/sms.py → send_otp_sms()` |
| `SEED_DEMO_DATA` | `false` |
| `ADMIN_USERS` / `COLLECTOR_USERS` | real names and numbers |
| `CORS_ORIGINS` | your domain |
| `DB_BACKEND` | `supabase` |
| `DATABASE_URL` | Supabase Session pooler URI (keep secret) |
| `UPLOAD_DIR` | a persistent folder (payment proofs) |

Serve over HTTPS. Back up `backend/data/` and `UPLOAD_DIR` regularly.

## Deploying (Netlify + Render)

The frontend (`web/`, Vite) is deployed to Netlify. Netlify only serves static
files, so the backend needs its own host — `render.yaml` at the repo root is a
[Render](https://render.com) Blueprint that deploys `backend/` as a web
service.

1. On Render: **New → Blueprint** → connect this GitHub repo → Render reads
   `render.yaml`. Fill in `ADMIN_USERS`, `COLLECTOR_USERS`,
   `ADMIN_SECRET_KEYWORD`, `ADMIN_WHATSAPP` with the same values you use in
   `backend/.env` (these are marked `sync: false` so they're never committed).
   Deploy — Render gives you a URL like `https://digivasool.onrender.com`.
2. On Netlify: the site's `web/netlify.toml` already sets
   `VITE_API_BASE_URL` to that Render URL. If Render assigns a different
   subdomain, update that value and push — Netlify rebuilds automatically.
3. `CORS_ORIGINS` in `render.yaml` must match the Netlify site's exact origin
   (`https://digivasool-z42w.netlify.app`) or the browser will reject every API
   call with "Failed to fetch".

**Known limits of the free tier**, so there are no surprises later:

- Render's free plan has **no persistent disk** — every redeploy or
  auto-sleep/wake cycle wipes the SQLite file, i.e. all loans/payments are
  lost. Fine for testing today; before trusting it with real money, either
  attach a paid Render disk (`DB_PATH` already points at a mountable folder)
  or use `DB_BACKEND=supabase` with `DATABASE_URL` so data lives outside the
  container.
- `OTP_DEV_MODE=true` is required until a real SMS gateway is wired into
  `backend/services/sms.py → send_otp_sms()` — until then the OTP is
  returned directly in the API response instead of texted.
- Render's free instance sleeps after 15 minutes of inactivity; the first
  request after a sleep can take ~30–50s to wake it up.

## Tests

```bash
# Backend, on a throw-away SQLite database (fast; run before every push)
cd backend && .venv/bin/python -m pytest tests -q

# Backend on REAL Postgres (production runs on Postgres; run before every deploy).
# Use a local database whose name contains "test" — these suites drop and recreate its tables.
createdb api_test
RLS_TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/api_test .venv/bin/python -m pytest \
  tests/test_api_postgres.py tests/test_pg_pool.py tests/test_rls_postgres.py -q
for m in test_multitenant test_role_preview test_subscription test_integrity_fixes test_gaps_closed; do   # fresh tables per module
  psql api_test -c 'DROP TABLE IF EXISTS documents, files, schema_migrations CASCADE'
  MT_TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/api_test .venv/bin/python -m pytest tests/$m.py -q
done

# Web app
cd web && npm run lint && npm run build
```

The SQLite suite alone does not catch Postgres-only problems: in December 2026 every document update
crashed on Postgres (production) while all SQLite tests passed. `tests/test_api_postgres.py` now covers
recording, editing and deleting payments, closing, restoring and staff edits on Postgres.

### One-off data tidy-ups (`backend/scripts/maintenance.py`, report only unless `--apply`)

- `phones`: staff saved as `0XXXXXXXXXX` / `0091…` could never sign in; moves them to the canonical number.
- `collector-ids`: links older loans and payments to collector accounts (rename-proof); run after `phones`.

### Android app

`npm run android:sync` builds the web app for the app and registers the Capacitor plugins (App: back button;
Filesystem + Share: PDFs, Excel and receipts are saved through the share sheet, because a WebView can't
download or print). Build the APK with `npm run android:apk` on a machine with the Android SDK, and test file
saving, the camera and the back button on a real phone before publishing.

### Repairing payments saved during the 22–24 Dec 2026 outage

Payments recorded in production while that bug was live were saved but never added to their loan, and
retries saved extra rows. Do not delete them in the app (it would subtract money that was never added).
Review them with `cd backend && .venv/bin/python scripts/repair_payments.py` (report only), then apply
`--keep <payment_id>` (real payment) or `--discard <payment_id>` (duplicate / failed attempt) per row.
