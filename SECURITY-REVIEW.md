# Test Database Selector Security Review

**Verdict: FAIL**

Review scope: `backend/database_test_support.py`, `backend/tests/conftest.py`,
`backend/tests/test_database_fixture.py`, and `backend/app/core/config.py`.
This was a read-only review. No database connection, database creation,
migration, or database-dependent test was performed.

## Findings

### 1. Development database target aliases can evade comparison

- **Severity:** Medium
- **Confidence:** 9/10
- **Location:** [`backend/database_test_support.py`](backend/database_test_support.py#L23-L29)
- **Impact:** Development-target detection compares the parsed URL's host,
  port, and database name. It does not account for PostgreSQL `host` query
  overrides, DNS/IP aliases, or equivalent local socket destinations. A test
  URL can therefore describe a different target to this comparison while
  reaching the same development server. If that server has a database with an
  allowlisted name, the later `current_database()` name check does not
  distinguish the server.
- **Recommendation:** Reject equivalent destinations using a canonicalized
  PostgreSQL connection target, including query-based hosts and local socket
  configuration. Fail closed if equivalence cannot be established.

### 2. Test database environment mutation is not restored

- **Severity:** Low
- **Confidence:** 7/10
- **Location:** [`backend/tests/conftest.py`](backend/tests/conftest.py#L30-L31)
- **Impact:** Test collection replaces process-wide `DATABASE_URL` and clears
  the settings cache without restoring either afterward. This leaves the
  process configured with the test URL after fixture setup. It does not itself
  select the development database, but can affect other work performed in the
  same long-lived Python process.
- **Recommendation:** Keep the test configuration isolated to the test
  process, or restore the original environment value and settings cache when
  the test session ends.

## Controls observed

- `complaints_test_db` remains the default allowed test database.
- `complaints_phase8_audit_db` requires the exact process environment value
  `PHASE8_AUDIT_TEST_DATABASE=1`; other database names are rejected.
- SQLAlchemy parses the URL, and missing, malformed, or non-PostgreSQL test
  URLs fail closed.
- The fixture checks `current_database()` for both the test engine and the
  application session before yielding. Mismatches and verification failures
  prevent the fixture from proceeding.
- The new focused tests exercise the opt-in, rejection, and mocked connection
  verification paths without connecting to PostgreSQL. The real database
  integration test was not run during this review.

## Conclusion

The selector is **not yet safe to use for the disposable Phase 8 audit
database** until development-target equivalence is handled. This review made no
source changes and did not connect to or modify any database.
