-- Populate the initial authorized places only when no place has been configured.
-- This mirrors the original Manager defaults without overwriting an existing list.
INSERT OR IGNORE INTO lieux_autorises (libelle, actif)
SELECT 'Angers (49000)', 1 WHERE NOT EXISTS (SELECT 1 FROM lieux_autorises)
UNION ALL
SELECT 'Tours (37000)', 1 WHERE NOT EXISTS (SELECT 1 FROM lieux_autorises)
UNION ALL
SELECT 'Le Mans (72000)', 1 WHERE NOT EXISTS (SELECT 1 FROM lieux_autorises)
UNION ALL
SELECT 'Nantes (44000)', 1 WHERE NOT EXISTS (SELECT 1 FROM lieux_autorises)
UNION ALL
SELECT 'Saumur (49400)', 1 WHERE NOT EXISTS (SELECT 1 FROM lieux_autorises);
