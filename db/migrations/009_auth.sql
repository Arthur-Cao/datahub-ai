-- 009: authentication, sessions and the audit trail (Phase 5a, ADR-026..028).
--
-- users         One row per person. Only a scrypt hash of the password is stored (never the password).
--               Users are created by the Python CLI (`users load`, `users set-password`), not by the API.
-- user_sessions Server-side sessions. The browser holds a random token in an HttpOnly cookie; only its
--               SHA-256 is stored, so a copy of this table cannot be replayed as a login.
-- audit_logs    Append-only trail of security-relevant actions; a trigger rejects UPDATE, DELETE and TRUNCATE.
--
-- `datahub_workflow` is a NOLOGIN group with the narrow write grants the API needs. The API login role
-- (created by `db create-api-role`) is a member of both `datahub_readonly` and `datahub_workflow`.

CREATE TABLE users (
    user_id             TEXT        PRIMARY KEY CHECK (user_id ~ '^[A-Za-z0-9_-]{1,32}$'),
    username            TEXT        NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,63}$'),
    department          TEXT        NOT NULL,
    role                TEXT        NOT NULL CHECK (role IN ('BUSINESS_USER', 'DATA_ENGINEER',
                                                             'DATA_GOVERNANCE_OFFICER', 'ADMINISTRATOR')),
    email               TEXT        NOT NULL,
    password_hash       TEXT,                                   -- NULL: the account cannot log in
    is_active           BOOLEAN     NOT NULL DEFAULT true,
    failed_login_count  INTEGER     NOT NULL DEFAULT 0 CHECK (failed_login_count >= 0),
    locked_until        TIMESTAMPTZ,
    last_login_at       TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_sessions (
    session_id    BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    token_hash    BYTEA       NOT NULL UNIQUE CHECK (length(token_hash) = 32),   -- SHA-256 of the cookie token
    user_id       TEXT        NOT NULL REFERENCES users (user_id),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at    TIMESTAMPTZ NOT NULL,
    revoked_at    TIMESTAMPTZ,
    CHECK (expires_at > created_at)
);
CREATE INDEX user_sessions_user_idx ON user_sessions (user_id);

CREATE TABLE audit_logs (
    audit_id       BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_user_id  TEXT        REFERENCES users (user_id),      -- NULL: anonymous (e.g. unknown user) or CLI
    action         TEXT        NOT NULL CHECK (action ~ '^[A-Z][A-Z_]{2,63}$'),
    entity_type    TEXT,
    entity_id      TEXT,
    details        JSONB       NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX audit_logs_occurred_idx ON audit_logs (occurred_at DESC);
CREATE INDEX audit_logs_entity_idx ON audit_logs (entity_type, entity_id);

CREATE FUNCTION audit_logs_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only (% rejected)', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only();
CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
    FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only();

-- Least-privilege write access for the API (ADR-023, extended by ADR-026). No DELETE anywhere.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'datahub_workflow') THEN
        CREATE ROLE datahub_workflow NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO datahub_workflow;
-- Login reads the hash and lockout state; it may only change the lockout and last-login columns.
GRANT SELECT (user_id, username, department, role, password_hash, is_active, failed_login_count, locked_until)
    ON users TO datahub_workflow;
GRANT UPDATE (failed_login_count, locked_until, last_login_at) ON users TO datahub_workflow;
GRANT SELECT, INSERT ON user_sessions TO datahub_workflow;
GRANT UPDATE (revoked_at) ON user_sessions TO datahub_workflow;
GRANT INSERT ON audit_logs TO datahub_workflow;
