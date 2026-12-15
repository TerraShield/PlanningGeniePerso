PRAGMA foreign_keys = ON;

-- 1. GESTION DES RÔLES, GRADES ET SERVICES
CREATE TABLE IF NOT EXISTS roles (
    id_role INTEGER PRIMARY KEY AUTOINCREMENT,
    code_role TEXT NOT NULL UNIQUE, -- 'AGENT', 'MANAGER', 'SECRETARIAT', 'ADMIN'
    libelle TEXT NOT NULL,
    peut_valider BOOLEAN DEFAULT 0,
    vue_globale BOOLEAN DEFAULT 0,
    acces_admin BOOLEAN DEFAULT 0
);

CREATE TABLE IF NOT EXISTS grades (
    id_grade INTEGER PRIMARY KEY AUTOINCREMENT,
    code_grade TEXT NOT NULL UNIQUE,
    libelle TEXT NOT NULL,
    categorie TEXT NOT NULL, -- 'MDR', 'SOUS_OFFICIER', 'OFFICIER', 'CIVIL'
    ordre_hierarchique INTEGER NOT NULL DEFAULT 0
);

INSERT OR IGNORE INTO grades (code_grade, libelle, categorie, ordre_hierarchique) VALUES
    -- Militaires du rang
    ('SAP', 'Sapeur', 'MDR', 10),
    ('CPL', 'Caporal', 'MDR', 20),
    ('CCH', 'Caporal-chef', 'MDR', 30),

    -- Sous-officiers
    ('SGT', 'Sergent', 'SOUS_OFFICIER', 40),
    ('SCH', 'Sergent-chef', 'SOUS_OFFICIER', 50),
    ('ADJ', 'Adjudant', 'SOUS_OFFICIER', 60),
    ('ADC', 'Adjudant-chef', 'SOUS_OFFICIER', 70),
    ('MAJ', 'Major', 'SOUS_OFFICIER', 80),

    -- Officiers
    ('ASP', 'Aspirant', 'OFFICIER', 90),
    ('SLT', 'Sous-lieutenant', 'OFFICIER', 100),
    ('LTN', 'Lieutenant', 'OFFICIER', 110),
    ('CNE', 'Capitaine', 'OFFICIER', 120),
    ('CDT', 'Commandant', 'OFFICIER', 130),
    ('LCL', 'Lieutenant-colonel', 'OFFICIER', 140),
    ('COL', 'Colonel', 'OFFICIER', 150),
    ('GBR', 'Général de brigade', 'OFFICIER', 160),

    -- Personnel civil (hors hiérarchie militaire)
    ('CIVIL', 'Personnel civil', 'CIVIL', 0);


CREATE TABLE IF NOT EXISTS services (
    id_service INTEGER PRIMARY KEY AUTOINCREMENT,
    nom_service TEXT NOT NULL UNIQUE,
    code_section TEXT,
    id_service_parent INTEGER,
    FOREIGN KEY (id_service_parent) REFERENCES services(id_service) ON DELETE SET NULL
);

-- 2. GESTION DES AGENTS & HIÉRARCHIE (Import manuel annuel des effectifs, sans SI)
CREATE TABLE IF NOT EXISTS agents (
    id_agent INTEGER PRIMARY KEY AUTOINCREMENT,
    matricule TEXT UNIQUE,
    login_windows TEXT NOT NULL UNIQUE, -- Identification session Windows
    nom TEXT NOT NULL,
    prenom TEXT NOT NULL,
    email TEXT, -- Notifications Outlook
    id_grade INTEGER,
    id_role INTEGER NOT NULL,
    id_service INTEGER,
    id_responsable_n1 INTEGER, -- Pointe vers le N+1 (le N+2 est le N+1 du N+1)
    actif BOOLEAN DEFAULT 1,
    date_import DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_grade) REFERENCES grades(id_grade) ON DELETE SET NULL,
    FOREIGN KEY (id_role) REFERENCES roles(id_role),
    FOREIGN KEY (id_service) REFERENCES services(id_service) ON DELETE SET NULL,
    FOREIGN KEY (id_responsable_n1) REFERENCES agents(id_agent) ON DELETE SET NULL
);

-- 3. GESTION DES SUPPLÉANCES (Délégation de droits en cas d'absence du N+1)
CREATE TABLE IF NOT EXISTS suppleances (
    id_suppleance INTEGER PRIMARY KEY AUTOINCREMENT,
    id_titulaire INTEGER NOT NULL, -- Responsable qui s'absente
    id_suppleant INTEGER NOT NULL, -- Personne qui récupère les droits
    date_debut DATE NOT NULL,
    date_fin DATE NOT NULL,
    deleguer_validation BOOLEAN DEFAULT 1,
    deleguer_planning BOOLEAN DEFAULT 1,
    actif BOOLEAN DEFAULT 1,
    FOREIGN KEY (id_titulaire) REFERENCES agents(id_agent) ON DELETE CASCADE,
    FOREIGN KEY (id_suppleant) REFERENCES agents(id_agent) ON DELETE CASCADE,
    CHECK (date_fin >= date_debut)
);

-- 4. WORKFLOWS GÉNÉRIQUES ET PARAMÉTRABLES
CREATE TABLE IF NOT EXISTS workflows (
    id_workflow INTEGER PRIMARY KEY AUTOINCREMENT,
    nom_workflow TEXT NOT NULL, -- Ex: 'Circuit Standard N+1 -> N+2'
    description TEXT,
    actif BOOLEAN DEFAULT 1
);

CREATE TABLE IF NOT EXISTS workflow_etapes (
    id_etape INTEGER PRIMARY KEY AUTOINCREMENT,
    id_workflow INTEGER NOT NULL,
    ordre_etape INTEGER NOT NULL, -- 1 (N+1), 2 (N+2), etc.
    type_valideur TEXT NOT NULL, -- 'N+1', 'N+2', 'ROLE_SPECIFIQUE'
    id_role_cible INTEGER, -- Utilisé si type_valideur = 'ROLE_SPECIFIQUE' (ex: Secrétariat)
    FOREIGN KEY (id_workflow) REFERENCES workflows(id_workflow) ON DELETE CASCADE,
    FOREIGN KEY (id_role_cible) REFERENCES roles(id_role),
    UNIQUE (id_workflow, ordre_etape)
);

-- 5. TYPES DE POSITIONS / MISSIONS & RÈGLES DE RESTAURATION COLLECTIVE
CREATE TABLE IF NOT EXISTS types_positions (
    id_type_position INTEGER PRIMARY KEY AUTOINCREMENT,
    code_type TEXT NOT NULL UNIQUE, -- 'MISSION', 'STAGE', 'CONGE', 'ABSENCE', 'ABS_EXCEP', 'PRESENT'
    libelle TEXT NOT NULL,
    categorie TEXT NOT NULL, -- 'PRESENCE', 'ABSENCE_EXCEPTIONNELLE', 'ACTIVITE_EXT', 'AUTRE'
    couleur_hex TEXT DEFAULT '#000091', -- Code couleur pour l'affichage du planning
    compte_rationnaire BOOLEAN NOT NULL DEFAULT 0, -- 1 = compte pour le repas du midi, 0 = exclu
    necessite_validation BOOLEAN NOT NULL DEFAULT 0, -- 1 = déclenche le workflow
    id_workflow_defaut INTEGER,
    actif BOOLEAN DEFAULT 1,
    FOREIGN KEY (id_workflow_defaut) REFERENCES workflows(id_workflow) ON DELETE SET NULL
);

INSERT OR IGNORE INTO types_positions (
    code_type, libelle, categorie, couleur_hex, compte_rationnaire, necessite_validation, id_workflow_defaut, actif
) VALUES
    ('PRESENT', 'Présent au poste', 'PRESENCE', '#15803d', 1, 0, NULL, 1),
    ('MISSION', 'Mission extérieure', 'ACTIVITE_EXT', '#0369a1', 0, 0, NULL, 1),
    ('STAGE', 'Stage', 'ACTIVITE_EXT', '#7e22ce', 0, 0, NULL, 1),
    ('CONGE', 'Congé', 'AUTRE', '#d97706', 0, 1, NULL, 1),
    ('ABSENCE', 'Absence', 'AUTRE', '#dc2626', 0, 1, NULL, 1),
    ('ABS_EXCEP', 'Absence exceptionnelle', 'ABSENCE_EXCEPTIONNELLE', '#e1000f', 0, 1, NULL, 1);

-- Préférences personnelles des couleurs de planning (surcharge des couleurs par défaut)
CREATE TABLE IF NOT EXISTS preferences_couleurs_agent (
    id_agent INTEGER NOT NULL,
    id_type_position INTEGER NOT NULL,
    couleur_hex TEXT NOT NULL,
    PRIMARY KEY (id_agent, id_type_position),
    FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE,
    FOREIGN KEY (id_type_position) REFERENCES types_positions(id_type_position) ON DELETE CASCADE
);

-- 6. POSITIONS ADMINISTRATIVES, MISSIONS & DEMANDES
CREATE TABLE IF NOT EXISTS positions_administratives (
    id_position INTEGER PRIMARY KEY AUTOINCREMENT,
    id_agent INTEGER NOT NULL,
    id_type_position INTEGER NOT NULL,
    date_debut DATE NOT NULL,
    demi_journee_debut TEXT DEFAULT 'MATIN', -- 'MATIN' ou 'APRES_MIDI'
    date_fin DATE NOT NULL,
    demi_journee_fin TEXT DEFAULT 'APRES_MIDI',
    motif TEXT,
    emplacement TEXT,
    statut_global TEXT NOT NULL DEFAULT 'VALIDE', -- 'EN_ATTENTE', 'VALIDE', 'REFUSE', 'ANNULE', 'A_REVOIR'
    etape_courante INTEGER DEFAULT 1, -- Niveau actuel dans le workflow si EN_ATTENTE
    saisi_par INTEGER NOT NULL, -- Permet de savoir si un N+1 ou Admin a modifié le planning
    date_saisie DATETIME DEFAULT CURRENT_TIMESTAMP,
    date_derniere_modif DATETIME DEFAULT CURRENT_TIMESTAMP,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE,
    FOREIGN KEY (id_type_position) REFERENCES types_positions(id_type_position),
    FOREIGN KEY (saisi_par) REFERENCES agents(id_agent),
    CHECK (date_fin >= date_debut)
);

-- 7. SUIVI DES ÉTAPES DE VALIDATION (Traçabilité N+1 / N+2 & Notifications Outlook)
CREATE TABLE IF NOT EXISTS validations_suivi (
    id_validation INTEGER PRIMARY KEY AUTOINCREMENT,
    id_position INTEGER NOT NULL,
    ordre_etape INTEGER NOT NULL, -- 1 pour N+1, 2 pour N+2
    id_valideur_attendu INTEGER NOT NULL,
    id_valideur_effectif INTEGER, -- Renseigné quand traité (peut être un suppléant)
    statut_etape TEXT NOT NULL DEFAULT 'EN_ATTENTE', -- 'EN_ATTENTE', 'VALIDE', 'REFUSE', 'A_REVOIR'
    commentaire TEXT,
    date_decision DATETIME,
    notif_outlook_envoyee BOOLEAN DEFAULT 0,
    FOREIGN KEY (id_position) REFERENCES positions_administratives(id_position) ON DELETE CASCADE,
    FOREIGN KEY (id_valideur_attendu) REFERENCES agents(id_agent),
    FOREIGN KEY (id_valideur_effectif) REFERENCES agents(id_agent)
);

-- 8. DÉTECTION AUTOMATIQUE D'ANOMALIES (Saisies, plannings & imports Excel)
CREATE TABLE IF NOT EXISTS anomalies (
    id_anomalie INTEGER PRIMARY KEY AUTOINCREMENT,
    id_agent INTEGER NOT NULL,
    id_position_1 INTEGER,
    id_position_2 INTEGER,
    type_anomalie TEXT NOT NULL, -- 'CHEVAUCHEMENT', 'PLAFOND_DEPASSE', 'QUOTA_SERVICE_DEPASSE', 'ANOMALIE_IMPORT'
    description TEXT NOT NULL,
    date_detection DATETIME DEFAULT CURRENT_TIMESTAMP,
    statut_resolution TEXT DEFAULT 'A_VERIFIER', -- 'A_VERIFIER', 'CORRIGE', 'IGNORE'
    FOREIGN KEY (id_agent) REFERENCES agents(id_agent) ON DELETE CASCADE,
    FOREIGN KEY (id_position_1) REFERENCES positions_administratives(id_position) ON DELETE SET NULL,
    FOREIGN KEY (id_position_2) REFERENCES positions_administratives(id_position) ON DELETE SET NULL
);

-- 9. PARAMÉTRAGE DES CONTRAINTES, CHEMINS D'ÉCHANGE ET RÈGLES MÉTIER
CREATE TABLE IF NOT EXISTS parametres_application (
    cle_parametre TEXT PRIMARY KEY,
    valeur_parametre TEXT NOT NULL,
    type_donnee TEXT NOT NULL, -- 'INT', 'BOOL', 'STRING', 'FLOAT'
    description TEXT
);

-- 10. HISTORISATION GLOBALE (Journal d'audit)
CREATE TABLE IF NOT EXISTS historique_audit (
    id_historique INTEGER PRIMARY KEY AUTOINCREMENT,
    date_action DATETIME DEFAULT CURRENT_TIMESTAMP,
    id_auteur INTEGER, -- L'utilisateur ayant fait l'action
    type_action TEXT NOT NULL, -- 'CREATION_DEMANDE', 'VALIDATION_N1', 'VALIDATION_N2', 'REFUS', 'A_REVOIR', 'MODIF_PLANNING', 'IMPORT_EFFECTIFS', 'IMPORT_XLSX', 'EXPORT_XLSX', 'NOTIF_OUTLOOK'
    cible_table TEXT NOT NULL,
    id_enregistrement_cible INTEGER,
    anciennes_valeurs TEXT, -- Stockable en JSON
    nouvelles_valeurs TEXT, -- Stockable en JSON
    details TEXT,
    FOREIGN KEY (id_auteur) REFERENCES agents(id_agent) ON DELETE SET NULL
);

-- INDEX POUR OPTIMISER LES REQUÊTES DE PLANNING ET DE CALCUL RATIONNAIRES
CREATE INDEX IF NOT EXISTS idx_agents_login ON agents(login_windows);
CREATE INDEX IF NOT EXISTS idx_agents_n1 ON agents(id_responsable_n1);
CREATE INDEX IF NOT EXISTS idx_agents_grade ON agents(id_grade);
CREATE INDEX IF NOT EXISTS idx_positions_dates ON positions_administratives(date_debut, date_fin, statut_global);
CREATE INDEX IF NOT EXISTS idx_positions_agent ON positions_administratives(id_agent);

-- 11. SESSIONS DE NAVIGATEUR ET VERROUS MÉTIER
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

-- 12. LIEUX AUTORISÉS ET EXCLUSIONS DE RESTAURATION COLLECTIVE
CREATE TABLE IF NOT EXISTS lieux_autorises (
    id_lieu INTEGER PRIMARY KEY AUTOINCREMENT,
    libelle TEXT NOT NULL UNIQUE CHECK (length(trim(libelle)) > 0),
    actif INTEGER NOT NULL DEFAULT 1 CHECK (actif IN (0, 1))
);

INSERT OR IGNORE INTO lieux_autorises (libelle, actif) VALUES
    ('Angers (49000)', 1),
    ('Tours (37000)', 1),
    ('Le Mans (72000)', 1),
    ('Nantes (44000)', 1),
    ('Saumur (49400)', 1);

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