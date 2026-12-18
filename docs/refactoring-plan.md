# Plan directeur de refactoring – maintenabilité

> **Document historique de suivi.** Ce plan conserve le journal des lots et des décisions de refactoring. Ses mentions de branche de travail, de résultats de tests et de tâches ouvertes reflètent leur état au moment de leur rédaction ; elles ne constituent pas le statut courant de `main`. Pour l'état actuel, consulter [l'architecture](architecture.md), [les décisions](decisions.md) et [les validations](validation.md).

Branche de travail : `refactor/architecture-maintainability`  
Branche de référence : `main`  
Périmètre : refactoring interne et intégration incrémentale des fonctionnalités explicitement convenues.

## 1. Objectifs et critères de réussite

- Réduire le couplage et la taille des modules, pas seulement déplacer des lignes.
- Une responsabilité principale par module ; dépendances explicites et orientées.
- Conserver strictement les contrats HTTP, règles métier, permissions, sessions, CSRF, transactions et comportements UI.
- Garder `create_app()` comme composition root et préserver l'injection par `application.state`.
- Chaque lot doit être petit, réversible, relisible et validé localement avant le suivant.
- Aucun merge vers `main` sans accord explicite.

## 2. Dimensions de pilotage

### A. Dimension architecture / couches

| Couche | Responsabilité cible | Interdits / garde-fous |
|---|---|---|
| `app.py` | Configuration, lifespan, middleware transversal, assemblage des routeurs | Pas de logique métier ni de SQL de domaine |
| `auth/` | Fournisseurs d'identité, sessions, sécurité HTTP, dépendances d'authentification | Ne dépend pas des routeurs métier |
| `routers/` | Contrats HTTP, validation d'entrée, traduction erreurs HTTP | Pas de calcul métier complexe |
| `services/` | Cas d'usage et règles métier | Pas de dépendance FastAPI / Request |
| `repositories/` | Requêtes et persistance par agrégat | Pas de logique HTTP |
| `db/` | Connexions, transactions et configuration SQLite | Pas de logique métier |
| `html/*/js/` | Présentation et orchestration UI par domaine | Pas de règles d'autorisation faisant autorité |
| `tests/` | Tests unitaires, contrats et intégration | Conserver les tests de sécurité et de concurrence |

### B. Dimension domaines fonctionnels

| Domaine | Modules cibles indicatifs | État / ordre |
|---|---|---|
| Authentification | `auth/http_security.py`, `auth/dependencies.py`, `routers/auth.py` | En cours, priorité 1 |
| Pages | `routers/pages.py` | Extrait |
| Agent – dashboard | `routers/agent_dashboard.py`, puis service/repository si justifié | Priorité 2 |
| Agent – positions | `routers/agent_positions.py`, services existants | Priorité 3 |
| Agent – repas / préférences | `routers/agent_meals.py`, `routers/agent_settings.py` | Priorité 4 |
| Manager – rationnaire | `services/manager_rationnaire.py` | Extrait |
| Manager – accès | `services/manager_access.py` | Existe, à préserver |
| Manager – planning / dashboard | routeurs et services séparés selon cas d'usage | Priorité 5 |
| Manager – suppléances | `routers/manager_delegations.py` | Existe, audit ultérieur |
| Admin – import | `services/admin_import.py` ou module dédié de parsing | Priorité 6 |
| Admin – gestion | routeurs spécialisés seulement si baisse réelle du couplage | Priorité 7 |
| Frontend Admin | modules JS par fonctionnalité | Priorité 8 |
| Frontend Agent / Manager | audit des modules existants, extraction sans duplication | Priorité 9 |

Les noms sont des cibles de travail, pas une obligation de créer un fichier par endpoint. Le découpage sera guidé par la cohésion et les dépendances observées.

### C. Dimension dépendances

Direction autorisée :

`app.py → routers → services → repositories → db`

L'authentification fournit des dépendances transversales aux routeurs. Les services ne doivent pas importer `app.py`, FastAPI, les routeurs ou les objets globaux. Les routeurs reçoivent leurs dépendances via `Depends` ou une factory explicite. Aucun singleton DB ou provider global ne sera introduit.

### D. Dimension contrats / non-régression

Pour chaque extraction, vérifier :
- chemins, méthodes, noms d'opérations et ordre des routeurs si pertinent ;
- codes HTTP, corps JSON, schémas Pydantic et messages d'erreur ;
- cookies (nom, flags, durée, path), création/révocation/expiration des sessions ;
- validation Origin, CSRF et exceptions de développement loopback ;
- autorisations Agent / Manager / Admin et périmètres d'équipe ;
- transactions `connect(immediate=True)`, audit, ordre lecture/écriture ;
- comportement des écrans, chargement des scripts et cache-busting.

Aucune modification de contrat ou correction métier opportuniste dans un commit d'extraction. Les anomalies préexistantes seront consignées et traitées dans un lot distinct avec tests dédiés.

### E. Dimension tests / qualité

| Niveau | Vérification obligatoire |
|---|---|
| Syntaxe | Compilation Python des modules touchés |
| Imports | Import des modules, absence de cycle |
| Unitaire | Tests du service/helper extrait |
| Contrat HTTP | Tests des endpoints touchés, statuts et payloads |
| Sécurité | Tests auth, CSRF, permissions et mode test concernés |
| Régression | Suite complète `python -m unittest discover -s tests -v` |
| Manuel | Recette ciblée si l'interface ou le parcours utilisateur change |

Référence historique des lots d'extraction : 103 tests OK. La suite a depuis progressé ; dernier résultat communiqué par l'utilisateur le 16 décembre 2026 : **164 tests OK**. Chaque nouveau lot reste soumis à une nouvelle exécution locale de la suite complète.

### F. Dimension Git / livraison

- Tous les changements sur `refactor/architecture-maintainability`.
- Un commit cohérent par lot ; pas de mélange extraction + évolution fonctionnelle.
- Après chaque commit, noter les fichiers, dépendances, tests demandés et résultat communiqué.
- Comparer périodiquement la branche à `main`.
- Ne pas supprimer de branche, merger, rebaser ou pousser vers `main` sans autorisation.

## 3. Inventaire et lots ordonnés

### Lot 0 – Cartographie et garde-fous
- [x] Relever les fichiers volumineux et responsabilités initiales.
- [x] Créer la branche depuis `main`.
- [x] Créer ce plan directeur.
- [ ] Cartographier les symboles importés directement par les tests et autres modules.
- [ ] Tenir un inventaire des routes et signatures avant/après extraction.

### Lot 1 – Service rationnaire Manager
- [x] Extraire le calcul vers `services/manager_rationnaire.py`.
- [x] Conserver la délégation depuis `routers/manager.py`.
- [x] Suite complète communiquée : 103 tests OK.

### Lot 2 – Décomposition de `app.py`
Ordre strict :
1. [x] Extraire les helpers de sécurité HTTP dans `auth/http_security.py`.
2. [x] Extraire les routes HTML dans `routers/pages.py`.
3. [x] Isoler les routes auth dans `routers/auth.py`, en gardant les dépendances de session injectées.
4. [x] Extraire les dépendances d'authentification dans `auth/dependencies.py`, en conservant les réexports historiques nécessaires.
5. [x] Extraire les endpoints Agent par cohésion : dashboard, positions, repas et préférences de couleurs.
6. [x] Réduire `app.py` à la composition, au middleware, à la configuration et au lifespan ; supprimer les imports et le routeur vides devenus inutiles.
7. [x] Relancer les 103 tests après chaque sous-lot ; les lots 2.6, 2.7 et 2.8 ont été confirmés OK par l'utilisateur.

### Lot 3 – Manager
1. [x] Cartographier les endpoints, modèles, dépendances, droits et tests.
2. [x] Extraire les lectures dashboard et lieux dans `routers/manager_dashboard.py`, en conservant la factory publique `build_manager_router()`.
3. [x] Extraire les décisions de validation dans `routers/manager_decisions.py` ; modèle `ManagerDecisionRequest` conservé via réexport depuis `routers/manager.py`.
4. [x] Extraire les mutations planning : `routers/manager_positions.py` et `routers/manager_bulk_planning.py`, modèles réexportés depuis `routers/manager.py`.
5. [x] Réduire `routers/manager.py` à la composition des routeurs et aux réexports de modèles ; conserver `manager_access.py`, l'audit et les transactions dans les routeurs spécialisés.
6. [x] Suite complète communiquée : 103 tests OK après les décisions et les positions ; 103 tests OK après la création groupée.

### Lot 4 – Admin
1. [x] Cartographier les endpoints et dépendances CSV.
2. [x] Extraire décodage, détection du séparateur, normalisation des en-têtes et validation des lignes dans `services/admin_csv.py`.
3. [x] Isoler l'application des lignes et l'écriture de l'audit dans `apply_agent_import()` ; la fonction reçoit la connexion déjà ouverte et ne valide/commit pas elle-même.
4. [x] Conserver dans le routeur la limite de 5 Mo, les réponses HTTP et la transaction `immediate=True` ; le service valide les références rôle/service/N+1 sans écrire pendant le staging.
5. [x] Suite complète communiquée : 103 tests OK après l'extraction transactionnelle et les extractions Admin suivantes. Les scénarios CSV ciblés (valide, invalide, volumineux, rollback) restent à compléter en recette dédiée.
6. [x] Extraire le read model du dashboard dans `services/admin_dashboard.py` ; le routeur conserve le contrôle d'accès et la connexion en lecture seule.
7. [x] Extraire les routes des lieux autorisés dans `routers/admin_places.py` et les modèles/helpers partagés dans `routers/admin_common.py` ; `routers/admin.py` compose le routeur et réexporte les symboles historiques.
8. [x] Extraire la modification du rôle d'un agent dans `routers/admin_agents.py` ; conserver le modèle `RoleUpdate` réexporté depuis `routers.admin` et la transaction/audit.
9. [x] Extraire le forçage de position dans `routers/admin_positions.py` ; conserver le modèle `ForcePosition` réexporté depuis `routers.admin` et la transaction/audit.
10. [x] Suite complète communiquée : 103 tests OK après l'extraction du forçage de position.

### Lot 5 – Frontend

**État au 15 décembre 2026 :** lots 5.1 à 5.9 (API HTTP, préférences/navigation, utilisateurs/rôles, positions, historique/audit, lieux, chargement des données, import CSV, bootstrap) extraits ; initialisateurs Admin raccordés et revue statique effectuée. L'audit Agent/Manager confirme les modules dédiés déjà en place, les parcours de suppléance et planning distincts, et cache-busting actualisé pour le retour M4. Recette navigateur M4 confirmée par l'utilisateur. L'anomalie préexistante `DEFAULT_ADMIN_TILES` non déclarée a été corrigée en définissant les cinq sections réelles de `admin.html` dans `admin-preferences.js`.
1. [x] Cartographier les fonctions, états, événements et appels API d'`admin-app.js` (1 125 lignes avant extraction ; script chargé comme module ES ; sections : préférences/navigation, utilisateurs/rôles, positions, audit, lieux, KPI/chargement, import CSV).
2. [x] Extraire les helpers HTTP dans `html/admin/js/admin-api.js` ; `admin-app.js` les importe comme module ES, sans changement des appels ni des options fetch.
3. [x] Extraire préférences/navigation dans `html/admin/js/admin-preferences.js`, avec injection explicite de l'état et des helpers UI.
4. [x] Extraire les utilisateurs et rôles dans `html/admin/js/admin-users.js` : filtre par section, pagination, tableau, ouverture et sauvegarde du modal de rôle ; appels API et rechargement injectés. Pagination à 10 lignes, conformément au contrat HTML.
5. [x] Extraire le formulaire de forçage de position et le remplissage des listes dans `html/admin/js/admin-positions.js`, en conservant endpoint, payload, feedback et rechargement.
6. [x] Extraire l'affichage combiné des demandes d'absence et de l'audit ainsi que son filtre dans `html/admin/js/admin-audit.js`, sans modifier le tableau HTML.
7. [x] Extraire le rendu et les actions CRUD des lieux autorisés dans `html/admin/js/admin-places.js`, en conservant les endpoints, payloads, retours et rechargements.
8. [x] Extraire le chargement du dashboard Admin, la mise à jour de l'état, les KPI/rationnaire et la coordination du rendu dans `html/admin/js/admin-data.js` ; les modules UI reçoivent un callback de rechargement injecté.
9. [x] Extraire l'import CSV UI dans `html/admin/js/admin-csv-import.js`, avec injection des appels API et du rechargement.
10. [x] Finaliser le bootstrap Admin : initialisateurs des modules raccordés dans `admin-app.js` ; vérifier l'ordre et les dépendances.
11. [x] Vérifier ordre des scripts, imports, cache-busting et chemins ; incrémenter `manager-app.js` à `v=6` après changement du message de résultat.
12. [x] Auditer Agent et Manager sans recréer les modules déjà présents.
13. [ ] Faire une recette navigateur ciblée du flux groupé M4.

### Intégration des nouveautés de la branche Benjamin – Lot Agent A

- [x] Comparer les écrans et modules Agent de `Benjamin` avec la branche de refactoring ; aucune fusion de branche.
- [x] Rendre les champs date, heures et motif explicitement obligatoires dans le formulaire d'absence exceptionnelle.
- [x] Ajouter une validation JavaScript du motif, en complément de la validation HTML native.
- [x] Formater les dates en français dans les retours du formulaire et le tableau des demandes.
- [x] Filtrer le tableau « Mes demandes enregistrées » sur les absences exceptionnelles et afficher un état vide explicite.
- [x] Conserver le client API, les payloads, le endpoint de création, les règles de cumul de 2 h/jour et l'architecture de session existants.
- [ ] Suite complète de 103 tests et recette navigateur du formulaire/tableau à confirmer par l'utilisateur.

Fichiers modifiés : `html/agent/partials/tab-demandes.html`, `html/agent/js/agent-form.js`, `html/agent/js/agent-positions-table.js`, `html/agent/agent.html` (cache-busting).

Écart volontaire : les deux liens Manager de Benjamin ne sont pas repris dans ce lot ; notre point d'entrée calcule déjà le droit d'accès à partir de la session côté serveur. Les nouveautés du calendrier interactif seront traitées séparément après adaptation du backend.

### Lot 6 – Consolidation
- [x] Contrôle syntaxique des 61 fichiers Python et import de l'application ; vérification OpenAPI des routes Agent/Manager/Admin/Secrétariat.
- [x] Vérification des contrats couverts par la suite HTTP complète : statuts, permissions, sessions/CSRF, versions et journaux.
- [x] Suite complète : 126 tests OK. Recette visuelle non réalisée : IAB isolé du loopback ; l'inspection native du navigateur n'a pas rendu d'état exploitable.
- [x] Mise à jour du plan de refactoring ; aucune évolution de schéma pour le tableau Secrétariat.
- [ ] Préparer une PR ; aucune fusion automatique.

## 4. Journal des lots et état courant

| Lot | Branche / résultat | Validation |
|---|---|---|
| Rationnaire | `services/manager_rationnaire.py` | 103 tests OK communiqués |
| Pages | `routers/pages.py` | 103 tests OK communiqués |
| Sécurité HTTP | `auth/http_security.py` | 103 tests OK communiqués après correction de structure |
| Routes auth | `routers/auth.py` via `build_auth_router(...)` ; quatre endpoints déplacés, dépendances injectées depuis `create_app()` | 103 tests OK communiqués |
| Dépendances auth | `auth/dependencies.py` ; `app.py` réimporte les fonctions pour préserver les imports historiques des tests | 103 tests OK communiqués |
| Dashboard Agent | `routers/agent_dashboard.py` via `build_agent_dashboard_router()` ; endpoint déplacé sans réécriture SQL | 103 tests OK communiqués |
| Création positions Agent | `routers/agent_positions.py` ; modèle réexporté depuis `app.py` | 103 tests OK communiqués |
| Repas Agent | `routers/agent_meals.py` ; lecture et déclaration/retrait non-mangeant, modèle réexporté | 103 tests OK communiqués |
| Préférences Agent | `routers/agent_preferences.py` ; PATCH/DELETE couleurs, modèle réexporté | 103 tests OK communiqués |
| Nettoyage composition root | `app.py` réduit à 225 lignes ; imports inutilisés et routeur vide supprimés | 103 tests OK communiqués |
| Manager – lectures | `routers/manager_dashboard.py` ; dashboard + lieux extraits, `build_manager_router()` conserve l'assemblage public | 103 tests OK communiqués |
| Manager – décisions | `routers/manager_decisions.py` ; endpoint de validation/refus extrait, modèle réexporté depuis `routers/manager.py`, transaction `immediate=True` et audit conservés | 103 tests OK communiqués |
| Manager – positions | `routers/manager_positions.py` ; modification et suppression extraites, modèle réexporté depuis `routers/manager.py`, périmètre, permissions, version et audit conservés | 103 tests OK communiqués |
| Manager – création groupée | `routers/manager_bulk_planning.py` ; création groupée extraite, modèle réexporté depuis `routers/manager.py`, transaction, permissions, périmètre, conflits et audit conservés | 103 tests OK communiqués |
| Manager – création groupée M4 | Les positions actives chevauchantes sont annulées logiquement ; lignes et audits de validation conservés, étapes en attente passées à `A_REVOIR`, nouvelles positions créées et décompte affiché à l'écran | 19 tests Manager ciblés OK ; 120 tests complets OK ; IAB isolé du serveur loopback |
| Secrétariat Benjamin | Dashboard lecture seule dans `services/secretariat_dashboard.py` + `routers/secretariat_dashboard.py`, page `/secretariat`, sécurité session/rôle, absence de `as_login` et de colonne `intitule` | 6 tests HTTP ciblés OK ; 126 tests complets OK |
| Manager – composition | `routers/manager.py` réduit à l'assemblage des routeurs et aux réexports des modèles publics | 103 tests OK communiqués |
| Admin – CSV (extraction 4.1) | `services/admin_csv.py` ; parsing, normalisation et validation des lignes extraits | 103 tests OK communiqués |
| Admin – import transactionnel (extraction 4.2) | `services/admin_csv.py::apply_agent_import` ; écritures agents et audit dans la transaction fournie ; le routeur garde HTTP et `connect(immediate=True)` | 103 tests OK communiqués avant lot dashboard |
| Admin – dashboard (extraction 4.3) | `services/admin_dashboard.py` ; lectures et calcul KPI extraits ; routeur conserve contrôle Admin et connexion | 103 tests OK communiqués (deux exécutions) |
| Admin – lieux autorisés (extraction 4.4) | `routers/admin_places.py` ; modèles et helpers communs dans `routers/admin_common.py` ; routeur Admin compose le sous-routeur et conserve les réexports | 103 tests OK communiqués |
| Admin – gestion des rôles (extraction 4.5) | `routers/admin_agents.py` ; route `PATCH /api/admin/agents/{id_agent}/role` extraite ; modèle `RoleUpdate` conservé dans `routers.admin` | 103 tests OK communiqués |
| Admin – forçage de position (extraction 4.6) | `routers/admin_positions.py` ; route `POST /api/admin/positions/force` extraite ; modèle `ForcePosition` conservé dans `routers.admin` | 103 tests OK communiqués |

### Anomalies préexistantes observées

- `PositionCreateRequest` contient deux déclarations successives de `code_type` dans `main` comme dans la branche de refactoring. Python/Pydantic retient la dernière déclaration ; ne pas corriger dans un lot d'extraction. Créer un changement séparé si l'intention métier est clarifiée.
- Une précédente tentative d'extraction a provoqué une indentation invalide dans `app.py`. Elle a été corrigée et la suite de 103 tests est repassée au vert. Pour éviter une répétition, toute extraction de route sera réalisée en un sous-lot limité avec contrôle des blocs complets.

## 5. Protocole de chaque extraction

Avant : lire le fichier entier, relever les symboles importés, endpoints, dépendances et tests concernés.  
Pendant : déplacer sans réécrire, conserver les noms publics nécessaires, ne pas introduire de logique nouvelle.  
Après : vérifier syntaxe/imports, comparer les routes et exécuter les tests ciblés puis la suite complète.  
Clôture : documenter le commit et attendre le résultat local avant le lot suivant.



### Intégration des nouveautés de la branche Benjamin – Lot Agent B

**Correction métier – modification autonome par l'agent (15 décembre 2026).**

La modification d'une position existante par son agent titulaire est une opération directe, sans nouveau circuit de validation, indépendamment du type de position. Elle conserve le statut et l'étape courants, ne modifie pas les lignes de suivi de validation et ne crée aucune nouvelle étape. Les décisions déjà enregistrées restent intactes. L'annulation reste logique et invalide uniquement les étapes encore en attente, afin qu'aucune validation ne continue sur une position annulée.

**Étape B1 – service métier et repository : implémentée.**

- [x] Ajouter la lecture d'une position appartenant à un agent avec les données du type associé.
- [x] Ajouter la mise à jour optimiste par `version`, sans exposer de modification d'identité Agent.
- [x] Ajouter l'annulation logique (`ANNULE`) sans suppression physique.
- [x] Lors d'une modification par son titulaire, conserver le statut et l'étape courants, conserver intégralement l'historique de validation et ne créer aucune nouvelle étape.
- [x] Ajouter l'audit des modifications et annulations.
- [x] Ajouter des tests de service : modification immédiate d'une position validée sans relancer le workflow, annulation logique et rejet d'une version obsolète.
- [x] Tests locaux confirmés par l'utilisateur : 106 tests OK avant l'ajout des endpoints HTTP.

Fichiers concernés : `repositories/position_repository.py`, `services/position_service.py`, `tests/test_position_transactions.py`.

**Périmètre non encore réalisé :** endpoints HTTP Agent, adaptation du calendrier JavaScript/HTML, notifications et recette navigateur. Aucun changement de schéma SQL.


**Étape B2 – endpoints HTTP Agent : implémentée, tests locaux à confirmer.**

- [x] Ajouter `PATCH /api/agent/planning/position/{id_position}` avec version obligatoire et validation du payload.
- [x] Ajouter `DELETE /api/agent/planning/position/{id_position}?version=...` pour l'annulation logique.
- [x] Utiliser exclusivement l'agent issu de la session serveur ; aucune identité transmise par le navigateur.
- [x] Exécuter les mutations dans `connect(immediate=True)` et laisser le middleware existant appliquer Origin/CSRF.
- [x] Retourner 404 si la position n'appartient pas à l'agent, 400 pour les règles métier et 409 en cas de concurrence.
- [x] Exposer `version` dans les données de planning Agent pour permettre le contrôle optimiste côté client.
- [x] Ajouter des tests HTTP couvrant modification, annulation, CSRF et propriété.
- [ ] Exécuter les tests ciblés puis la suite complète ; résultat à communiquer par l'utilisateur.

Fichiers concernés : `routers/agent_positions.py`, `routers/agent_dashboard.py`, `tests/test_agent_positions_http.py`.

**Périmètre non encore réalisé :** adaptation du calendrier JavaScript/HTML et recette navigateur. Le frontend ne doit pas encore appeler ces routes avant intégration du lot B3.


**Étape B3a – création autonome et client API du calendrier : implémentée, tests locaux à confirmer.**

- [x] Ajouter `POST /api/agent/planning/position` : création directe par l'agent titulaire, statut `VALIDE`, sans création d'étapes de validation.
- [x] Valider dates, demi-journées, motif, type actif et lieu autorisé côté serveur.
- [x] Conserver transaction immédiate, identité de session, CSRF, audit et détection des chevauchements.
- [x] Ajouter les méthodes API JavaScript de création, modification et annulation ; l'annulation transmet obligatoirement la version attendue.
- [x] Ajouter des tests HTTP vérifiant qu'une création autonome n'engendre aucune ligne dans `validations_suivi` et que les absences exceptionnelles restent dans le parcours « Mes demandes ».
- [ ] Adapter le calendrier interactif et sa synchronisation avec le dashboard.


**Étape B3b – calendrier interactif Agent : intégrée, recette locale à confirmer.**

- [x] Reprendre le calendrier interactif de Benjamin dans notre module, sans mécanisme d'identité côté client.
- [x] Permettre le clic sur une journée/demi-journée pour créer ou modifier une position.
- [x] Transmettre la version courante lors des modifications et annulations.
- [x] Actualiser le dashboard après chaque opération réussie.
- [x] Afficher les demi-journées, lieux, motifs, légendes et badges d'absences exceptionnelles.
- [x] Ne pas reprendre le champ `intitule` absent du modèle SQL ; le libellé du type reste l'intitulé affiché.
- [x] Le serveur reste seul responsable de la validation des types et lieux ; la durée calculée côté navigateur n'est pas transmise.
- [x] Les absences exceptionnelles ne peuvent pas être créées via le calendrier autonome ; elles restent soumises au parcours dédié « Mes demandes ».
- [ ] Vérifier manuellement création, modification, annulation et affichage dans les tuiles du tableau de bord.


### Intégration des nouveautés Manager de la branche Benjamin – Lot M1

**KPI « Agents présents aujourd'hui » : implémenté et recette visuelle confirmée par l'utilisateur.**

- [x] Ajouter au dashboard Manager le nombre d'agents présents à la date du serveur, limité à l'équipe du titulaire effectif (y compris en cas de suppléance).
- [x] Reprendre la règle de Benjamin : parmi les positions qui couvrent la date du jour, la dernière selon l'ordre `date_debut`, puis `id_position`, détermine la position retenue pour chaque agent.
- [x] Compter uniquement le type dont le `code_type` normalisé est `PRESENT`.
- [x] Exclure les positions refusées ou annulées ; ne jamais compter les agents hors du périmètre d'équipe.
- [x] Afficher le ratio `présents / effectif de l'équipe` dans la tuile KPI existante, sans perdre le total d'effectif.
- [x] Ajouter un test HTTP couvrant les types présents/absents, le remplacement par une position plus récente, les statuts refusé/annulé et le périmètre d'équipe.
- [x] Suite complète communiquée par l'utilisateur : 113 tests OK.
- [x] Vérification visuelle confirmée par l'utilisateur : ratio et carte corrects.

Fichiers concernés : `routers/manager_dashboard.py`, `html/manager/partials/kpis.html`, `html/manager/js/manager-views.js`, `tests/test_manager_rationnaire_http.py`.

### Intégration des nouveautés Manager – Lot M2

**Création depuis la grille et annulation avec conservation de l'historique : implémentées et validées.**

- [x] Un clic sur une case vide de la grille ouvre le formulaire de création pour l'agent et le jour sélectionnés.
- [x] La création Manager est limitée aux types `PRESENT`, `MISSION` et `STAGE`, comme l'outil groupé existant ; elle crée une position directement `VALIDE` et ne démarre pas un workflow de validation.
- [x] Le serveur vérifie le périmètre d'équipe, les dates, les conflits et les lieux autorisés dans une transaction `immediate=True`.
- [x] La suppression est remplacée par une annulation logique (`ANNULE`) ; la position et les décisions déjà traitées restent en base, les validations encore en attente passent à `A_REVOIR`.
- [x] Les modifications et annulations Manager utilisent la version affichée par la grille et répondent 409 si la version est obsolète.
- [x] L'identité Agent demeure tirée de la session serveur. La modification autonome d'une position par son agent titulaire, déjà intégrée dans le lot Agent B, est conservée.
- [x] Ajouter les tests HTTP de création, périmètre, annulation/historique et concurrence.
- [x] Suite complète exécutée dans le terminal du dépôt : 118 tests OK.
- [x] Recette navigateur confirmée par l'utilisateur : création depuis une case vide, modification et annulation avec historique conservé.

Fichiers concernés : `routers/manager_positions.py`, `html/manager/js/manager-app.js`, `html/manager/js/manager-views.js`, `html/manager/partials/modals.html`, `html/manager/partials/planning.html`, `tests/test_manager_authorization_http.py`.

### Lot M3 — audit des suppléances

**Audit de conservation terminé ; comportement existant conservé.**

- [x] Confirmer que les droits validation/planning sont séparés et contrôlés côté serveur.
- [x] Confirmer que les suppléances actives incompatibles se chevauchant sont refusées dans une transaction immédiate.
- [x] Confirmer que la clôture met `actif = 0`, conserve la ligne et écrit l'audit.
- [x] Ajouter des tests HTTP couvrant la clôture, la conservation de la ligne et des deux événements d'audit, le refus d'une double clôture et le refus de clôture par un suppléant.
- [x] Tests ciblés : 8 OK ; suite complète : 119 OK.

Fichiers concernés : `tests/test_manager_delegations_http.py`, `docs/refactoring-plan.md`.

### Lot CSV, SPA et effectif rationnaire — terminé

**Plan de travail :**

1. [x] Examiner les classeurs SPA et effectif rationnaire, leurs onglets, cellules surlignées, formules et consignes.
2. [x] Cartographier les contrôles d'import/export actuels et leurs autorisations.
3. [x] Raccorder l'export CSV des agents au même contrat que l'import existant, avec accès Admin et test d'aller-retour.
4. [x] Confirmer le contrat SPA : rapprochement exact nom/prénom, import atomique Admin, positions VALIDÉES/EN_ATTENTE non terminées, sans création ni désactivation d'agents.
5. [x] Implémenter les imports/exports CSV et XLSX du rationnaire selon les règles confirmées, avec tests.
6. [x] Exécuter les tests ciblés puis la suite complète après le lot rationnaire ; documenter les limites et le résultat.

**Constats vérifiés :**

- L'import CSV des agents existe et exige `login_windows`, `nom` et `prenom` ; le grade est optionnel. Le bouton d'export Admin était sans gestionnaire et son libellé indiquait à tort « Plannings ».
- Le CSV agents exporté reprend désormais les champs importables et permet un aller-retour testé.
- Décisions utilisateur : CSV et XLSX sont requis pour SPA et rationnaire ; les sorties XLSX conservent la mise en forme des modèles fournis. Le rationnaire exporte une seule semaine à partir du lundi suivant et applique la règle repas actuelle aux 14 créneaux de cette semaine, avec une exclusion non-mangeant valable toute la journée.
- Décisions utilisateur : le SPA exporté par Admin inclut tous les agents actifs ; celui du Manager se limite à son équipe ; les réservistes non identifiables sont omis. Les catégories par grade doivent rester facilement modifiables. Les en-têtes jaunes utilisent `DGF-CDT G7` et le code section/service du périmètre, avec date/semaine calculées.
- Décision utilisateur : un champ CSV d'agent vide conserve la valeur existante ; une nouvelle ligne sans rôle crée un rôle AGENT, sans service ni responsable N+1.
- Le CSV agent applique maintenant ces valeurs par défaut/conservation ; un test couvre le rôle par défaut et la conservation des champs optionnels.
- Les deux fichiers fournis sont des classeurs `.xlsx`, pas des `.csv`. Le CSV ne peut conserver les couleurs jaunes, fusions, formules ni plusieurs onglets.
- Le modèle effectif rationnaire a les feuilles S44 et S45, les colonnes Midi/Soir sur sept jours, des lignes agents et des totaux par repas. Le calcul actuel ne fournit que des totaux individuels du lundi au vendredi à midi.
- Le SPA contient une liste militaire/civile et des colonnes de périodes d'absence. Ses consignes indiquent que seul le service RH modifie les catégories, grades et lignes. Il ne contient pas `login_windows`, le service applicatif ou le responsable N+1 requis pour créer un compte dans PlanningGénie.
- Les cellules jaunes visibles sont des zones d'en-tête (division/date/semaine/organisation pour l'effectif ; titre SPA et catégorie OFF pour le SPA). Les consignes sont du texte intégré aux cellules ; aucun commentaire de cellule n'est présent.
- Le cahier des charges confirme l'import des agents en CSV, l'export des plannings, le paramétrage Admin des règles de calcul rationnaire et la conservation de l'historique.

**SPA — implémenté, tests ciblés passants (13 tests).**

- [x] Ajouter les exports Admin tous agents actifs et Manager équipe directe en CSV et XLSX.
- [x] Ajouter un import Admin CSV/XLSX atomique : rapprochement nom/prénom actif exact (insensible à la casse/accents), refus si absent/ambigu, aucune création/désactivation d'agent.
- [x] Mettre à jour le grade et créer ou mettre à jour les positions CONGE, STAGE, MISSION, ABSENCE/ABS_EXCEP ; conserver le statut d'une position existante, créer une nouvelle position importée en VALIDE et écrire l'audit.
- [x] Exporter uniquement les positions VALIDÉES et EN_ATTENTE non terminées ; laisser les catégories non mappées vides ; préserver le modèle et les consignes SPA.
- [x] Paramétrer dans l'Admin la correspondance catégorie de grade vers OFF/S-OFF/EVAT/CIVIL.
- [x] Nettoyer le modèle embarqué des valeurs d'exemple et métadonnées personnelles ; ajouter le grade CBA du modèle par migration.
- [x] Tester import/export CSV et XLSX, aller-retour, agrandissement du tableau, périmètres, configuration Admin et rejet atomique d'un agent absent.

**Rationnaire — implémenté :** Admin exporte tous les agents actifs en CSV/XLSX et importe les deux formats de façon atomique ; Manager exporte uniquement son équipe. Les exports CSV et XLSX portent sur la seule semaine à compter du lundi suivant (une ligne par agent en CSV, un onglet hebdomadaire dans le classeur XLSX). Le modèle XLSX fourni reste la base de mise en forme ; l'onglet de la seconde semaine est retiré à l'export. Les deux formats appliquent la même règle de repas, avec exclusion non-mangeant valable toute la journée. L'import CSV et XLSX accepte le nouveau format d'une semaine ainsi que les anciens fichiers/classeurs de deux semaines. L'import ne crée aucun agent : les lignes sont rapprochées par nom et grade, les jours 0/0 créent une exclusion, 1/1 la retirent, les paires vides conservent l'état, et toute paire contradictoire ou tout agent absent/ambigu fait rejeter le fichier entier. Le classeur reprend le modèle fourni et ses formules. Les modifications d'exclusion sont auditées. Les tests couvrent les deux formats, les droits, l'atomicité et l'agrandissement du modèle.


**Validation du lot agents/SPA/rationnaire (16 décembre 2026) :** la suite complète et les vérifications de syntaxe JavaScript sont consignées dans `docs/validation.md`. Le kit fictif sous `tests/fixtures/import_export_kit/` comprend aussi des CSV/XLSX d'import rationnaire valides et invalides.

### Lot notifications e-mail — interface Admin et planificateur configurables

- [x] Générer les pièces jointes avec les exports existants : CSV rationnaire hebdomadaire ; SPA CSV et XLSX quotidien.
- [x] Ajouter une interface Admin pour sélectionner les agents ayant une adresse e-mail, modifier les heures, choisir le jour hebdomadaire du rationnaire et envoyer un e-mail de test à une adresse saisie.
- [x] Protéger les routes de lecture, modification et test par le contrôle Admin côté serveur ; auditer les changements et essais.
- [x] Ajouter un transport SMTP configurable, un mode `--dry-run` et des tests avec transport simulé.
- [x] Ajouter une tâche Windows légère qui vérifie chaque minute les horaires configurables (SPA quotidien, rationnaire un jour hebdomadaire configurable, mercredi par défaut) et évite les doubles envois le même jour.
- [ ] Renseigner l'adresse du relais et l'expéditeur fournis par l'équipe informatique, puis vérifier une livraison réelle.
- [ ] Enregistrer la tâche sur le serveur cible avec le compte de service et contrôler le premier déclenchement.

La configuration opérationnelle et les étapes de recette sont décrites dans `docs/notifications.md`. Tant que le relais SMTP et l'expéditeur ne sont pas fournis, le bouton d'essai ne peut pas livrer de courriel et la tâche ne doit pas être activée. Les listes de destinataires sont configurées par l'Admin depuis la liste des agents actifs.

La configuration des destinataires et horaires est conservée en JSON dans `parametres_application` ; les essais et changements d'Admin sont écrits dans l'audit. Le compte destinataire est validé comme actif et doté d'une adresse lors de l'enregistrement, puis son e-mail courant est relu à chaque envoi.

**Validation du lot notifications et échanges (16 décembre 2026) :** suite complète communiquée par l'utilisateur — `python -m unittest discover -s tests -v` : **164 tests OK**. Contrôles de syntaxe JavaScript et PowerShell confirmés OK par l'utilisateur. Recettes navigateur des parcours d'import/export et de l'interface de notifications confirmées OK par l'utilisateur. Le test SMTP réel et l'enregistrement de la tâche sur le serveur cible restent à faire après réception des paramètres IT.


### Clôture de la branche `feature/local-work-review` — 16 décembre 2026

- [x] Correction du répertoire de travail de la tâche Windows planifiée afin de permettre l'import du module `jobs` quel que soit le répertoire de démarrage du Planificateur de tâches.
- [x] Historique : l'import rationnaire avait été restreint aux deux semaines exactes commençant le lundi suivant ; l'évolution décrite ci-dessus accepte désormais le CSV hebdomadaire et conserve la compatibilité des anciens CSV à deux semaines.
- [x] Incrément du cache-busting de `manager-views.js` (`v=6`).
- [x] Suite complète communiquée par l'utilisateur : 164 tests OK.
- [x] Contrôles de syntaxe JavaScript et PowerShell confirmés OK.
- [x] Recettes navigateur des fonctionnalités d'import/export et de configuration des notifications confirmées OK.
- [ ] Livraison SMTP réelle et enregistrement de la tâche sur le serveur de production, en attente des paramètres et validations de l'équipe informatique.


### Évolution des imports de masse et exports rationnaire hebdomadaires

- [x] Limiter les exports CSV et XLSX rationnaire à la seule semaine suivant la date courante ; conserver les anciens imports XLSX à deux semaines.
- [x] Accepter à l'import CSV rationnaire le nouveau format d'une semaine et conserver la compatibilité avec les anciens CSV de deux semaines.
- [x] Permettre la sélection de plusieurs fichiers dans les trois parcours d'import Admin : agents CSV, SPA CSV/XLSX et rationnaire CSV/XLSX.
- [x] Traiter chaque sélection comme une seule opération atomique : validation de tous les fichiers, contrôles croisés entre fichiers, puis application dans une transaction unique.
- [x] Identifier le fichier et la ligne dans les erreurs de validation ; rejeter les doublons détectés entre fichiers.
- [x] Limiter chaque sélection à 20 fichiers et 50 Mo cumulés ; conserver les plafonds individuels existants (5 Mo par CSV agents, 10 Mo par fichier SPA/rationnaire).
- [ ] Vérifier localement les tests HTTP et la recette navigateur des trois imports multi-fichiers.

### Nouveau chantier — déploiement portable Windows Server / Active Directory

**Branche dédiée :** `architecture/portable-windows-server` (créée depuis `main`). Le cadrage détaillé est dans [deployment-portable.md](deployment-portable.md).

- [x] Confirmer Windows Server membre du domaine AD et port HTTPS interne disponible.
- [x] Confirmer que Python sera embarqué dans l'environnement applicatif plutôt qu'installé sur les postes.
- [x] Définir le partage `P:\\PlanningGenie\\index.html` comme lanceur redirigeant vers l'application HTTPS centrale.
- [x] Ajouter un modèle HTML autonome et un script PowerShell de configuration du lanceur, sans URL d'environnement inventée.
- [x] Maintenir FastAPI et SQLite ; base active prévue sur disque local NTFS du serveur.
- [x] Définir un package serveur portable et le démarrage via un mécanisme natif Windows comme cible, sans considérer le packaging comme déjà réalisé.
- [x] Ajouter les scripts de construction du runtime Python embeddable, de démarrage HTTPS Uvicorn et d'enregistrement/arrêt de la tâche Windows (prototype non encore exécuté).
- [ ] Confirmer URL HTTPS stable, certificat et format de clé privée, port et DNS/IP auprès de l'informatique.
- [ ] Exécuter et valider le prototype runtime/démarrage sur Windows x64 propre ; vérifier notamment le cycle de vie du processus enfant via le Planificateur de tâches.
- [ ] Prototyper une passerelle ASP.NET Core/Kestrel autonome (*self-contained*, runtime .NET embarqué) avec Windows Negotiate/Kerberos ; Kestrel sera le point d'entrée HTTPS et relaiera vers FastAPI lié à `127.0.0.1`.
- [ ] Ajouter un `IdentityProvider` FastAPI vérifiant un assertion signé transmis par la passerelle ; supprimer les en-têtes entrants homonymes et interdire l'accès réseau direct à Uvicorn.
- [ ] Valider SPN, compte de service, navigateur, Kerberos/NTLM autorisé et version Windows Server ; ne jamais utiliser `USERNAME` / `getpass` du processus serveur comme identité utilisateur.
- [ ] Auditer les transactions SQLite sous charge, notamment `get_current_agent` qui utilise actuellement `connect(immediate=True)` pour chaque validation de session.
- [ ] Exécuter un test représentatif de plus de 50 utilisateurs, puis tester sauvegarde/restauration et redémarrage.

Aucun changement du code applicatif, du schéma SQLite ou du mode journal n'est inclus dans ce lot de cadrage. `main` n'est pas modifiée et aucune fusion n'est réalisée.


## 6. Chantier portable Windows Server — profils de compatibilité

Branche dédiée : `architecture/portable-windows-server`.

### Lot P1 — détection et catalogue des profils

- [x] Créer `deployment/profiles/windows-server-profiles.json` avec des profils explicites pour Windows Server 2016, 2019, 2022 et 2025 x64.
- [x] Déclarer le socle initial Python 3.14 et .NET 10 autonome `win-x64`, sans dupliquer les runtimes tant qu'aucune différence technique ne le justifie.
- [x] Créer `deployment/scripts/Get-PlanningGenieDeploymentProfile.ps1` pour détecter le build via CIM, contrôler x64 et sélectionner le profil.
- [x] Ajouter un mode `-TargetVersion` réservé à la simulation depuis une machine de préparation.
- [x] Refuser les Windows clients, architectures non x64 et builds non catalogués ; ne pas sélectionner silencieusement un profil de repli.
- [ ] Exécuter le script sous Windows PowerShell 5.1 sur les versions cibles et confirmer les builds exacts rencontrés dans l'infrastructure.
- [ ] Raccorder le profil au futur script de préparation/installation du package, puis aux variantes de publication Python/.NET si les tests démontrent qu'elles sont nécessaires.
- [ ] Qualifier sur chaque version la passerelle Kestrel, Negotiate/Kerberos, les dépendances natives Python, le certificat et le cycle de vie du service.

Le catalogue décrit des cibles de packaging ; il ne certifie pas à lui seul l'environnement. Le script de détection est en lecture seule et ne configure ni Windows, ni AD, ni service, ni pare-feu. Aucun changement de `main`, de base SQLite ou de données n'est inclus.


### Lot P2 — runtime Python associé au profil

- [x] Ajouter `-DeploymentProfilePath` à `Build-PortableRuntime.ps1`.
- [x] Vérifier le schéma, la version Windows Server, l'identifiant du profil, l'architecture x64, la cible .NET autonome et le mode de sélection.
- [x] Vérifier que Python de préparation et runtime embeddable correspondent à la ligne Python du profil.
- [x] Écrire `deployment-profile.json` et compléter `runtime-manifest.txt` dans le runtime construit.
- [x] Conserver la construction générique existante lorsque le paramètre profil n'est pas fourni.
- [ ] Contrôler la syntaxe PowerShell et exécuter une construction réelle avec le profil simulé 2022 ; vérifier les métadonnées produites.
- [ ] Tester le rejet d'un profil incompatible (par exemple Python 3.13 face à un profil 3.14) sans remplacer un runtime existant.


### Chantier portable Windows Server — lot P2 validé

- [x] Contrôle syntaxique PowerShell de `Get-PlanningGenieDeploymentProfile.ps1` et `Build-PortableRuntime.ps1`.
- [x] Génération du profil simulé Windows Server 2022 depuis Windows 11.
- [x] Construction du runtime Python 3.14.11 x64 associé au profil `windows-server-2022-x64`.
- [x] Vérification du manifeste, du profil embarqué et de l'inventaire des dépendances.
- [x] Test d'autonomie avec PATH système minimal, sans PYTHONHOME/PYTHONPATH : imports FastAPI/Uvicorn/multipart/openpyxl et lancement de la commande Uvicorn réussis.
- [ ] Qualification sur un véritable Windows Server 2022 ; le profil simulé ne constitue pas une preuve de compatibilité OS.

### Lot P3 — passerelle Windows / Active Directory (à réaliser)

1. [ ] Créer une passerelle ASP.NET Core/Kestrel publiée en autonome x64, avec authentification Negotiate et YARP.
2. [ ] Terminer HTTPS sur Kestrel ; faire écouter Uvicorn uniquement sur `127.0.0.1` en HTTP.
3. [ ] Supprimer systématiquement les en-têtes d'identité reçus du client et générer côté passerelle un assertion HMAC signé à partir de l'identité authentifiée.
4. [ ] Ajouter dans FastAPI un `IdentityProvider` qui vérifie la signature, l'horodatage, la destination et la protection anti-rejeu avant de retourner le login.
5. [ ] Garder le fournisseur de test uniquement en développement ; refuser tout mode de repli basé sur `USERNAME` ou `getpass` en production.
6. [ ] Ajouter des tests de signature invalide, assertion expiré, rejeu, absence d'identité et en-têtes falsifiés ; conserver les tests de session/CSRF existants.
7. [ ] Ajouter les scripts de publication autonome et de démarrage/arrêt/supervision adaptés à la passerelle ; ne pas réutiliser le script historique Uvicorn HTTPS direct comme cible.
8. [ ] Compiler et tester la passerelle sur la machine de préparation, puis qualifier Kerberos/SPN, NTLM selon politique IT, certificat et navigateur sur chaque Windows Server cible.
9. [ ] Ne déclarer aucun profil qualifié avant validation réelle sur l'OS et le domaine cibles.

Garde-fous : secret HMAC hors dépôt et ACL strictes ; Uvicorn inaccessible depuis le réseau ; Kestrel point d'entrée direct pour préserver les connexions Negotiate ; aucun changement de schéma SQLite dans ce lot sans nécessité démontrée.


### Lot P3.1 — squelette de passerelle ASP.NET Core

- [x] Créer le projet `deployment/gateway/PlanningGenie.Gateway` ciblant .NET 10 et `win-x64`.
- [x] Ajouter les dépendances Windows Negotiate et YARP.
- [x] Configurer Kestrel HTTPS et le proxy local vers FastAPI (`127.0.0.1:8000`).
- [x] Appliquer une politique d'autorisation par défaut, avec endpoint de santé explicitement anonyme.
- [x] Retirer les en-têtes d'identité/assertion fournis par le client et l'en-tête Authorization avant proxy.
- [x] Documenter restauration, compilation et publication autonome.
- [x] Restaurer et compiler avec le SDK .NET 10.0.405 sur machine de préparation, sans avertissement.
- [x] Publier en autonome `win-x64` dans `deployment/artifacts/gateway/win-x64`, sans avertissement.
- [ ] Vérifier le handshake Negotiate/Kerberos et la configuration SPN sur domaine.
- [x] Implémenter l'assertion HMAC côté passerelle et la vérification/consommation anti-rejeu persistante côté FastAPI (lot P3.2 ; tests locaux et intégration encore à exécuter).
- [ ] Ajouter tests automatisés et recette multi-postes avant toute qualification.


### Lot P3.2 — assertion d'identité HMAC entre passerelle et FastAPI (tests Python et publication .NET validés)

**Ajustement de composition après la première suite complète :** `create_app()` distingue désormais l'absence de paramètre (composition automatique du fournisseur selon l'environnement) d'un `identity_provider=None` explicitement fourni (aucun fournisseur, notamment pour tester le contrat HTTP 503). Cela conserve l'initialisation HMAC obligatoire de l'instance de production par défaut, sans empêcher les tests d'isoler volontairement l'absence de fournisseur. La suite complète a révélé ce cas ; correction publiée et validée par une première suite complète de 180 tests. Après ajout des tests HTTP d'intégration, la suite complète a de nouveau réussi avec **185 tests OK en 23,628 s**.


- [x] Ajouter `HmacWindowsIdentityProvider` : validation stricte des en-têtes, signature HMAC-SHA256, audience, horodatage (fenêtre 60 s), format nonce et normalisation du login AD.
- [x] Ajouter un magasin de rejeu SQLite avec consommation atomique et persistance après redémarrage ; initialiser sa table au démarrage de FastAPI.
- [x] Activer ce fournisseur uniquement en production lorsque le mode de développement local n'est pas actif ; refuser une clé absente, invalide ou inférieure à 32 octets.
- [x] Ajouter au transform YARP la suppression des en-têtes fournis par le client et la création d'un assertion signé uniquement pour `POST /api/auth/login`, à partir du principal Negotiate authentifié.
- [x] Définir l'audience commune `planninggenie-api` et la configuration du secret partagé Base64 hors dépôt.
- [x] Ajouter des tests Python pour signature invalide, assertion expiré, audience incorrecte, nonce rejoué, en-tête dupliqué, nonce malformé et login avec caractère de contrôle.
- [x] Exécuter les 9 tests ciblés HMAC puis la suite Python complète sur la machine de préparation : **180 tests OK** après correction de composition.
- [x] Restaurer, compiler en Release et publier le transform C# mis à jour avec .NET 10.0.405 en autonome `win-x64` : zéro avertissement ; sortie locale `deployment/artifacts/gateway/win-x64-p3.2`.
- [x] Ajouter un vecteur JSON HMAC fixe partagé et un helper C# utilisé par la passerelle ; le runner .NET compare la signature C# à la valeur attendue et le test Python vérifie le même vecteur.
- [x] Exécuter le test Python ciblé : 10 tests OK, dont le vecteur commun.
- [x] Exécuter le runner .NET : signature identique au vecteur attendu `f2f14ab521ff809fcba9f3765ac5940569de5fd3b884336a788005cc90b1d3c6`.
- [x] Exécuter les tests HTTP d'intégration HMAC sur la machine de préparation : **29 tests OK en 3,267 s**.
- [x] Rejouer la suite Python complète après ajout des tests d'intégration : **185 tests OK en 23,628 s**.
- [ ] Réaliser ensuite un test de bout en bout incluant Kestrel/YARP réel ; les tests FastAPI seuls ne valident pas encore la passerelle ni Negotiate.
- [ ] Tester les en-têtes falsifiés, assertions altérés/expirés/rejoués et les refus d'identité absente.
- [ ] Qualifier Negotiate/Kerberos, SPN, compte de service et comportement navigateur sur le domaine et le Windows Server cible.

Garde-fous : secret partagé hors dépôt et protégé par ACL ; assertion émis uniquement pour la route de login ; Uvicorn exclusivement sur loopback ; un seul worker avec SQLite locale tant que le magasin de rejeu n'est pas distribué.


### Lot P3.3 — simulation locale d'identité Active Directory côté passerelle

Le mode de développement existant dans FastAPI (DevelopmentIdentityProvider) reste inchangé : il autorise uniquement des identités applicatives prédéfinies depuis loopback, avec opt-in explicite et origine locale. Il ne simule pas le principal Windows authentifié par Kestrel.

Un mode distinct vient d'être ajouté à la passerelle .NET :
- le mode par défaut reste negotiate ;
- le mode development exige simultanément ASPNETCORE_ENVIRONMENT=Development, PLANNINGGENIE_GATEWAY_AUTH_MODE=development et PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH=true ;
- le démarrage refuse le mode si ASPNETCORE_ENVIRONMENT ou APP_ENV vaut Production ;
- l'identité simulée est limitée à une liste fixe de comptes CONTOSO ;
- le handler refuse toute connexion dont l'adresse TCP distante n'est pas loopback ;
- l'identité est matérialisée en principal ASP.NET Core authentifié, puis le transform YARP existant produit l'assertion HMAC habituelle.

Ce mode n'émule pas Kerberos/NTLM, le ticket, le SPN ou le domaine Windows. Il sert à tester localement le trajet Kestrel → YARP → assertion HMAC → FastAPI. Le mécanisme FastAPI de connexion de développement reste séparé ; pour tester ce trajet HMAC, le backend doit utiliser le fournisseur HMAC avec une base isolée et une clé exclusivement réservée au test.

- [x] Ajouter un handler d'identité AD fictive, limité à loopback et aux comptes de test.
- [x] Protéger l'activation par trois opt-in et refuser explicitement tout environnement Production.
- [x] Conserver Negotiate comme mode par défaut.
- [x] Restaurer, compiler en Release et publier en autonome `win-x64` après ajout du handler : zéro avertissement sur Windows 11 / .NET 10.0.405.
- [x] Tester le refus du mode en Production (ASPNETCORE_ENVIRONMENT=Production et APP_ENV=production avec les opt-in Development présents).
- [x] Tester le démarrage Development avec les trois opt-in, un secret HMAC temporaire et un certificat PFX temporaire ; `/gateway/health` répond en HTTPS sur 8443.
- [x] Vérifier qu'un login fictif autorisé atteint la tentative de proxy (HTTP 502 backend arrêté) et qu'un login hors liste est refusé (HTTP 401).
- [ ] Retirer explicitement l'en-tête de sélection d'identité fictive du proxy sortant, puis reconstruire la passerelle.
- [ ] Tester le trajet HTTPS local Kestrel/YARP → FastAPI avec assertion HMAC, Origin conforme et base isolée ; vérifier création de session et rejet du rejeu.
- [ ] Tester le refus d'une connexion non-loopback.
- [ ] Garder la recette Negotiate/Kerberos/SPN sur un vrai domaine comme étape distincte avant production.


### Lot P3.4 — séparation authentification Windows / session applicative

Le test de bout en bout local a confirmé que le cookie de session était bien transmis au fichier de test et correspondait au hash stocké dans SQLite, mais que `GET /api/auth/session` recevait HTTP 401. L'analyse de la passerelle a identifié la politique d'autorisation par défaut comme cause : elle imposait une authentification Windows à toutes les routes proxy, alors que les requêtes suivantes doivent être validées par la session applicative FastAPI.

- [x] Confirmer que le cookie de session correspond à une session non révoquée et non expirée dans la base SQLite de test.
- [x] Modifier la passerelle pour exiger un principal Windows authentifié uniquement sur `POST /api/auth/login`.
- [x] Autoriser le passage des autres requêtes proxy vers FastAPI, qui conserve l'autorité sur les cookies de session, les rôles et les permissions.
- [x] Republier la passerelle .NET P3.4 en autonome `win-x64` : compilation/publication réussie sans avertissement ni erreur ; certificat de test copié depuis P3.3.1 dans le dossier de publication P3.4 (hors dépôt).
- [x] Démarrer Kestrel en HTTPS sur 8443 et vérifier `GET /api/auth/session` avec un cookie valide : **HTTP 200**, `authenticated=true`, profil agent et permissions restitués.
- [x] Vérifier une requête sans cookie : **HTTP 401**, `Session applicative absente.`
- [x] Vérifier un cookie falsifié : **HTTP 401**, `Session applicative invalide ou expirée.`
- [x] Vérifier `POST /api/auth/login` sans identité Windows : **HTTP 401** renvoyé par Kestrel.
- [ ] Rejouer les tests ciblés puis la suite complète après stabilisation du lot ; consigner les résultats communiqués par l'utilisateur.
- [ ] Répéter ces contrôles avec Windows Negotiate réel sur le domaine et le serveur cible.

**Résultat du test de bout en bout local du 16 décembre 2026 :** Kestrel → YARP → FastAPI → SQLite valide correctement la session applicative. Le cookie valide est transmis au backend et le profil agent est retourné. L'absence de cookie et le cookie falsifié sont refusés par FastAPI ; un login sans principal Windows est refusé par Kestrel. La simulation CONTOSO ne remplace pas la qualification Negotiate/Kerberos, SPN, compte de service et navigateur sur un vrai domaine.

Cette correction ne désactive pas l'authentification Windows au login et ne modifie ni le format des cookies, ni le schéma SQLite, ni les règles de session FastAPI.


## Lot P4 — automatisation de l'installation Windows Server

### P4.1 — contrôle préalable de préparation (première version)
### P4.2.1 — initialisation non destructive de l'arborescence

- [x] Ajouter `deployment/scripts/Initialize-PlanningGenieInstallRoot.ps1` avec aperçu par défaut et application explicite via `-Apply`.
- [x] Exiger un chemin absolu local sur volume fixe NTFS ; refuser UNC/SMB et les collisions fichier/répertoire.
- [x] Prévoir les répertoires app, runtime Python, gateway, configuration, données, journaux, sauvegardes et staging.
- [x] Préserver tout répertoire déjà présent ; ne copier ni écraser aucun fichier et ne créer aucune base SQLite.
- [x] Faire vérifier le parseur PowerShell et exécuter le mode aperçu sur Windows 11 ; les dix chemins prévus ont été affichés et validés.
- [x] Exécuter `-Apply` sur le répertoire isolé `D:\PlanningGenie-P4.2-test` ; les répertoires ont été créés sans fichier, base SQLite, certificat, secret ou service.
- [x] Vérifier la structure créée avec `Get-ChildItem -Recurse -Directory`.
- [x] Tester l'idempotence : les dix répertoires existants sont reconnus `EXISTS` lors d'une seconde exécution.
- [x] Vérifier la préservation d'un fichier témoin (`data\temoin.txt`) après une nouvelle exécution avec `-Apply` ; contenu inchangé.
- [ ] Exécuter `-Apply` uniquement après validation du chemin cible et du plan affiché.


- [x] Ajouter `deployment/scripts/Test-PlanningGenieProductionReadiness.ps1`, un contrôle préalable en lecture seule par défaut.
- [x] Vérifier la détection stricte du profil Windows Server x64 (simulation explicitement marquée et jamais considérée comme prête pour la production).
- [x] Vérifier l'adhésion au domaine, l'élévation administrateur, l'origine HTTPS et la résolution DNS.
- [x] Vérifier les artefacts FastAPI, les imports du runtime Python portable, la publication autonome .NET et la destination YARP limitée à `127.0.0.1:8000`.
- [x] Vérifier la présence du certificat, de la base SQLite existante sur disque fixe NTFS et la disponibilité du port HTTPS.
- [x] Exécuter le précontrôle en simulation Windows Server 2022 depuis Windows 11 : rapport complet généré, contrôles runtime Python, imports, passerelle autonome/YARP loopback, présence PFX, SQLite locale NTFS et port TCP réussis ; simulation correctement marquée non prête pour la production. Deux défauts PowerShell de génération du rapport ont été corrigés (commits `c9c5658` et `0335ab3`).
- [ ] Faire relire et exécuter le script sur la machine de préparation ; corriger les écarts PowerShell 5.1 avant d'ajouter des opérations d'installation.
- [ ] Étendre le contrôle du certificat : mot de passe PFX, SAN correspondant au DNS, EKU serveur, dates et chaîne de confiance.
- [ ] Ajouter les contrôles AD/SPN/compte de service, ACL NTFS, pare-feu, sauvegarde/restauration et supervision.
- [ ] Construire ensuite l'installation transactionnelle, la configuration protégée du secret HMAC, le service Windows, les mises à jour et le retour arrière.

Garde-fous P4 : le précontrôle ne crée pas de base SQLite, ne copie pas les artefacts, ne modifie ni service ni pare-feu, ne génère pas de secret et ne configure pas AD. Le rapport JSON est facultatif. Aucun contrôle exécuté en simulation ne peut déclarer la production prête.


### P4.3.1 — copie contrôlée du runtime Python et de la passerelle

- [x] Ajouter `deployment/scripts/Copy-PlanningGeniePortableComponents.ps1` avec aperçu par défaut et copie explicite via `-Apply`.
- [x] Exiger un runtime Python avec manifeste/profil et une passerelle publiée contenant son exécutable et `appsettings.json`.
- [x] Vérifier le profil x64 autonome et refuser toute destination YARP autre que `http://127.0.0.1:8000/`.
- [x] Refuser toute destination contenant déjà des fichiers ; autoriser uniquement le dossier `gateway\\config` précréé et vide.
- [x] Exclure explicitement `gateway\\config` de la copie afin de préserver certificats et secrets ; ne pas toucher à `app`, `config`, `data`, `logs` ou `backups`.
- [ ] Vérifier la syntaxe et le mode aperçu sur le poste de préparation avec les artefacts Python Windows Server 2022 et la publication gateway P3.4.
- [ ] Exécuter `-Apply` sur une arborescence de test dédiée, puis vérifier les fichiers copiés et l'absence de certificat/secret/base de données.
- [ ] Ajouter ensuite le packaging applicatif FastAPI séparément ; ne pas copier directement la racine du dépôt.

Le script ne configure ni certificat, ni secret HMAC, ni service Windows, ni pare-feu. Il ne constitue pas encore un installateur transactionnel et ne doit pas être utilisé sur un répertoire de production avant validation locale.


**Résultat de validation locale P4.3.1 — 16 décembre 2026 :** sur Windows 11, le parseur PowerShell a accepté le script. Les sources runtime Windows Server 2022 et gateway P3.4 étaient présentes. L'aperçu a annoncé 1 563 fichiers Python et 342 fichiers gateway (hors `config`). L'application sur `D:\\PlanningGenie-P4.2-test` a réussi. Les vérifications utilisateur ont confirmé la présence de `python.exe`, `PlanningGenie.Gateway.exe` et `appsettings.json`, l'absence de contenu dans `gateway\\config`, et la préservation exacte du témoin `data\\temoin.txt`. La vérification cryptographique exhaustive des fichiers et l'exécution depuis l'arborescence copiée restent à faire.


**Résultat P4.3.2 — intégrité des copies, 16 décembre 2026 :** contrôle SHA-256 local des fichiers copiés vers `D:\PlanningGenie-P4.2-test`. Python : 1 563 fichiers vérifiés, 0 erreur. Gateway : 342 fichiers vérifiés (répertoire `config` exclu), 0 erreur. Total : 1 905 fichiers, aucune absence ni différence d'empreinte. Le runtime copié n'a pas encore été exécuté ; la passerelle n'a pas été démarrée.


**Résultat P4.3.3 — test du runtime copié, 16 décembre 2026 :** l'interpréteur exécuté depuis `D:\PlanningGenie-P4.2-test\runtime\python\python.exe` retourne Python 3.14.11 x64 et `sys.prefix` pointe vers ce runtime. Imports FastAPI, Uvicorn, multipart et openpyxl réussis. SSL opérationnel avec OpenSSL 3.5.10 ; SQLite 3.50.4. Le test a été exécuté sans démarrer l'application ni la gateway.


**P4.3.4/P4.3.5 — inspection statique de la gateway copiée, 16 décembre 2026 :** `appsettings.json` confirme Kestrel HTTPS sur `0.0.0.0:8443`, certificat attendu sous `config/gateway.pfx`, YARP vers `http://127.0.0.1:8000/` et audience `planninggenie-api`. Le dossier `gateway\config` est vide, comme prévu par l'exclusion de copie. `AllowedHosts` vaut `*` et devra être restreint au DNS approuvé avant production. Aucun environnement `PLANNINGGENIE_*` n'était défini dans la session PowerShell. Le scan de fichiers sensibles n'a trouvé aucun certificat ou fichier de secret ; la seule correspondance est `Microsoft.Extensions.Configuration.UserSecrets.dll`, bibliothèque .NET normale. Le répertoire `config` de l'installation est également vide. Gateway non démarrée.


## Mise à jour du 16 décembre 2026 — validation locale P4.4 et sécurité HTTP

- [x] Démarrer ensemble le runtime Python portable, FastAPI/Uvicorn sur loopback et la passerelle .NET autonome en HTTPS sur l'installation isolée.
- [x] Exécuter les groupes AUTH HTTP, contrat authentification/CSRF, signatures HMAC/anti-rejeu et sessions/expiration : quatre groupes terminés avec ExitCode 0.
- [x] Recette E2E session/CSRF : connexion 200, session 200, refus logout sans CSRF 403, session maintenue 200, refus avec faux CSRF 403, session maintenue 200, logout valide 200, session révoquée 401 (8 contrôles).
- [x] Recette E2E routes métier : création position sans CSRF 403, modification couleur sans CSRF 403, suppression couleur sans CSRF 403, origine étrangère avec CSRF valide 403, session maintenue 200, logout 200, session révoquée 401, en plus de la connexion 200 (8 contrôles).
- [ ] Qualifier l'authentification Windows Negotiate/Kerberos sur un serveur membre du domaine et des postes clients réels.
- [x] Implémenter et tester en simulation les contrôles PFX (clé privée, validité, EKU serveur, SAN DNS, chaîne et protection par mot de passe) : SAN `localhost` reconnu, certificat PASS, chaîne auto-signée WARN et PFX sans mot de passe WARN ; `failedRequiredChecks=0`, `simulation=True`, `productionReady=False`.
- [ ] Obtenir et valider le certificat de production (SAN DNS réel, EKU serveur, validité, chaîne approuvée), puis définir la protection de la clé privée et du PFX.
- [ ] Restreindre `AllowedHosts` au DNS réel ; valider DNS, SPN, compte de service, ACL NTFS, pare-feu, sauvegarde/restauration, supervision et charge.

Ces tests ont été exécutés sur Windows 11 avec profil Windows Server 2022 simulé, certificat auto-signé localhost et identité fictive strictement loopback. Ils ne constituent pas une qualification de production ni une validation Kerberos/SPN. Le certificat et les secrets de test sont temporaires et ne doivent pas être réutilisés.

## Mise à jour du 16 décembre 2026 — P4.5, qualification du certificat HTTPS

Le script `deployment/scripts/Test-PlanningGenieProductionReadiness.ps1` a été étendu pour charger le PFX et contrôler la clé privée, les dates de validité, l'EKU Server Authentication, le SAN DNS face à l'hôte de `PublicOrigin`, la chaîne de confiance et la protection du PFX par mot de passe fourni via `Kestrel__Endpoints__Https__Certificate__Password`. Le secret n'est jamais inclus dans le rapport. L'analyse SAN lit les valeurs DNS dans l'extension DER, sans dépendre de la langue de Windows.

En simulation, un certificat auto-signé/non approuvé et un PFX sans mot de passe génèrent des avertissements ; en mode réel ces conditions sont bloquantes. La validation PowerShell et les essais fonctionnels de ces nouveaux contrôles restent à exécuter localement. `AllowedHosts: *` dans la configuration Gateway reste à restreindre au DNS approuvé avant production. Aucun changement n'a été apporté au certificat local, à l'installation de test, aux secrets ou aux processus.



### P4.6 — audit de confinement réseau interne (16 décembre 2026)

- [x] Confirmer la contrainte : aucun accès Internet ni service tiers requis à l'exécution ; aucun DNS applicatif dédié ; accès prévu via le nom réseau existant du serveur Windows.
- [x] Inspecter les pages principales : cinq pages chargent actuellement Tailwind via cdn.tailwindcss.com (index, agent, admin, manager, délégations). C'est une dépendance Internet bloquante à supprimer.
- [x] Vérifier les scripts JS principaux examinés : appels API relatifs à la même origine ; aucun endpoint HTTP externe observé dans cet échantillon.
- [x] Vérifier le lanceur : redirection HTTPS, aucun fetch depuis file:// ; validation actuelle de l'URL limitée à la syntaxe HTTPS.
- [x] Vérifier Gateway : Kestrel 0.0.0.0:8443, YARP FastAPI sur 127.0.0.1:8000, AllowedHosts=* à restreindre au nom machine réel.
- [x] Identifier SMTP configurable comme flux potentiellement externe tant qu'un relais interne n'est pas imposé.
- [x] Distinguer pip install du script de construction (machine de préparation) de toute exécution sur le serveur ; les dépendances doivent être préassemblées.
- [x] Remplacer les cinq références Tailwind CDN identifiées par une feuille CSS compilée et distribuée localement ; préserver les palettes Marianne par variables CSS. Validation visuelle/fonctionnelle encore en attente.
- [ ] Restreindre la configuration du lanceur à l'adresse interne autorisée et utiliser le nom réseau existant du serveur, sans créer de DNS applicatif.
- [ ] Restreindre AllowedHosts au nom machine réellement utilisé après relevé sur le serveur cible ; aligner certificat SAN et APP_PUBLIC_ORIGIN.
- [ ] Imposer un relais SMTP interne approuvé ou désactiver les notifications tant qu'il n'est pas configuré.
- [ ] Réaliser une recherche exhaustive de destinations externes dans tout le dépôt, puis une recette réseau isolée avec journalisation des connexions sortantes.
- [ ] Définir les règles pare-feu minimales : entrée depuis les sous-réseaux internes autorisés ; sortie Internet bloquée ; flux internes AD/DNS et relais SMTP explicitement autorisés si requis.

L'audit est statique et ciblé ; il ne prouve pas encore l'absence exhaustive de trafic sortant. Aucun changement de code d'exécution, de certificat, de pare-feu, de DNS, de service ou de données n'a été effectué dans ce lot.



### P4.7 — préparation du frontend hors ligne (17 décembre 2026)

- [x] Ajouter une configuration Tailwind CLI 3.4.17 commune avec palettes Marianne par variables CSS.
- [x] Ajouter une feuille d'entrée Tailwind.
- [x] Ajouter un script PowerShell de compilation réservé à la machine de préparation, avec vérification de sortie et détection des ressources réseau externes dans `url()`/`@import` (commentaires CSS ignorés).
- [x] Documenter la sortie attendue html/assets/css/planninggenie.css et le fait que Node/npm ne sera jamais requis sur le serveur.
- [x] Exécuter le parseur PowerShell sur le script de compilation.
- [x] Recompiler le CSS avec le contrôle corrigé : 31 046 octets, sans ressource externe réelle détectée dans `url()`/`@import` ; le CSS est versionné (commit `7213173`).
- [x] Lier le CSS local dans les cinq pages et retirer leurs scripts CDN Tailwind ; conserver les palettes distinctes par variables CSS.
- [x] Revue statique des modules JavaScript et fragments HTML : les classes dynamiques examinées sont présentes sous forme de chaînes littérales dans les sources et couvertes par les motifs de scan Tailwind (`html/**/*.{html,js}`). Vérification ciblée de sélecteurs de navigation, grilles, badges, couleurs et états interactifs dans le CSS compilé.
- [x] Vérifier visuellement et fonctionnellement les cinq pages ainsi que les fragments et classes générés dynamiquement ; recette confirmée bonne par l'utilisateur le 17 décembre 2026.
- [ ] Tester l'application avec accès Internet bloqué et contrôler les connexions sortantes.

Le pipeline et la feuille CSS sont publiés. Les cinq pages identifiées ne chargent plus Tailwind depuis le CDN. La recette visuelle et fonctionnelle est validée ; la preuve d'autonomie hors ligne reste en attente du test distinct avec accès Internet bloqué.


#### Complément — recette réseau sans administrateur (17 décembre 2026)

- [x] Recette des cinq pages dans une instance Edge isolée utilisant un proxy local inaccessible, avec exceptions localhost ; confirmation utilisateur positive.
- [x] Observation en lecture seule des connexions TCP établies des processus Uvicorn/reloader pendant 60 secondes de navigation : aucune destination publique observée.
- [x] Revue statique ciblée du backend à la révision `20cab421eaf5940b12ecbfc521ce5ce8c982a1eb` : pas de client HTTP sortant générique identifié dans les modules applicatifs examinés ; SMTP via `smtplib` reste le mécanisme de sortie explicite des notifications planifiées.
- [ ] Inspection exhaustive de tous les points d'entrée réseau, y compris UDP/DNS et dépendances transitives.
- [ ] Test d'isolement réseau complet du backend (incluant UDP/DNS) sans privilèges administrateur, ou validation par l'administrateur du serveur de la politique sortante en production.

Ces contrôles de recette ont été réalisés sans élévation de privilèges et sans modifier le pare-feu. Ils constituent des indices concordants, pas une certification complète d'absence de trafic externe. Le relais SMTP devra être interne et approuvé, ou les notifications devront rester désactivées.


#### Audit statique étendu des communications (17 décembre 2026)

- [x] Inspection ciblée des modules Python applicatifs, de la passerelle C#/.NET, des scripts de déploiement et des ressources HTML/JavaScript/CSS à la révision `6cc051a59f9d662d2857b14948b86d7d1eaeb897`.
- [x] Aucun appel HTTP externe, WebSocket externe, script CDN ou ressource CSS distante active identifié dans les fichiers frontend examinés ; l'URL documentaire du commentaire de licence Tailwind n'est pas chargée.
- [x] Aucun client HTTP sortant générique identifié dans les modules backend examinés. Le seul transport réseau sortant applicatif identifié est SMTP (`smtplib`), à laisser désactivé tant qu'un relais interne approuvé n'est pas fourni.
- [x] Rappel de l'exception d'infrastructure : Negotiate/SSPI et DNS/AD peuvent communiquer avec les contrôleurs de domaine internes.
- [ ] Examiner localement les journaux DNS accessibles sans élévation et les endpoints UDP pendant la recette.
- [ ] Qualifier les dépendances transitives et valider la politique sortante finale sur le serveur cible.

Cet audit statique n'est pas une preuve d'absence exhaustive de trafic. Les vérifications locales DNS/UDP ne doivent pas nécessiter de privilèges administrateur ; si les journaux ne sont pas activés ou accessibles, documenter cette limite plutôt que demander une élévation pour la recette.


### Portabilité — verrouillage des dépendances et démarrage cible (17 décembre 2026)

- [x] Épingler à des versions exactes les dépendances Python de production dans `requirements.txt`, à partir du runtime Python 3.14.11 x64 qualifié.
- [x] Retirer les extras Uvicorn `standard` du runtime de production : aucun endpoint WebSocket applicatif n'a été identifié et le rechargement automatique est réservé au développement.
- [ ] Reconstruire un runtime dans un nouveau dossier d'artefacts sans écraser le runtime de test existant ; contrôler le manifeste et les imports.
- [ ] Exécuter la suite complète des tests et la recette fonctionnelle avec ce runtime réduit.
- [ ] Remplacer le prototype historique `Start-PlanningGenie.ps1` (Uvicorn HTTPS direct) par un orchestrateur de production : FastAPI/Uvicorn HTTP loopback + Kestrel HTTPS/YARP, contrôle de santé, arrêt propre et journaux distincts.
- [ ] Définir le chargement DPAPI des secrets sous l'identité du compte de service, sans secret en argument, dans `appsettings.json`, dans le dépôt ou dans une variable machine lisible par tous.
- [ ] Valider l'exécution quotidienne des deux composants sous un compte non administrateur ; séparer clairement cette exploitation de l'installation initiale (certificat, ACL, pare-feu, tâche/service Windows).
- [ ] Valider le cycle de vie au redémarrage du serveur, la sauvegarde/restauration SQLite, la mise à jour et le retour arrière.

**État :** le verrouillage des dépendances est publié, mais la portabilité opérationnelle n'est pas déclarée terminée tant que le runtime réduit, l'orchestrateur Kestrel/Uvicorn et son cycle de vie n'ont pas été testés localement puis sur le Windows Server cible. Le script de démarrage actuel reste explicitement un prototype historique.


- [x] Identifier et corriger l'injection du site utilisateur Python par import site dans python314._pth : le constructeur n'importe plus site, ajoute explicitement le site-packages portable et vérifie l'absence du chemin %APPDATA%.
- [x] Reconstruire dans un nouveau dossier après ce correctif et vérifier les 17 versions, l'absence de watchfiles/websockets/httptools et l'absence du site utilisateur dans sys.path.


### Validation de la suite complète sur dépendances verrouillées — 17 décembre 2026

- [x] Reconstruire le runtime Python embeddable dans un nouveau dossier isolé après correction de `python314._pth`, puis vérifier les 17 versions épinglées, l'absence de `watchfiles`, `websockets`, `httptools` et du site utilisateur Windows dans `sys.path`.
- [x] Préparer un espace de test séparé du dépôt de travail et installer les dépendances Python de production épinglées ainsi que `httpx==0.28.1` pour les tests HTTP.
- [x] Exécuter `python -m unittest discover -s tests -p "test_*.py" -v` sur le worktree isolé : **185 tests réussis, 0 échec, 0 erreur**, en 20,897 secondes.
- [x] Configurer explicitement l'origine HTTP loopback de test, le mode développement et une base SQLite par défaut dans le dossier temporaire ; les variables d'environnement ont été restaurées après exécution.

**Précision de qualification :** la suite a utilisé l'interpréteur système Python 3.14.2 du poste de préparation avec les versions applicatives exactes installées dans un répertoire temporaire. Elle valide la suite contre le verrou de dépendances, mais ne constitue pas encore une exécution de la suite depuis le Python embeddable 3.14.11 lui-même. Le runtime embeddable isolé a été contrôlé séparément pour ses versions et son `sys.path`. L'orchestrateur Kestrel/Uvicorn reste à construire.


### Validation du runtime portable — 17 décembre 2026

La suite complète a été exécutée avec le Python embeddable 3.14.11 x64, en ajoutant explicitement au processus le worktree temporaire et le répertoire temporaire des dépendances de test. Les 17 dépendances applicatives correspondent aux versions exactes de `requirements.txt` ; `httpx==0.28.1` reste limité à l'environnement temporaire de test. Résultat communiqué par l'utilisateur : **185 tests exécutés, 185 réussis, 0 échec, 0 erreur, en 21,399 secondes (code retour 0)**. Le lancement utilisait `APP_ENV=development`, `APP_ALLOW_LOCAL_HTTP=true`, `APP_PUBLIC_ORIGIN=http://localhost:8001`, `APP_ENABLE_TEST_LOGIN=false` et une base SQLite temporaire. Le site utilisateur Windows n'était pas présent dans `sys.path`. Cette validation est réalisée sur Windows 11 avec le runtime portable destiné au déploiement ; elle ne remplace pas une recette sur un véritable Windows Server.


### Orchestrateur de production — correction runtime Python isolé (17 décembre 2026)

Le script `deployment/scripts/Start-PlanningGenieServer.ps1` utilise désormais un bootstrap Python temporaire qui ajoute explicitement le chemin applicatif au `sys.path` avant d'importer Uvicorn. Cela répond au comportement observé du runtime embeddable isolé (répertoire courant absent de `sys.path`) sans modifier `python314._pth`, sans réactiver `import site` et sans réintroduire le site utilisateur Windows. Le bootstrap est retiré après l'arrêt des processus ; les journaux restent disponibles.

Correctif commité sur `deployment/production-orchestrator`. La recette locale FastAPI + Kestrel, l'arrêt propre, le redémarrage après panne et la validation sur Windows Server réel restent à effectuer.

### Fiabilisation de la sonde HTTPS et de l'arrêt de l'orchestrateur — 17 décembre 2026

À la suite de la recette locale Kestrel + YARP + FastAPI, le contrôle HTTPS a répondu HTTP 200 avec validation TLS standard depuis PowerShell et depuis .NET HttpClient. La sonde de démarrage initiale, limitée à trois secondes, était donc trop courte et masquait les exceptions de résolution, connexion et TLS. Elle utilise maintenant un délai de dix secondes et conserve le dernier statut/diagnostic pour l'inclure dans l'erreur de démarrage.

Le nettoyage des processus a également été renforcé : arrêt direct du PID détenu par l'orchestrateur, repli sur Stop-Process -Force sous le même compte, attente de fin et vérification de l'état final. Le bootstrap Python temporaire n'est supprimé que si FastAPI a confirmé son arrêt ; en cas d'échec, il est conservé pour diagnostic.

**Correctif commité sur deployment/production-orchestrator :** `6d61cd3`.

**Statut :** correctif publié, mais pas encore retesté localement. La recette précédente a montré que les deux processus pouvaient survivre à la fin de la commande PowerShell ; il faut donc revalider un démarrage complet, une demande d'arrêt par fichier, la libération effective des ports 8000/18443 et le comportement Ctrl+C. La machine de préparation est en WORKGROUP et ne permet pas de qualifier Kerberos/AD. Aucun processus actuellement démarré, fichier de données, certificat ou secret n'a été modifié par ce correctif.

### Compatibilité de la sonde HTTP avec Windows PowerShell 5.1 — 17 décembre 2026

Le premier nouvel essai a échoué avant le démarrage de Kestrel : Windows PowerShell n'avait pas chargé l'assembly .NET Framework `System.Net.Http`, et `New-Object System.Net.Http.HttpClientHandler` a levé une erreur de type introuvable. Le script charge maintenant explicitement l'assembly avec `Add-Type -AssemblyName System.Net.Http` et construit `HttpClientHandler` / `HttpClient` avec `::new()`. Correctif publié : `430c9ac`. La syntaxe et l'exécution locale de ce correctif restent à valider après récupération.


### Tâche de démarrage Windows — recette de l'orchestrateur (17 décembre 2026)

- [x] Recette locale FastAPI + Kestrel HTTPS + YARP : health Gateway HTTP 200, OpenAPI via proxy HTTP 200, FastAPI limité à loopback et Gateway sur le port public configuré.
- [x] Recette Ctrl+C : les ports 8000 et 18443 sont libérés après l'arrêt de l'orchestrateur.
- [x] Corriger l'enregistrement de la tâche pour installer le script de démarrage dans `<InstallRoot>\\scripts` et éviter une dépendance au clone Git de préparation ; copie existante différente préservée et refus explicite.
- [ ] Valider le parseur et le comportement idempotent de `Register-PlanningGenieServerTask.ps1` après récupération.
- [ ] Qualifier le déclenchement AtStartup, le droit « Ouvrir une session en tant que tâche », le chargement DPAPI-CurrentUser sans session interactive et le cycle de vie après redémarrage sur Windows Server membre AD.
- [ ] Décider du compte d'exploitation cible (compte de service de domaine/gMSA ou compte dédié) et adapter la protection des secrets à cette identité ; le DPAPI-CurrentUser actuel ne se transfère pas entre comptes.

La tâche est configurée en niveau `Limited`, sans élévation. L'enregistrement d'une tâche au démarrage et les droits de connexion/ACL peuvent nécessiter une intervention initiale de l'administrateur. La recette locale a été réalisée sur Windows 11 en WORKGROUP et ne valide pas Kerberos, gMSA ni les politiques d'un vrai Windows Server.


### Précontrôles sûrs de la tâche planifiée — 17 décembre 2026

- [x] Déplacer les vérifications DPAPI et d'identité avant toute modification du dossier d'installation.
- [x] Refuser une tâche du même nom déjà existante plutôt que la remplacer avec `-Force`.
- [x] Refuser une copie du script de démarrage dont le hash diffère, sans écrasement.
- [x] Traiter l'annulation de la saisie des identifiants avant toute copie ou création de tâche.
- [ ] Récupérer le correctif, parser le script et valider les branches de refus en mode non destructif.
- [ ] Tester l'enregistrement et l'exécution AtStartup uniquement dans une VM/serveur de recette dédié, avec un compte d'exploitation et un plan de retour arrière.

Correctif publié : `494b24c`. Aucun test d'enregistrement de tâche n'a été exécuté ; aucun dossier `scripts` ni aucune tâche n'a été créé par cette mise à jour distante.


### Contrôle du résultat d'enregistrement de tâche — 17 décembre 2026

- [x] Forcer les erreurs de `Register-ScheduledTask` à interrompre le script (`-ErrorAction Stop`).
- [x] Vérifier la présence de la tâche via `Get-ScheduledTask -ErrorAction Stop` avant tout message de succès.
- [ ] Récupérer et parser le correctif ; valider le chemin de refus sans lancer un enregistrement réel.
- [ ] Tester l'enregistrement réel uniquement sur une VM/serveur de recette autorisé.

Le poste de préparation a renvoyé `0x80070005` et aucune tâche n'existe. Une copie du script de démarrage a été créée dans le dossier de recette et doit être préservée. Correctif publié : `8f552aa`.


### Durcissement ACL du fichier de secrets DPAPI — 17 décembre 2026

- [x] Protéger la DACL du fichier temporaire avant d'y écrire les secrets : compte courant, SYSTEM et Administrateurs uniquement, sans héritage.
- [x] Ajouter au démarrage un contrôle strict de la DACL avant lecture et déchiffrement DPAPI ; refus si héritage, identité supplémentaire, règle de refus ou droits incomplets.
- [ ] Récupérer et parser les deux scripts ; valider sur un nouveau dossier de recette sans toucher aux secrets existants.
- [ ] Tester le refus avec un fichier de recette trop permissif et confirmer qu'aucun serveur ne démarre.
- [ ] Qualifier l'identité de service, DPAPI non interactif et redémarrage sur le véritable Windows Server.

Correctifs publiés sur deployment/production-orchestrator. Le fichier D:\PlanningGenie-Orchestrator-Test\config\secrets.dpapi.json, son certificat, sa base SQLite et ses ACL n'ont pas été modifiés.


### Compatibilité ACL Windows PowerShell 5.1 — 17 décembre 2026

- [x] Remplacer les paramètres `-LiteralPath` non pris en charge par `Get-Acl`/`Set-Acl` par `-Path` dans le provisionnement DPAPI.
- [ ] Récupérer le correctif, parser le script et relancer la création dans le dossier de recette dédié.
- [ ] Contrôler les SID/DACL et le refus au démarrage d'un fichier de recette trop permissif.

Le premier essai s'est arrêté sur l'appel ACL avant l'écriture du fichier final. Aucun secret existant ni installation de test n'a été modifié.


Complément du correctif Windows PowerShell 5.1 : `New-Item` crée le fichier temporaire avec `-Path`. Le parseur seul ne détecte pas les paramètres de cmdlets indisponibles à l'exécution ; la recette doit confirmer l'exécution réelle du provisionnement.


- [x] Harmoniser également le contrôle de DACL du script de démarrage avec `Get-Acl -Path` pour Windows PowerShell 5.1.
- [ ] Tester le contrôle d'acceptation et de refus de DACL sur des fichiers de recette isolés.
