# Kit de test import / export PlanningGenie

Tous les agents, positions, services et comptes de la base fournie sont fictifs. L’application utilise une copie de travail séparée. Aucun import de ce kit ne modifie la base réelle du projet.

## Démarrer l’application

Depuis PowerShell :

```powershell
cd "<dossier contenant ce kit>"
powershell -ExecutionPolicy Bypass -File .\Start-TestApp.ps1 -Reset
```

Ouvre ensuite <http://127.0.0.1:8000>. Le bouton « Mode test local » donne accès à quatre profils prédéfinis :

- `admin_tartenson` : imports et exports Admin ;
- `p.martin` : exports SPA de son équipe ;
- `s.bernard` : Secrétariat ;
- `j.dupont` : Agent.

Arrête le serveur avec Ctrl+C. `-Reset` restaure la base de travail depuis `planninggenie-test-base.sqlite`; utilise-le quand tu veux recommencer proprement, serveur arrêté. Sans `-Reset`, les données déjà importées sont conservées. Pour choisir un autre port : `-Port 8010`.

## Fichiers d’entrée

- `agents-import-test.csv` : met à jour l’agent Anna MARCHAND avec ses champs facultatifs vides (valeurs existantes conservées) et ajoute `new.test` comme agent.
- `agents-import-test-invalid.csv` : service inconnu ; l’import doit être refusé sans création partielle.
- `spa-import-test.csv` et `spa-import-test.xlsx` : exemples valides avec congé, stage, mission et absence. Les lignes sont rapprochées des agents fictifs déjà présents.
- `spa-import-test-atomic.csv` et `spa-import-test-atomic.xlsx` : contiennent une première ligne valide puis un agent introuvable ; le fichier entier doit être refusé sans rien appliquer.
- `spa-import-test-grade-inconnu.xlsx` : grade `ZZZ` inconnu ; refus atomique attendu.
- `spa-import-test-colonne-non-geree.xlsx` : dates renseignées dans la colonne Maladie, non gérée par le mapping SPA ; refus attendu.
- `rationnaire-import-test.csv` et `rationnaire-import-test.xlsx` : désinscription des deux repas du lundi et réinscription du mardi pour MARCHAND, sur les deux semaines consécutives.
- `rationnaire-import-contradictoire.csv` et `rationnaire-import-contradictoire.xlsx` : Midi et Soir différents pour un même jour ; refus atomique attendu.
- `rationnaire-import-agent-inconnu.csv` : contient une ligne d'agent absent ; refus atomique attendu.

Les XLSX SPA sont bâtis à partir du modèle `templates/SPA.xlsx` de l’application : ils conservent sa structure, ses en-têtes et couleurs, avec des lignes fictives ajoutées.

## Parcours conseillés

1. Avec le profil Admin, importe `agents-import-test.csv` dans la gestion des agents. Vérifie que le compte `new.test` apparaît et que les champs vides d’Anna MARCHAND n’effacent pas ses informations déjà renseignées. L’importer une seconde fois ne doit pas créer un doublon.
2. Importe `spa-import-test.csv`, puis après réinitialisation importe `spa-import-test.xlsx`. Vérifie les périodes et lieux affichés, et que les noms/prénoms ont été rapprochés. Le résultat attendu pour chaque fichier valide sur la base de départ est 3 positions créées, 1 mise à jour et 4 agents traités. Le statut d’une position mise à jour est conservé.
3. Après un reset, importe à tour de rôle les fichiers atomiques, le fichier de grade inconnu et celui de colonne non gérée. Chaque import doit afficher une erreur ; aucune modification partielle ne doit rester.
4. Teste les exports CSV et XLSX SPA dans l’espace Admin. Dans l’espace Manager, vérifie que l’export ne contient que les agents de son équipe. Dans l’administration, exporte puis réimporte le CSV des agents pour contrôler le cycle export/import.
5. Dans le tableau de bord Manager, exporte le rationnaire en CSV puis en XLSX. L'export Manager doit contenir uniquement son équipe. Dans l'espace Admin, exporte les deux formats pour tous les agents actifs.
6. Dans l'espace Admin, importe `rationnaire-import-test.csv`, puis après un reset `rationnaire-import-test.xlsx`. Vérifie que les deux repas du lundi sont désactivés et que l'exclusion du mardi est retirée pour MARCHAND. Les cases vides doivent laisser les autres jours inchangés.
7. Après un reset, importe les fichiers contradictoires puis le fichier agent inconnu. Chaque fichier doit être refusé entièrement et ne laisser aucune modification partielle.

Les imports rationnaire modifient uniquement les exclusions de repas des agents actifs existants. Un jour avec `0` aux deux repas crée l'exclusion de journée ; `1` aux deux repas la retire ; deux cellules vides ne changent rien. Une paire Midi/Soir contradictoire est refusée. L'import est réservé à l'Admin. Les exemples de périodes sont recalculés pour les deux semaines à partir du lundi suivant en exécutant :

```powershell
python .\generate-rationnaire-fixtures.py
```

Le CSV rassemble les deux semaines avec une colonne `Semaine` au format `AAAA-Sxx`. Le XLSX conserve la structure du modèle et ses deux feuilles.

Dans le dépôt, ce dossier se trouve sous `tests/fixtures/import_export_kit`. Depuis PowerShell, place-toi dans ce dossier pour exécuter le lanceur.
