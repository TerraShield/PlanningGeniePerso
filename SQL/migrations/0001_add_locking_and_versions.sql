-- Migration 0001 : sessions navigateur, verrous métier et versionnement des positions.
-- La colonne version est ajoutée conditionnellement par migrate.py afin de prendre
-- en charge les bases existantes sans rendre ALTER TABLE non réexécutable.

CREATE TABLE IF NOT EXISTS auth_sessions (
    session_id_hash TEXT PRIMARY KEY NOT NULL CHECK (length(session_id_hash) = 64),
    id_agent INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE,
    UNIQUE (session_id_hash, id_agent)
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_agent
    ON auth_sessions(id_agent);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_expiration
    ON auth_sessions(expires_at);

CREATE TABLE IF NOT EXISTS active_edit_locks (
    id_lock INTEGER PRIMARY KEY AUTOINCREMENT,
    id_agent INTEGER NOT NULL UNIQUE,
    id_position INTEGER NOT NULL UNIQUE,
    session_id_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL,
    last_renewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE,
    FOREIGN KEY (id_position) REFERENCES positions_administratives(id_position) ON DELETE CASCADE,
    FOREIGN KEY (session_id_hash, id_agent)
        REFERENCES auth_sessions(session_id_hash, id_agent) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_active_edit_locks_expiration
    ON active_edit_locks(expires_at);
