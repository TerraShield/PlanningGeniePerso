-- Migration 0002 : lieux autorisés et exclusions de restauration collective.
-- La colonne positions_administratives.emplacement est ajoutée conditionnellement
-- par SQL/migrate.py afin de prendre en charge les bases existantes et les bases neuves.

CREATE TABLE IF NOT EXISTS lieux_autorises (
    id_lieu INTEGER PRIMARY KEY AUTOINCREMENT,
    libelle TEXT NOT NULL UNIQUE CHECK (length(trim(libelle)) > 0),
    actif INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_lieux_autorises_actif
    ON lieux_autorises(actif);

CREATE TABLE IF NOT EXISTS repas_exclusions (
    id_exclusion INTEGER PRIMARY KEY AUTOINCREMENT,
    id_agent INTEGER NOT NULL,
    date_jour TEXT NOT NULL CHECK (date(date_jour) IS NOT NULL),
    motif TEXT CHECK (motif IS NULL OR length(motif) <= 250),
    date_maj TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (id_agent, date_jour),
    FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_repas_exclusions_date
    ON repas_exclusions(date_jour, id_agent);
