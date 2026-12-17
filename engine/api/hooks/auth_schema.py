"""SQLite schema initialization, policy constants, and seeding for AuthAccessHook."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

SESSION_COOKIE_NAME = "symon_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600
INVITE_TTL_SECONDS = 30 * 60
OAUTH_NONCE_COOKIE_NAME = "symon_oauth_nonce"
OAUTH_STATE_TTL_SECONDS = 10 * 60
OAUTH_EXCHANGE_TTL_SECONDS = 120
PASSKEY_CHALLENGE_TTL_SECONDS = 5 * 60
MAGIC_LINK_TTL_SECONDS = 15 * 60

SETTING_CUSTOMER_CHAT_ENABLED = "customer_chat_enabled"
SETTING_DEFAULTS: dict[str, str] = {
    SETTING_CUSTOMER_CHAT_ENABLED: "1",
}
KNOWN_SETTING_KEYS = frozenset(SETTING_DEFAULTS.keys())

INITIAL_USERS = (
    ("gmcdonald@symoneural.com", "owner"),
    ("symonsayadmin@symoneural.com", "admin"),
)

INITIAL_ROUTES = (
    (
        "/administration",
        "Administration & Access",
        "http://127.0.0.1:8000/administration/",
        0,
        "Manage user credentials, Bearer tokens, customer billing, and per-route permissions.",
    ),
    (
        "/symontraining",
        "SymonTraining Web Control",
        "http://127.0.0.1:8000/symontraining/",
        0,
        "Owner/Admin only: curated tests, exports, MinIO syncs, and RTX 5070 Ti training presets.",
    ),
    (
        "/symonchat",
        "SymonChat",
        "http://127.0.0.1:8000/symonchat/",
        0,
        "Commercial chat with Symon (token-metered for customers, unlimited testing for owners/admins).",
    ),
    (
        "/portal",
        "SyMoNeuRaL Portal",
        "http://127.0.0.1:8000/portal/",
        0,
        "Owner/Admin full lab portal: Chat playground, Live Teaching, MCP Bridge, and sysadmin telemetry.",
    ),
)

ADMIN_ONLY_SLUGS = ("/administration", "/symontraining", "/portal", "/learn", "/minio", "/s3")


def is_admin_only_route(slug: str) -> bool:
    return any(slug == root or slug.startswith(root + "/") for root in ADMIN_ONLY_SLUGS)


def is_account_app_route(slug: str) -> bool:
    """The app host namespace always requires an individual grant, even for operators."""
    return slug.startswith("/apps/")


def grant_admin_defaults(conn: sqlite3.Connection, user_id: int) -> None:
    """Idempotent role grants for the traditional site, excluding remote applications."""
    conn.executemany(
        "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
        ((user_id, row["id"]) for row in conn.execute("SELECT id, slug FROM routes")
         if not is_account_app_route(row["slug"])),
    )


class AccessChangedError(ValueError):
    """A reviewed change no longer matches the saved state."""


_AUTH_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL DEFAULT 'member',
    active INTEGER NOT NULL DEFAULT 1,
    password_hash TEXT,
    created_utc TEXT NOT NULL,
    password_updated_utc TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_utc TEXT NOT NULL,
    expires_at REAL NOT NULL,
    user_agent TEXT DEFAULT '',
    ip_addr TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS invite_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_utc TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used_utc TEXT
);

CREATE TABLE IF NOT EXISTS routes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    target_url TEXT NOT NULL DEFAULT '',
    is_public INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_route_access (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    route_id INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, route_id)
);

CREATE TABLE IF NOT EXISTS api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'symontraining',
    token_prefix TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_utc TEXT NOT NULL,
    last_used_utc TEXT,
    revoked_utc TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by_email TEXT
);

CREATE TABLE IF NOT EXISTS settings_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT NOT NULL,
    changed_utc TEXT NOT NULL,
    changed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    changed_by_email TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_settings_audit_key_time
    ON settings_audit(key, changed_utc DESC);

CREATE TABLE IF NOT EXISTS model_activations (
    model_id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    updated_utc TEXT NOT NULL,
    updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by_email TEXT,
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS model_activation_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id TEXT NOT NULL,
    old_enabled INTEGER,
    new_enabled INTEGER NOT NULL,
    changed_utc TEXT NOT NULL,
    changed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    changed_by_email TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_model_activation_audit_id_time
    ON model_activation_audit(model_id, changed_utc DESC);

CREATE INDEX IF NOT EXISTS idx_sessions_user_id
    ON sessions(user_id);

CREATE INDEX IF NOT EXISTS idx_sessions_expires_at
    ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS oauth_identities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    provider_user_id TEXT NOT NULL,
    provider_login TEXT NOT NULL DEFAULT '',
    provider_email TEXT NOT NULL DEFAULT '',
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_utc TEXT NOT NULL,
    last_login_utc TEXT NOT NULL,
    UNIQUE(provider, provider_user_id)
);
CREATE INDEX IF NOT EXISTS idx_oauth_identities_user_id
    ON oauth_identities(user_id);

CREATE TABLE IF NOT EXISTS oauth_states (
    state_hash TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    next_path TEXT NOT NULL DEFAULT '/symonchat/',
    link_user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    nonce_hash TEXT NOT NULL,
    mobile_redirect_uri TEXT NOT NULL DEFAULT '',
    code_verifier TEXT NOT NULL DEFAULT '',
    created_utc TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_oauth_states_expires_at
    ON oauth_states(expires_at);

CREATE TABLE IF NOT EXISTS oauth_exchange_codes (
    code_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_utc TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used_utc TEXT
);
CREATE INDEX IF NOT EXISTS idx_oauth_exchange_expires_at
    ON oauth_exchange_codes(expires_at);

CREATE TABLE IF NOT EXISTS user_passkeys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credential_id TEXT NOT NULL UNIQUE,
    public_key_cose BLOB NOT NULL,
    alg INTEGER NOT NULL,
    sign_count INTEGER NOT NULL DEFAULT 0,
    transports TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT 'Passkey',
    created_utc TEXT NOT NULL,
    last_used_utc TEXT
);
CREATE INDEX IF NOT EXISTS idx_user_passkeys_user_id
    ON user_passkeys(user_id);

CREATE TABLE IF NOT EXISTS webauthn_challenges (
    challenge_hash TEXT PRIMARY KEY,
    flow TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    email TEXT NOT NULL DEFAULT '',
    rp_id TEXT NOT NULL,
    expected_origin TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webauthn_challenges_expires_at
    ON webauthn_challenges(expires_at);

CREATE TABLE IF NOT EXISTS magic_login_tokens (
    token_hash TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    next_path TEXT NOT NULL DEFAULT '/symonchat/',
    allow_signup INTEGER NOT NULL DEFAULT 1,
    created_utc TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used_utc TEXT
);
CREATE INDEX IF NOT EXISTS idx_magic_login_tokens_expires_at
    ON magic_login_tokens(expires_at);
"""


def init_auth_db(conn: sqlite3.Connection, *, seed_now: str | None = None) -> None:
    """Create auth schema tables/indexes and seed missing initial defaults idempotently."""
    now = seed_now or datetime.now(timezone.utc).isoformat()
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(_AUTH_SCHEMA_SQL)
    # Additive migration for existing DBs created before PKCE S256 code_verifier column
    oauth_state_cols = {row[1] for row in conn.execute("PRAGMA table_info(oauth_states)").fetchall()}
    if "code_verifier" not in oauth_state_cols:
        conn.execute("ALTER TABLE oauth_states ADD COLUMN code_verifier TEXT NOT NULL DEFAULT ''")

    # Seed only the active flagship model as enabled on a fresh DB;
    # never overwrite an operator's existing toggle across restarts.
    conn.execute(
        "INSERT OR IGNORE INTO model_activations (model_id, enabled, updated_utc, updated_by_user_id, updated_by_email, note) "
        "VALUES ('symon-27b', 1, ?, NULL, 'seed:default', 'Active Symon 27B flagship seeded enabled')",
        (now,),
    )

    # Seed defaults ONLY for missing keys: never overwrite an operator's
    # existing production value just because the module was re-loaded.
    for skey, sdefault in SETTING_DEFAULTS.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value, updated_utc, updated_by_user_id, updated_by_email) "
            "VALUES (?, ?, ?, NULL, 'seed:default')",
            (skey, sdefault, now),
        )

    # Seed initial allowlisted owner/admin accounts (NO default passwords!)
    for email, role in INITIAL_USERS:
        conn.execute(
            """
            INSERT OR IGNORE INTO users (email, role, active, password_hash, created_utc)
            VALUES (?, ?, 1, NULL, ?)
            """,
            (email, role, now),
        )

    # Seed initial core stack routes
    for slug, name, target_url, is_public, desc in INITIAL_ROUTES:
        conn.execute(
            """
            INSERT OR IGNORE INTO routes (slug, name, target_url, is_public, description, created_utc)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (slug, name, target_url, is_public, desc, now),
        )

    # Grant initial seeded owner/admin accounts the traditional site defaults.
    for email, _ in INITIAL_USERS:
        u = conn.execute("SELECT id, role FROM users WHERE email = ?", (email,)).fetchone()
        if not u:
            continue
        if u["role"] in ("admin", "owner"):
            grant_admin_defaults(conn, u["id"])

    conn.commit()
