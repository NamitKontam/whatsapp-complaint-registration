# WhatsApp Complaint Registration System

Full-stack complaint management for citizens, administrators, and field
workers. Citizens can register and track complaints through WhatsApp;
administrators classify and route complaints, and field workers handle their
assigned tasks through a dedicated mobile-friendly portal.

## Architecture and technology stack

| Layer | Technologies |
| --- | --- |
| Backend | Python, FastAPI |
| Database | PostgreSQL, SQLAlchemy |
| Migrations | Alembic |
| WhatsApp integration | Meta WhatsApp Cloud API |
| Admin frontend | React, Vite (JavaScript/JSX in the current source) |
| Worker frontend | Mobile-first React/Vite portal (JavaScript/JSX in the current source) |
| Background processing | PostgreSQL-backed inbox and outbox workers |
| Authentication | JWT, OTP, Argon2 password hashing |
| Development and testing | Pytest, Ruff, ngrok |

The Admin and Worker experiences are separate areas of the same React/Vite
application, built and deployed together as one Vercel frontend. The Worker
portal is served under `/worker`. TypeScript is not currently used in the
frontend source.

## Core features

### WhatsApp complaint registration

- Register complaints through WhatsApp conversations using text, images,
  audio, and location messages.
- Maintain conversation state and resumable complaint drafts.
- Generate unique complaint reference numbers and reply with complaint status.
- Handle duplicate webhook events and bounded message retries.

### Administration and complaint routing

- Role-based Admin and Super Admin authentication.
- Department and complaint category management, with department-based
  complaint visibility and access control.
- Manual complaint classification and Admin assignment.
- Workload-based complaint distribution.
- Complaint status tracking and history.

### Worker management and assignments

- Worker creation, department membership, and WhatsApp notification consent.
- OTP-based Worker authentication followed by separate JWT sessions.
- Mobile-first Worker dashboard for assigned complaints.
- Assignment acceptance, work commencement, completion reporting, and issue
  reporting.
- Assignment history and Admin review separate from Worker completion
  reporting.

### Reliability and security

- Durable PostgreSQL inbox and outbox processing.
- Webhook signature verification, idempotent event processing, and bounded
  retries.
- OTP challenges are stored as digests; delivery material is encrypted and
  sent through Meta WhatsApp templates when configured.
- Persistent authentication rate limiting and department-level authorization.
- Configurable retention for completed inbox payloads and pending WhatsApp
  statuses.

## Application structure

- `backend/` — FastAPI application, database models, migrations, services, and
  tests.
- `frontend/` — One React/Vite application with Admin and mobile-first Worker
  experiences, deployed together to Vercel.
- [Project plan](docs/PROJECT_PLAN.md) — Project specification and roadmap.
- [Operations guide](docs/OPERATIONS.md) — Deployment, migrations, media
  storage, monitoring, and recovery procedures.

## Development setup

Requirements: Python 3.12 or newer, Node.js with npm, and PostgreSQL. The
backend dependencies are defined in `backend/pyproject.toml` and locked in
`backend/uv.lock`, so the setup below uses the supported `uv` workflow. Install
the `uv` CLI if it is not already available (`python -m pip install uv`).
Meta developer credentials and a publicly reachable webhook are needed for
live WhatsApp testing; ngrok can provide a temporary HTTPS endpoint for local
development.

### Backend

1. Copy `backend/.env.example` to `backend/.env` and configure local settings,
   including `DATABASE_URL` and `MIGRATION_DATABASE_URL`. Keep populated
   environment files and secrets out of version control.
2. From `backend/`, install dependencies, apply migrations, and start FastAPI:

   ```sh
   uv sync --dev
   uv run alembic upgrade head
   uv run uvicorn app.main:app --reload --no-proxy-headers
   ```

### Frontend

From `frontend/`, install dependencies and start the Vite development server:

```sh
npm ci
npm run dev
```

Vite proxies local `/api` requests to the backend. `npm test` runs frontend
tests, and `npm run build` creates a production build.

## Staging setup

Use a dedicated staging database and inject settings from a protected
environment or secret manager. Configure `DATABASE_URL` for the application
role and `MIGRATION_DATABASE_URL` for the migration role; use the direct,
unpooled database endpoint for migrations. Apply `alembic upgrade head` before
deploying the backend, then verify the current revision and schema. Configure
`APP_ENV`, the exact `CORS_ALLOWED_ORIGINS`, WhatsApp webhook/API settings, and
the Worker OTP settings required by the chosen delivery mode. Worker portal
login uses `whatsapp_text` delivery: the portal returns a `wa.me` link to the
public `WHATSAPP_BUSINESS_DISPLAY_NUMBER`, and OTP delivery starts only after
the worker sends the prefilled `LOGIN` command from their registered number.
Set `WORKER_LOGIN_REQUEST_EXPIRY_SECONDS`; this does not replace the OTP expiry.
No Authentication template is used for this login flow. Use persistent media
storage and staging-only Meta credentials. Never place database or service
credentials in frontend `VITE_*` variables.

## Trusted proxies and rate-limit client IPs

The backend uses the resolved client IP for Admin login and Worker OTP IP rate
limits. `TRUSTED_PROXY_IPS` is an empty-by-default, comma-separated list of
proxy IP addresses or CIDR ranges. The application considers
`X-Forwarded-For` only when the immediate socket peer matches this list; it
walks the chain from right to left, skips trusted proxies, and selects the
first untrusted address. `X-Real-IP` and RFC `Forwarded` are not used.

### Deployment requirements

- **Directly exposed application:** leave `TRUSTED_PROXY_IPS` empty.
- **Behind a reverse proxy:** configure only the actual proxy IP addresses or
  CIDR ranges in `TRUSTED_PROXY_IPS`. The reverse proxy must overwrite or
  sanitize incoming `X-Forwarded-For`.
- **Uvicorn:** start the backend from `backend` with
  `uvicorn app.main:app --no-proxy-headers`, or configure the equivalent
  `proxy_headers=False` setting in the process manager. Uvicorn enables proxy
  headers by default; disabling that middleware prevents it from independently
  rewriting the socket peer before the application resolver runs.
- Never trust a broad private network unless every host in that range is a
  controlled proxy.

If a trusted proxy omits `X-Forwarded-For`, its socket IP is used for rate
limiting. A malformed forwarded chain, invalid/missing socket IP, or a chain
containing only trusted addresses is rejected with HTTP 400 before
authentication. Forwarding headers from untrusted peers are ignored.

## Health probes and retention

- `GET /health/live` reports that the process is running and does not query the
  database.
- `GET /health/ready` checks database connectivity only. It does not report
  inbox or outbox worker health; the application does not currently have
  reliable per-instance worker heartbeats.
- Completed inbox payload cleanup is disabled unless
  `WHATSAPP_INBOX_COMPLETED_PAYLOAD_RETENTION_DAYS` is explicitly configured.
  When enabled, it nulls payloads on old completed events while preserving
  event IDs, deduplication keys, message IDs, timestamps, and outbox references.
  `WHATSAPP_INBOX_CLEANUP_BATCH_SIZE` and
  `WHATSAPP_INBOX_CLEANUP_INTERVAL_SECONDS` control batch processing. This
  irreversibly removes the stored payload and sender identifier; the migration
  downgrade refuses after tombstones exist. See
  [the operations guide](docs/OPERATIONS.md) for policy, monitoring, and recovery
  requirements.
- Pending WhatsApp status cleanup runs in the FastAPI lifespan and is configured
  by `PENDING_WHATSAPP_STATUS_RETENTION_DAYS`,
  `PENDING_WHATSAPP_STATUS_CLEANUP_INTERVAL_SECONDS`, and
  `PENDING_WHATSAPP_STATUS_CLEANUP_BATCH_SIZE`.
- Cleanup deletes only old callbacks whose provider message ID is already
  assigned to an outbound message for a different recipient. Callbacks with an
  unknown provider ID, or a matching recipient, are retained because they may
  still be reconciled. This is intentionally conservative: unmatched callbacks
  can remain indefinitely because age alone cannot establish that they are safe
  to delete.

## Development Principles

- Incremental implementation.
- Test before committing.
- Maintain clean Git history.
- Never commit credentials or secrets.
