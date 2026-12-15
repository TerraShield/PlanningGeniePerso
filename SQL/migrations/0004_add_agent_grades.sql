INSERT OR IGNORE INTO grades (code_grade, libelle, categorie, ordre_hierarchique) VALUES
    ('SAP', 'Sapeur', 'MDR', 10), ('CPL', 'Caporal', 'MDR', 20),
    ('CCH', 'Caporal-chef', 'MDR', 30), ('SGT', 'Sergent', 'SOUS_OFFICIER', 40),
    ('SCH', 'Sergent-chef', 'SOUS_OFFICIER', 50), ('ADJ', 'Adjudant', 'SOUS_OFFICIER', 60),
    ('ADC', 'Adjudant-chef', 'SOUS_OFFICIER', 70), ('MAJ', 'Major', 'SOUS_OFFICIER', 80),
    ('ASP', 'Aspirant', 'OFFICIER', 90), ('SLT', 'Sous-lieutenant', 'OFFICIER', 100),
    ('LTN', 'Lieutenant', 'OFFICIER', 110), ('CNE', 'Capitaine', 'OFFICIER', 120),
    ('CDT', 'Commandant', 'OFFICIER', 130), ('LCL', 'Lieutenant-colonel', 'OFFICIER', 140),
    ('COL', 'Colonel', 'OFFICIER', 150), ('GBR', 'Général de brigade', 'OFFICIER', 160),
    ('CIVIL', 'Personnel civil', 'CIVIL', 0);

CREATE INDEX IF NOT EXISTS idx_agents_grade ON agents(id_grade);

INSERT OR IGNORE INTO types_positions (
    code_type, libelle, categorie, couleur_hex, compte_rationnaire, necessite_validation, actif
) VALUES
    ('PRESENT', 'Présent au poste', 'PRESENCE', '#15803d', 1, 0, 1),
    ('MISSION', 'Mission extérieure', 'ACTIVITE_EXT', '#0369a1', 0, 0, 1),
    ('STAGE', 'Stage', 'ACTIVITE_EXT', '#7e22ce', 0, 0, 1),
    ('CONGE', 'Congé', 'AUTRE', '#d97706', 0, 1, 1),
    ('ABSENCE', 'Absence', 'AUTRE', '#dc2626', 0, 1, 1),
    ('ABS_EXCEP', 'Absence exceptionnelle', 'ABSENCE_EXCEPTIONNELLE', '#e1000f', 0, 1, 1);
