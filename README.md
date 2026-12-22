# WhatsApp Complaint Registration System

A WhatsApp-based complaint registration system built using
Meta WhatsApp Cloud API and FastAPI.

## Technology Stack

- Python
- FastAPI
- PostgreSQL
- SQLAlchemy
- Alembic
- Meta WhatsApp Cloud API
- ngrok

## Project Goals

- Register complaints through WhatsApp.
- Accept text, images, audio and location.
- Maintain conversation state.
- Generate unique complaint reference numbers.
- Store complaint history.
- Provide an administrator dashboard in a future phase.

## Development Roadmap

1. Meta and WhatsApp setup
2. FastAPI foundation and ngrok
3. WhatsApp webhook and messaging
4. Database and complaint state machine
5. Media and location handling
6. Reliability and edge cases
7. Admin dashboard and deployment

## Current Status

Phase 1 - Meta and WhatsApp setup.

See docs/PROJECT_PLAN.md for the complete specification.

For deployment, migration, media-storage, and recovery procedures, see
[docs/OPERATIONS.md](docs/OPERATIONS.md).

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

## Health probes and pending status retention

- `GET /health/live` reports that the process is running and does not query the
  database.
- `GET /health/ready` checks database connectivity only. It does not report
  inbox or outbox worker health; the application does not currently have
  reliable per-instance worker heartbeats.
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
