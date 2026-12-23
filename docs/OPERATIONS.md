# Production Deployment, Migration, and Recovery

This guide describes the behavior present in this repository. It does not mean
that a production environment, backup schedule, or restore procedure has been
configured or tested.

## Database migrations

Alembic has one linear history from `d25fde604a81` to the current head
`9d7c1a4b8e63`. FastAPI startup validates configuration and starts workers; it
does not run migrations. Run migrations as a separate, controlled release step
before deploying application code that requires the new schema.

The Alembic environment reads `MIGRATION_DATABASE_URL` by default. Its
environment selector accepts `development` and `test`, not `production`; do
not pass `-x environment=production`. The migration process also loads
application `Settings`, so when `APP_ENV=production` it must receive the
production settings required by configuration validation, including
`DATABASE_URL`. Restrict access to those secrets in the migration job.

1. Prepare PostgreSQL and two URLs that point to the same intended database:
   `DATABASE_URL` uses a dedicated application role with only the runtime
   privileges the application requires; `MIGRATION_DATABASE_URL` uses a
   separate migration role with schema-changing privileges. Configure
   PostgreSQL TLS, network access, and connection limits in the hosting
   environment.
2. Before a release, verify the migration URL targets the intended database
   and schema, and that a recent database and media backup exists. Using the
   same approved connection target, confirm:

   ```sql
   SELECT current_database(), current_schema();
   SHOW search_path;
   ```

   Compare the result with the deployment change record; do not log the
   connection URL or its credentials.
3. From `backend/`, with the intended production environment and migration
   credentials injected by the deployment secret manager, run:

   ```text
   alembic upgrade head
   alembic current
   alembic heads
   alembic check
   ```

4. Confirm the current revision equals the sole head before rolling out the
   application. `alembic check` should report no new upgrade operations. Verify
   the migration URL's database and schema target through the approved secret
   manager and database connection metadata; never print the URL or credentials
   into deployment logs. Do not run these commands against development or test
   URLs.

The isolated PostgreSQL test database is currently at `9d7c1a4b8e63`, and
`alembic check` reports no new upgrade operations there. The complaint draft
partial unique index is declared in current model metadata. Production schema
parity has not been verified.

### Fresh installation and historical downgrade replay

A clean PostgreSQL 16.1 database was upgraded from base to `9d7c1a4b8e63`
successfully. On that same disposable database, downgrading all the way to
`base` succeeded but left the PostgreSQL enum types `complaint_status`,
`conversation_state`, and `message_type` behind. Re-upgrading then failed in
`d25fde604a81` with `DuplicateObject: type "complaint_status" already exists`.

The initial `d25fde604a81` upgrade creates `complaint_status` inline through
`sa.Enum`. Its downgrade drops the tables but does not drop the named enum
types. In addition, `b6c4d93e2a11` recreates `complaint_status` while removing
the `ABANDONED` value. Therefore, the failure occurs after a full
downgrade-to-base/re-upgrade sequence, not during the first upgrade of a clean
database. The Alembic history is linear, but downgrading to base does not return
the database to a genuinely clean state.

Do not use `alembic downgrade base` as a database reset procedure or manually
drop these types from a shared database. Use a newly provisioned disposable
database for a clean install. If a database has already been downgraded to base
and must be replayed, stop and obtain a separately reviewed recovery plan that
checks the exact remaining objects and dependencies. Do not edit the applied
historical migrations in place.

### Recovering the concurrent retention index

Revision `9d7c1a4b8e63` creates
`public.ix_inbound_whatsapp_events_completed_processed_at_id` concurrently.
An interrupted concurrent build can leave an index object with the correct name
but `indisvalid = false`. Because the migration uses `IF NOT EXISTS`, retrying
it may skip that invalid object; the migration revision alone does not prove
that the index is usable.

First inspect the catalog on the intended database:

```sql
SELECT n.nspname AS schema_name, t.relname AS table_name,
       i.relname AS index_name, ix.indisvalid, ix.indisready, ix.indislive,
       pg_get_indexdef(i.oid) AS index_definition
FROM pg_index AS ix
JOIN pg_class AS i ON i.oid = ix.indexrelid
JOIN pg_class AS t ON t.oid = ix.indrelid
JOIN pg_namespace AS n ON n.oid = t.relnamespace
WHERE n.nspname = 'public'
  AND t.relname = 'inbound_whatsapp_events'
  AND i.relname = 'ix_inbound_whatsapp_events_completed_processed_at_id';
```

The expected index is a non-unique btree on `(processed_at, id)` with predicate
`status = 'COMPLETED' AND processed_at IS NOT NULL`; `indisvalid`,
`indisready`, and `indislive` must all be true. If an index build is still
active, wait for it to finish and inspect the result again. Check for an active
build with:

```sql
SELECT pid, phase, command, relid::regclass AS table_name
FROM pg_stat_progress_create_index
WHERE relid = 'public.inbound_whatsapp_events'::regclass;
```

Do not drop a valid index or an object whose definition has not been verified.

If the same-named index is confirmed invalid, coordinate with the database
owner, ensure no migration/index build is active, and pause cleanup if its
queries would impose unacceptable load without the index. On the approved
target only, remove that invalid object outside a transaction:

```sql
DROP INDEX CONCURRENTLY IF EXISTS
  public.ix_inbound_whatsapp_events_completed_processed_at_id;
```

If Alembic is still at parent revision `ca71e9b60d42`, rerun the controlled
`alembic upgrade head`. If Alembic is already at `9d7c1a4b8e63`, the migration
will not run again; have the DBA recreate the exact index concurrently, or use
a separately reviewed forward migration. In either case, verify the catalog
flags and definition again. `alembic check` is not a substitute for checking
index validity. No index drop or rebuild is part of routine application
startup.

### Completed inbox payload retention

Retention is disabled unless
`WHATSAPP_INBOX_COMPLETED_PAYLOAD_RETENTION_DAYS` is explicitly set to a
positive, policy-approved value. Do not enable a period until the data owner
has approved it; the commented `30`-day example in `backend/.env.example` is
not an active default. The other settings are:

- `WHATSAPP_INBOX_CLEANUP_BATCH_SIZE` — defaults to `100` (maximum `5000`).
- `WHATSAPP_INBOX_CLEANUP_INTERVAL_SECONDS` — defaults to `3600`.

When enabled, each application process starts one cleanup loop. Multiple
replicas coordinate with PostgreSQL row locks and `SKIP LOCKED`. Each committed
batch only tombstones old `COMPLETED` events with no claim or lease; pending,
processing, retry-scheduled, and failed events are not eligible. The row is
retained, while `event_payload` and `sender_identifier` are set to SQL NULL.
Event IDs and keys, WhatsApp message IDs, event type and status, received,
provider, and processing timestamps, and foreign-key references remain. This
preserves duplicate suppression, outbound references, and complaint timeline
timestamps.

Tombstoning irreversibly removes the stored normalized payload and sender
identifier from the live database. Cleanup logs only completed counts and
exception types, not event contents or personal information. Monitor application
logs for `Completed inbox event payloads tombstoned: count=...` and
`Inbox payload cleanup failed: error_type=...`; alert on repeated failures and
investigate sustained cleanup lag. A zero count is not logged. The readiness
probe checks database connectivity, not cleanup-worker health, so it cannot
confirm that retention is running.

Account for backups and WAL/PITR in the approved retention policy: they may
retain payloads after the live row has been tombstoned. To recover a payload,
restore an appropriate pre-cleanup backup or point in time to an isolated
recovery database and extract it through an approved process; do not overwrite
the live database to recover a single event. The `9d7c1a4b8e63` downgrade
explicitly refuses while any `event_payload IS NULL` row exists. Even if that
guard were bypassed, a downgrade cannot restore the removed payloads. Treat
that migration as non-reversible after tombstones exist and use a forward fix
rather than attempting to reconstruct data.

### Downgrade and rollback safety

Treat production downgrades as unsafe unless the exact migration has a
data-preservation guarantee and its downgrade has been tested on a disposable
copy of the target data. A successful DDL downgrade does not mean customer
data was restored.

- **`e738b5a09c42_drop_user_name.py` is not reversible.** Its upgrade drops
  `users.name` without copying its values. Its downgrade only adds a nullable
  `name` column, so the former values cannot be recovered from that migration.
  `7a1b9c3d4e5f_add_whatsapp_profile_name_to_users.py` adds
  `whatsapp_profile_name` but does not copy `users.name` into it. Do not rewrite
  these already-applied revisions; doing so would make migration history
  inconsistent across installations. Back up before upgrades and use a
  forward-fix or a coordinated backup restore for rollback.
- Other downgrades can discard data or collapse state. Examples include
  `b6c4d93e2a11_add_complaint_draft_expiry.py` dropping populated
  `last_activity_at` values (its guard only refuses while `ABANDONED`
  complaints exist), and `e4b7c2d9a1f6_worker_invitation_consent_outbox.py`
  dropping Worker consent fields without checking whether consent evidence is
  present. The latter guards invitation/outbox records, not all consent
  metadata.
- Some later revisions explicitly refuse downgrade when their new data is
  present, including durable inbox events, pending/outbox reconciliation state,
  Worker invitation rows, unsupported-message rows, and completed inbox
  payload tombstones. Other revisions drop newly added columns or tables or map
  newer enum states to older states.
  Review each exact revision and its guard before considering rollback.
- The only PostgreSQL migration integration suite currently present exercises
  the Worker invitation migration using a transaction against the isolated test
  database. It is not a full fresh-database upgrade/downgrade test of the
  complete chain, and the `users.name` downgrade is not covered.

Prefer expand/contract releases and forward fixes. If data must be retained
across a destructive schema change, design and test a separate preservation
step before deployment; do not infer or fabricate missing customer data.

## Application deployment

### Configuration and secrets

Use [`backend/.env.example`](../backend/.env.example) as the setting-name
reference, but inject production values from a secret manager or protected
process environment rather than committing a populated `.env` file. Set
`APP_ENV=production`; configure the PostgreSQL URLs and all required independent
authentication, rate-limit, WhatsApp, and webhook secrets. Configure OTP and
invitation credentials when those features are enabled. Keep the application
database role separate from the migration role; both URLs should target the
intended production database.

The process loads `.env` relative to its working directory. If relying on that
file in a non-production environment, start from `backend/`; production should
prefer explicit environment injection. Production configuration requires an
absolute `MEDIA_STORAGE_DIR`.

### Proxy, frontend, and process startup

The frontend uses relative `/api/...` URLs by default. Vite continues to proxy
`/api` to `http://127.0.0.1:8000` during local development. For a separate
Vercel origin, set `VITE_API_BASE_URL` in the Vercel build environment to the
exact ngrok HTTPS backend origin, for example
`https://staging-example.ngrok.app`, without a trailing slash or `/api`.
Both Admin and Worker clients use this origin while preserving separate bearer
authentication.

Set `CORS_ALLOWED_ORIGINS` in FastAPI to the exact Vercel origin, for example
`https://complaints-staging.vercel.app`. Multiple origins can be comma-separated.
Wildcard origins are rejected, credentialed CORS is disabled, and production
startup fails without an explicit allowlist. Configure the exact Vercel preview
or production origin separately; do not add wildcard Vercel domains.

Frontend variables are public build-time values. Never put database URLs,
JWT secrets, Meta tokens, webhook secrets, OTP keys, or migration credentials
in `VITE_*` variables.

When an ngrok URL changes, update `VITE_API_BASE_URL` and redeploy the Vercel
frontend, then update `CORS_ALLOWED_ORIGINS` and restart FastAPI if the old
origin value is removed. Meta webhook callback configuration must also be updated
to the current public ngrok HTTPS URL.

For the local staging setup, ngrok is the immediate network hop to Uvicorn.
Do not assume or configure its loopback/network peer address until it is
observed locally. Leave `TRUSTED_PROXY_IPS` empty initially and keep Uvicorn
proxy-header handling disabled. If forwarding real client IPs is deliberately
enabled later, test the immediate peer and configure only that exact peer
network; never trust a broad private range.

For direct exposure, leave `TRUSTED_PROXY_IPS` empty. Behind a reverse proxy,
configure only the actual proxy IPs/CIDRs and have the proxy overwrite or
sanitize `X-Forwarded-For`. Run Uvicorn with proxy-header rewriting disabled;
for example, from `backend/`:

```text
uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-proxy-headers
```

Terminate TLS at a controlled HTTPS proxy or load balancer. Do not trust an
entire private network unless every host in it is a controlled proxy.

Each FastAPI process starts an inbox worker, an outbox worker, and pending
status cleanup in its lifespan. There is no separate worker command. Multiple
application replicas can claim inbox work using PostgreSQL row locks,
`SKIP LOCKED`, and expiring renewable leases. Outbox dispatch rechecks and locks
each message row, and commits an uncertain state before making the external
send. These mechanisms coordinate work across replicas, but each additional
Uvicorn process also starts another set of pollers. Prefer one Uvicorn process
per container and scale replicas deliberately; account for the per-process
SQLAlchemy connection pool when setting replica counts and PostgreSQL
`max_connections`. The application has no explicit pool-size configuration.

Allow the process manager to complete FastAPI lifespan shutdown. Inbox work
interrupted during shutdown remains leased until the lease expires and can
then be retried; with the default lease this can delay recovery by up to five
minutes. Cancellation during an external send is recorded as uncertain to
avoid a blind duplicate send. Do not automatically reset uncertain outbox
rows to retry; investigate the provider outcome first.

## Media storage

WhatsApp media is downloaded to local storage, not object storage. The service
validates Meta's media URL host, supported MIME type, declared size, actual
streamed size, and optional SHA-256 digest. It streams into a temporary file in
the destination directory, enforces `WHATSAPP_MEDIA_MAX_SIZE_BYTES` while
reading, and atomically renames the completed file. The generated UUID storage
key is not derived from the provider filename. Temporary files are removed
after ordinary failed downloads.

Complaint media retrieval requires Admin authentication and applies the
complaint's department access scope before resolving the storage key. The
resolved path is checked to remain under the configured media directory.

Operational requirements:

- Set `MEDIA_STORAGE_DIR` to a persistent, writable volume with enough capacity
  for evidence and backups. Monitor free space and filesystem errors.
- Every API replica that can serve complaint media must see the same durable
  media files at the configured path. Separate per-replica local disks can
  produce attachment 404s after a request reaches another replica.
- A process crash after a completed file rename but before the database
  transaction commits can leave an unreferenced file. There is no automatic
  orphan-file cleanup. Treat files as complaint evidence; do not delete them
  automatically without an approved retention policy and a reviewed
  reconciliation process.
- The application does not guarantee local files survive container replacement,
  host loss, or deployment. That durability comes from the mounted storage and
  its backup configuration.
- Filesystem errors, including full-disk and permission errors, surface as
  media download errors. Transient errors are retried by the inbox worker using
  its configured backoff and attempt limit; exhausted events become terminal
  failures and require operator attention. Temporary-file removal is attempted
  after ordinary download failures, but a filesystem failure can prevent that
  cleanup.

## Backup and recovery

Backups, PostgreSQL point-in-time recovery, media snapshots, secret escrow, and
restore drills are infrastructure/operator responsibilities; this application
does not create or verify them.

1. Back up PostgreSQL regularly with the hosting provider's managed backup
   facility or a protected `pg_dump` archive. For example, with connection
   strings and paths injected by the operator:

   ```text
   pg_dump --format=custom --file "$BACKUP_FILE" --dbname "$DATABASE_URL"
   pg_restore --list "$BACKUP_FILE"
   ```

   For point-in-time recovery, configure and monitor PostgreSQL WAL archiving
   and retention. Keep backups encrypted and access-controlled.
2. Back up the entire media volume, preserving file contents and permissions.
   Coordinate the database and media backup points. For a consistent recovery
   point, quiesce application writes and workers while taking coordinated
   snapshots, or use storage/database snapshot facilities with a documented
   consistency procedure. Independently timed database and media backups can
   leave database rows without files or files without rows.
3. Back up required secrets separately and securely, including Admin and
   Worker JWT keys, Admin rate-limit and enabled OTP digest/encryption keys,
   Meta access credentials, webhook verification token, and Meta app secret.
   A database backup does not contain these secrets. Losing the OTP encryption
   key prevents decryption of still-active encrypted delivery material;
   rotating JWT keys invalidates existing tokens.
4. For recovery, first pause incoming HTTP and Meta webhook traffic, or safely
   reject it without falsely acknowledging webhook delivery. Stop application
   replicas and workers, then restore the database into a fresh recovery
   target and restore the media volume to the same recovery point. For a
   logical archive, create an empty target database first, then run:

   ```text
   pg_restore --no-owner --dbname "$RESTORE_DATABASE_URL" "$BACKUP_FILE"
   ```

   Restore the matching secret versions, and verify database revision,
   permissions, media availability, and health endpoints. Resume incoming HTTP
   and Meta webhook traffic only after database and media restoration, secret
   restoration, and verification are complete. Use a separate restored
   environment for verification where possible.
5. After a restore, inbox events in `PROCESSING` can be reclaimed after their
   leases expire, and message deduplication helps make replay safe. Events
   created after the restore point are absent unless redelivered by Meta or
   recovered separately. Inspect durable inbox/outbox state before resuming
   traffic.
6. Outbox rows in an uncertain state must not be blindly resent. Check known
   delivery callbacks and available provider/business records, then use an
   explicit operator decision for any resend. The application does not provide
   a general automatic reconciliation of provider sends whose acceptance was
   uncertain.

No production backup, point-in-time restore, or media recovery drill has been
performed as part of this repository change.
