# État des validations et recette

Dernière mise à jour : 16 décembre 2026

## Suite automatisée

La suite se trouve dans `tests/` et utilise `unittest` ainsi que des tests HTTP sur l'application construite avec `create_app()` et une base SQLite temporaire. Les tests de notification emploient une copie temporaire de la base fictive et un transport SMTP simulé.

Commande depuis la racine du dépôt :

```powershell
python -m unittest discover -s tests -v
```

Dernier résultat communiqué par l'utilisateur le 16 décembre 2026 : **171 tests exécutés, 171 réussis** (`python -m unittest discover -s tests -v`), résultat communiqué par l'utilisateur le 16 décembre 2026. Les tests incluent les exports/imports, les notifications, les droits Admin, les listes d'agents destinataires, les heures configurables, l'envoi de test simulé et la prévention des doublons planifiés. Dix tests couvrent les notifications et leur API Admin. Les scripts `admin-rationnaire.js`, `admin-app.js`, `admin-notifications.js`, `manager-app.js` et `manager-views.js` passent `node --check` ; l'utilisateur a également confirmé le contrôle syntaxique PowerShell du script d'enregistrement de la tâche.

## Périmètre couvert

- Authentification, contrat du fournisseur d'identité, sessions, expiration, révocation, cookies et CSRF.
- Origines autorisées et refus des mutations lorsque la configuration publique manque.
- Injection des dépendances et isolation de la base de test.
- Transactions et concurrence sur les positions administratives.
- Migrations et cohérence du schéma.
- Exclusions de repas / non-mangeant.
- Contrôle des droits Manager, périmètres d'équipe et suppléances.
- Effectif rationnaire Manager.
- Routes Admin et export/import CSV des agents.
- Imports/exports SPA CSV/XLSX et configuration Admin de la correspondance des grades.
- Imports/exports rationnaire CSV/XLSX, format du modèle, périmètres Admin/Manager et application atomique des exclusions.
- Imports Admin multi-fichiers pour agents CSV, SPA CSV/XLSX et rationnaire CSV/XLSX : validation croisée, rejet atomique, identification fichier/ligne et limites de taille ; exports CSV et XLSX rationnaire sur une semaine ; imports compatibles avec les anciens fichiers sur deux semaines.
- Préparation des pièces jointes e-mail rationnaire/SPA, sélection des agents destinataires, configuration horaire Admin et transport SMTP simulé ; aucun envoi réseau réel n'est tenté par les tests.
- Accès Admin uniquement aux réglages de notification, validation des agents avec e-mail, heures configurées, bouton d'essai par type et envoi planifié au plus une fois par date.
- Protection contre l'injection HTML dans le tableau de positions Agent.

La suite automatisée ne remplace pas un test d'authentification Windows réelle, un test de charge sur le serveur cible ou un exercice de restauration.

## Recette fonctionnelle déjà confirmée

Les vérifications manuelles rapportées sur l'environnement de développement couvrent notamment :

- connexion avec les profils de test disponibles ;
- affichage du dashboard Manager ;
- navigation hebdomadaire du planning d'équipe ;
- validation et refus d'une demande ;
- modification et suppression d'une position ;
- transfert de position entre agents ;
- opérations groupées ;
- affichage de l'effectif rationnaire ;
- fonctionnement de l'espace Admin.

La recette navigateur dédiée des parcours d'import/export SPA et rationnaire a été effectuée et confirmée par l'utilisateur le 16 décembre 2026 ; les contrats HTTP et les cycles d'import/export sont également couverts par les tests automatisés et le kit fictif `tests/fixtures/import_export_kit/`. La gestion des suppléances doit encore être vérifiée avec un véritable scénario de suppléant sur l'environnement de recette.

La génération des notifications et l'interface Admin sont couvertes par les tests et la recette navigateur. Le mode CLI `--dry-run` et les envois planifiés simulés ont été exécutés sur une copie de la base fictive, sans connexion SMTP. Aucun envoi réel ni enregistrement de tâche sur le serveur n'a été validé : le relais reste à fournir par l'équipe informatique. La nouvelle interface Admin de configuration des notifications a été vérifiée dans le navigateur et sa recette a été confirmée par l'utilisateur le 16 décembre 2026. Voir `docs/notifications.md`.

## Vérifications préproduction restantes

- Authentification Windows réelle depuis au moins deux postes.
- HTTPS, certificat, DNS, zone Intranet et règles pare-feu.
- Permissions du compte de service Windows et droits NTFS.
- Migration sur une copie récente de la base réelle, avec sauvegarde vérifiée.
- Sauvegarde planifiée puis restauration sur une autre cible.
- Test de charge HTTP avec des paramètres représentatifs.
- Si la base active doit résider sur SMB : campagne de concurrence multi-postes et de récupération sur le partage exact de production.
- Vérification du démarrage, de l'arrêt, du redémarrage et de la journalisation du service Windows.
- Installation sur une machine Windows propre pour valider le packaging autonome.

## Interprétation des résultats

Un test automatisé réussi prouve uniquement le comportement couvert par ses assertions et dans son environnement. Il ne valide pas à lui seul l'infrastructure, l'authentification intégrée Windows, la sécurité réseau, la durabilité du stockage ou la disponibilité en production.

## Audits et historique

Les revues d’architecture et audits de conservation réalisés pendant le refactoring sont consignés dans [`refactoring-plan.md`](refactoring-plan.md) et les décisions structurantes dans [`decisions.md`](decisions.md). Aucun rapport d’audit autonome supplémentaire n’est présent dans le dépôt. Les résultats `bench-results/` sont des mesures de benchmark, pas des audits, et ne font pas partie des documents publiés.


## Évolutions en cours — imports de masse et rationnaire CSV

Évolution intégrée dans la branche `feature/bulk-imports-weekly-rationnaire-csv` :
- un export CSV rationnaire sur une seule semaine (semaine suivante) ; l'export XLSX porte également sur une semaine ;
- la compatibilité de l'import CSV avec le nouveau format hebdomadaire et les anciens fichiers de deux semaines ;
- la sélection de plusieurs fichiers dans chacun des trois imports Admin (agents, SPA, rationnaire), avec une validation globale et une transaction unique ;
- un plafond de 20 fichiers et 50 Mo cumulés par import, sans dépasser les plafonds par fichier existants.

La suite locale a été exécutée par l'utilisateur : 171 tests réussis. La recette navigateur reste à confirmer si elle n'a pas déjà été effectuée.
