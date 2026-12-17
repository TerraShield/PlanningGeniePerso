CREATE TABLE IF NOT EXISTS system_mail_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    smtp_host TEXT NOT NULL DEFAULT '',
    smtp_port INTEGER NOT NULL DEFAULT 25 CHECK (smtp_port BETWEEN 1 AND 65535),
    smtp_security TEXT NOT NULL DEFAULT 'none' CHECK (smtp_security IN ('starttls', 'ssl', 'none')),
    sender_address TEXT NOT NULL DEFAULT '',
    auth_enabled INTEGER NOT NULL DEFAULT 0 CHECK (auth_enabled IN (0, 1)),
    smtp_username TEXT NOT NULL DEFAULT '',
    smtp_password_encrypted TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by INTEGER,
    FOREIGN KEY (updated_by) REFERENCES agents(id_agent) ON DELETE SET NULL
);
