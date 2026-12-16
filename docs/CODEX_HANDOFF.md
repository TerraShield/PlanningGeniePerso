# PlanningGénie — passation exhaustive vers Codex

Document de continuité mis à jour le 16 décembre 2026 à partir de l'historique de travail et du plan de refactoring du dépôt. Il décrit l'état connu, les décisions et les précautions. Le dépôt local est la source de vérité pour le code; GitHub est la source de vérité pour les commits distants. Vérifier les états réels avant toute action.

## 1. Mission et contexte

PlanningGénie est une application interne de planification, construite avec FastAPI et SQLite. L'objectif est de poursuivre le refactoring et d'intégrer les nouveautés développées sur la branche de Benjamin sans remplacer notre socle technique.

Le travail doit rester incrémental, réversible, couvert par des tests et validé par l'utilisateur. L'utilisateur préfère avancer lot par lot, avec une explication claire des modifications et une commande de test locale après chaque lot.

## 2. Dépôt, branches et environnement

- Dépôt : TerraShield/PlanningGeniePerso
- Dossier Windows : D:\Project\PlanningGeniePerso
- Branche active de développement connue : refactor/architecture-maintainability
- Branche de référence : main
- Branche de Benjamin : Benjamin
- La branche de refactoring a été créée depuis main SHA 9af0ec97f4c00d037aca3c254b96bcaa9a6f058a.
- Une PR antérieure (#2) a intégré les fonctionnalités Benjamin antérieures dans main : https://github.com/TerraShield/PlanningGeniePerso/pull/2
- La branche Benjamin est ancienne et divergente de main. Ne pas la fusionner directement.

### Contrôles de démarrage Codex
1. Vérifier pwd, git status --short --branch, git branch --show-current, git log -5 --oneline et git remote -v.
2. Confirmer le dépôt et la branche.
3. Ne pas écraser les changements locaux non commités, fichiers non suivis, scripts ou résultats de benchmark.
4. Ne pas lancer reset, clean, rebase, merge ou push sans autorisation explicite.
5. Avant un pull, examiner et protéger les changements locaux.

## 3. Règles impératives

- Le travail de Benjamin doit s'ajouter au nôtre, pas l'inverse.
- Conserver notre architecture, authentification, base de données, repositories/services, transactions et contrôles de sécurité.
- Ne pas reprendre le backend d'authentification, DB manager ou schéma SQL de Benjamin.
- Ne pas reprendre as_login ni aucun override d'identité côté navigateur. L'identité doit provenir de la session serveur.
- Ne pas ajouter le champ intitule au modèle sans décision explicite : il n'existe pas dans notre DB. Le libellé du type sert d'intitulé. Le champ emplacement existe et doit rester contrôlé par notre liste de lieux autorisés.
- Ne jamais merger, rebaser, supprimer une branche ou pousser vers main sans accord explicite.
- Travailler sur refactor/architecture-maintainability, sauf instruction explicite contraire.
- Ne pas faire de changements opportunistes hors du lot convenu.
- Ne pas modifier/supprimer les fichiers locaux non suivis, scripts ou résultats de benchmark.
- Ne jamais prétendre avoir exécuté les tests sur le PC de l'utilisateur. Rapporter exactement les commandes et résultats réellement exécutés.
- Après chaque lot : résumer fichiers/changements, expliquer les décisions, demander/attendre les tests locaux, puis seulement poursuivre après validation.
- Mettre à jour docs/refactoring-plan.md à chaque lot.
- Le chantier import/export agents, SPA et rationnaire est implémenté en CSV/XLSX. L'Admin peut configurer les horaires et les agents destinataires des notifications depuis son tableau de bord, et envoyer des tests à une adresse saisie. Le planificateur Windows lit ces réglages. Le relais SMTP et l'installation serveur restent à configurer avec l'équipe IT.

## 4. Architecture à préserver

Direction générale : app.py → routers → services → repositories → db.

L'authentification fournit des dépendances transversales aux routeurs. Les services ne doivent pas importer FastAPI, Request, les routeurs ou app.py.

- create_app() est le composition root.
- app.py conserve configuration, lifespan, middleware transversal et assemblage des routeurs.
- Dépendances explicites via Depends, factories et application.state.
- Pas de singleton DB/provider global.
- Sessions côté serveur; cookies et contrôles CSRF/origines préservés.
- Transactions SQLite explicites, notamment connect(immediate=True) pour les écritures concurrentes sensibles.
- Permissions et périmètres d'équipe validés côté serveur.
- Les services encapsulent les cas d'usage; les repositories la persistance; les routeurs le contrat HTTP.

Modules backend déjà présents / extraits :
- services/manager_rationnaire.py
- routers/pages.py
- auth/http_security.py
- routers/auth.py
- auth/dependencies.py
- routers/agent_dashboard.py
- routers/agent_positions.py
- routers/agent_meals.py
- routers/agent_preferences.py
- routers/manager_dashboard.py
- services/manager_access.py
- routers/manager_delegations.py
- routers/manager_decisions.py
- routers/manager_positions.py
- routers/manager_bulk_planning.py
- routers/admin.py (composition)
- routers/admin_common.py
- routers/admin_places.py
- routers/admin_agents.py
- routers/admin_positions.py
- services/admin_csv.py
- services/admin_dashboard.py

Frontend Admin déjà découpé :
- html/admin/js/admin-api.js
- html/admin/js/admin-preferences.js
- html/admin/js/admin-users.js
- html/admin/js/admin-positions.js
- html/admin/js/admin-audit.js
- html/admin/js/admin-places.js
- html/admin/js/admin-data.js
- html/admin/js/admin-csv-import.js

## 5. Infra et déploiement envisagés

- Déploiement cible sur un Windows Server centralisé.
- Pas d'installation de l'application sur les postes utilisateurs : runtime et dépendances embarqués sur le serveur.
- Active Directory disponible; SSO Windows à finaliser.
- HTTPS interne possible; IIS en frontal envisagé.
- Solution envisagée : IIS Windows Authentication en frontal puis FastAPI, tout en conservant les sessions applicatives.
- SQLite sur partage SMB à qualifier soigneusement. Recommandation actuelle : base active sur stockage local serveur et sauvegardes dédiées.
- L'utilisateur pense que le serveur hébergeant PlanningGénie est aussi contrôleur de domaine; cela reste à vérifier.
- Informations infra demandées mais réponse toujours en attente : rôle AD DS/serveur membre, version Windows Server, certificat HTTPS, appartenance des postes au domaine, sessions Windows avec identifiants domaine, auth intégrée Kerberos/NTLM, IIS/reverse proxy, DNS interne, stockage local DB/sauvegardes, droits du compte de service.
- Diagnostic serveur :
  - Get-WindowsFeature AD-Domain-Services
  - Get-CimInstance Win32_ComputerSystem | Select-Object Name, Domain, PartOfDomain, DomainRole
  - nltest /dsgetdc:$env:USERDNSDOMAIN
  - DomainRole 0/1 = poste autonome; 2/3 = serveur membre; 4/5 = contrôleur de domaine.
- Aucun SSO n'a été développé dans les lots décrits ici.

## 6. Historique du refactoring

### Socle / app.py
- app.py est passé d'environ 960 lignes à environ 225 lignes, en devenant le point de composition.
- Extraction sécurité HTTP, pages, auth, dépendances auth, routeurs Agent, routeurs Manager, routeurs Admin.
- Réexports historiques conservés lorsque des tests ou modules importent des symboles depuis les anciens emplacements.
- Attention à l'indentation lors de l'extraction de blocs de routes : une extraction antérieure avait produit une indentation invalide, corrigée ensuite; toujours relire les blocs complets.

### Manager / Admin
- Manager : rationnaire, dashboard, décisions, positions, création groupée, composition séparés.
- Admin : parsing/validation CSV et application transactionnelle extraits; dashboard, lieux, agents/rôles et positions/forçage extraits.
- Les routeurs gardent contrôles d'accès, contrats HTTP et transactions quand c'est leur responsabilité.

### Frontend Admin
- Modules JS extraits par fonctionnalité. Script chargé comme module ES.
- Une revue statique avait détecté l'oubli d'appel de l'initialiseur préférences/navigation; corrigé.
- Anomalie préexistante DEFAULT_ADMIN_TILES non déclarée corrigée dans admin-preferences.js, avec les cinq sections réelles de admin.html.
- Le plan directeur mentionne encore le bootstrap/nettoyage du point d'entrée Admin comme travail à finaliser; vérifier le code réel avant de conclure.

### Anomalie préexistante
- PositionCreateRequest contient une double déclaration de code_type dans routers/agent_positions.py (historique présent dans main et branche refactor). Python/Pydantic retient la dernière déclaration. Ne pas corriger hors lot dédié avec clarification métier et tests.

## 7. Intégration Benjamin — Agent

### Audit
Nouveautés repérées dans les fichiers HTML/JS Benjamin : formulaire de demandes, tableau des positions, calendrier interactif avec création/modification/annulation, endpoints API. Le backend Benjamin n'a pas été repris tel quel, car ses routes/identité et son modèle diffèrent du nôtre.

### Lot Agent A — UI demandes
- Motif obligatoire.
- Validation JS du motif et format date FR.
- Tableau « Mes demandes enregistrées » filtré sur les absences exceptionnelles.
- État vide explicite et cache busting frontend.
- Fichiers principaux : html/agent/partials/tab-demandes.html, html/agent/js/agent-form.js, html/agent/js/agent-positions-table.js, html/agent/agent.html.
- Une regex Unicode a été corrigée en /[\u0300-\u036f]/g.
- L'utilisateur a confirmé les tests à 103 OK après ce lot.

### Lots Agent B1/B2 — modification et annulation
Décision métier confirmée explicitement :
- Un agent titulaire peut modifier directement une position existante, sans nouveau workflow de validation, quel que soit le type.
- Conserver statut et étape courants.
- Préserver l'historique et les décisions déjà enregistrées.
- Ne créer aucune nouvelle étape de validation.
- Annulation logique : position conservée en DB avec statut ANNULE; les étapes encore pending deviennent A_REVOIR; historique des décisions conservé.

Routes :
- PATCH /api/agent/planning/position/{id_position}
- DELETE /api/agent/planning/position/{id_position}?version=...

Sécurité : session serveur, propriété/ownership, CSRF/Origin middleware, version optimiste, connect(immediate=True).
Fichiers : repositories/position_repository.py, services/position_service.py, routers/agent_positions.py, tests transactionnels et HTTP.
Tests utilisateur confirmés à 110 OK, puis lots suivants ont fait monter le total.

### Lot Agent B3 — calendrier interactif
- Création/modification/annulation depuis le calendrier, demi-journées, lieux, motifs, légendes et badges.
- Frontend appelle les endpoints et transmet la version pour modification/annulation.
- Actualisation dashboard après opération.
- Le serveur valide types et lieux; la durée calculée côté navigateur n'est pas transmise.
- Les absences exceptionnelles ne peuvent pas être créées via le calendrier autonome; elles restent dans le parcours « Mes demandes ».
- intitule absent du modèle; libellé du type affiché.
- Garde de type exceptionnel fondée sur EXCEP dans code_type/catégorie : si la nomenclature réelle évolue, vérifier ce garde.
- Une création autonome a été implémentée comme statut VALIDE, sans étapes de validation. Attention : l'utilisateur a confirmé la modification autonome, mais n'a pas explicitement clarifié la règle métier de création autonome. Le code et les tests la traitent actuellement comme directe; si le sujet revient, demander si la création doit elle aussi être immédiate ou suivre un workflow.
- L'utilisateur a confirmé la recette navigateur (« oui c'est bon ») et les tests à 112 OK.

## 8. Intégration Benjamin — Manager

### Audit initial
- Nouveautés Benjamin : KPI agents présents aujourd'hui, édition interactive planning, gestion suppléances, modification rapide collective.
- Notre architecture a déjà la gestion suppléances via routers/manager_delegations.py et écran /dashboard/manager/suppleances; conserver notre implémentation.
- Ne pas reprendre as_login ou substitution d'identité.
- Ne pas ajouter intitule; conserver la validation des lieux.
- Modification rapide Benjamin jugée risquée : suppression complète de positions validées sur la période, raccourcissement de chevauchements puis création de nouvelles positions validées, avec perte possible de l'historique individuel. Ne pas l'intégrer sans redéfinir le comportement métier et les règles de conservation.

### Plan Manager
- M1 KPI agents présents aujourd'hui : implémenté, recette visuelle confirmée.
- M2 édition interactive : création depuis case vide et annulation logique implémentées, tests et recette confirmés.
- M3 suppléances : audit de conservation terminé ; comportement existant conservé et tests de clôture/historique ajoutés.
- M4 modification rapide planning : création groupée avec annulation logique des positions actives chevauchantes, conservation de l'historique et des étapes.
- M5 harmonisation écrans Manager : audit des pages/modules existants réalisé ; retour de la création groupée clarifié, cache-busting actualisé. Recette navigateur non réalisée : l'IAB ne peut pas joindre le loopback et l'inspection native du navigateur échoue ; validation HTTP et tests automatisés disponibles.
- Benjamin Secrétariat : tableau de bord en lecture seule intégré à la session serveur, accès limité au Secrétariat/Admin/vision globale ; `as_login` et la colonne absente `intitule` ne sont pas repris.

### Lot M1 — KPI agents présents aujourd'hui
Implémenté sur refactor/architecture-maintainability.
- routers/manager_dashboard.py calcule present_today_ids sur les positions couvrant la date serveur.
- Jointure positions_administratives / types_positions, limitée aux team_ids de l'équipe effective du titulaire, y compris en suppléance.
- Exclut statuts refusés et annulés (variantes accentuées/non accentuées).
- Trie ORDER BY p.date_debut, p.id_position; la dernière position selon cet ordre est retenue par agent.
- Compte uniquement le code_type normalisé PRESENT.
- Ajoute kpis["presents_aujourd_hui"]; garde kpis["total_equipe"].
- UI : trois cartes KPI, libellé « Agents présents aujourd'hui », affichage ratio présents/effectif, id kpi-presents.
- manager-views.js affiche le ratio; cache busting modules/app en version 4.
- Tests HTTP couvrent positions multiples, présent/stage/mission, refusé/annulé, périmètre d'équipe et suppléance.
- Fichiers : routers/manager_dashboard.py, html/manager/partials/kpis.html, html/manager/js/manager-views.js, html/manager/js/manager-app.js, html/manager/manager.html, tests/test_manager_rationnaire_http.py, docs/refactoring-plan.md.
- Commits notables : c2f6876f641bc68bdc8c7f6bdf8e0e612c809443, 1cd03a7e7bd84447cce0b5260366832ce946e4c0, 3b8a8ffd32ff58d4ada6eae7d59464f37efc2fdd, 37cae6860934af3bc16335d6c8f03f574e680d03, 2d4411d73ec3d8efdccaa2d9aff510e50dbd6032, c855568998e86b898e5e9be3ec24699f4a58825b, b1aca432c88d047c7ec460079ee797631925b328 plus commits de tests.
- Suite complète après M1 communiquée par l'utilisateur : 113 tests OK.
- Recette visuelle M1 confirmée par l'utilisateur : ratio et carte corrects.

## 9. Intégration Benjamin — Secrétariat

- Vue en lecture seule avec filtres mois/service/recherche, vue des agents et positions, absences/missions, prévision rationnaire S+1 et détection de chevauchements.
- Route `GET /api/secretariat/overview` ; autorisation par session serveur et rôle `SECRETARIAT`, `ADMIN`, permission `vue_globale` ou `acces_admin`.
- Route de page `/secretariat`, cohérente avec `default_route` du profil d'authentification.
- Requêtes adaptées au schéma existant : aucune création de colonne, aucun `intitule`, aucune identité en query string.
- Déconnexion par POST protégé CSRF ; rendu échappé des valeurs dynamiques.
- Tests HTTP d'accès, filtre, mois invalide, présence d'anomalies, schéma et chargement des scripts.

## 10. État de validation tests connu

Les tests sont exécutés localement par l'utilisateur (et à l'avenir potentiellement par Codex dans son terminal). Historique communiqué :
- 103 tests OK après de nombreux lots de refactoring et intégration Agent A.
- 106 tests OK lors de B1.
- 110 tests OK après B2.
- 112 tests OK après calendrier Agent.
- 113 tests OK après M1 Manager, puis 118 après M2.
- 119 tests OK après l'audit M3 et l'ajout des tests HTTP de conservation des suppléances ; résultat exécuté par Codex dans le terminal du dépôt.
- 120 tests OK après M4 ; le lot Secrétariat a ensuite ajouté cinq tests HTTP ciblés. Relancer la suite complète avant le merge final.
- 125 tests OK après l'intégration Secrétariat, suite complète exécutée localement.
- 126 tests OK après ajout du contrôle d'authentification obligatoire pour l'API Secrétariat.

Commande habituelle :
python -m unittest discover -s tests -v

Ne pas considérer un lot ultérieur validé simplement parce qu'un ancien total de tests était vert. Relancer après chaque modification.

## 11. Prochaines étapes

### Import / export CSV et XLSX — état au 16 décembre 2026
- Export/import CSV des agents : export Admin implémenté et aller-retour testé ; champs optionnels vides conservés pour les agents existants et rôle AGENT par défaut pour les nouveaux.
- SPA CSV/XLSX : import atomique Admin, exports Admin et Manager, paramètres de mapping grade, migration CBA et modèle SPA assaini implémentés.
- Rationnaire CSV/XLSX : exports Admin tous agents actifs et Manager équipe directe ; import Admin atomique limité aux agents actifs existants, avec rapprochement nom+grade et gestion des exclusions de journée.
- Les données de recette rationnaire valides et invalides sont régénérables avec `tests/fixtures/import_export_kit/generate-rationnaire-fixtures.py`.
- Notifications : `html/admin/js/admin-notifications.js` et `routers/admin_notifications.py` gèrent la configuration Admin ; `jobs/send_scheduled_notification.py` vérifie les horaires chaque minute et envoie selon la configuration ; `scripts/Register-PlanningGenieNotifications.ps1` crée la tâche Windows de vérification. Configuration et limites : `docs/notifications.md`.
- Suite complète après configuration Admin des notifications : 163 tests OK (`python -m unittest discover -s tests -q`), incluant 10 tests de notifications/API Admin. Le mode CLI `--dry-run` fonctionne avec les données fictives ; aucun mail réseau ni tâche enregistrée sur le serveur n'a été testé. La nouvelle interface doit passer une recette visuelle.
- Kit de recette fictif versionné dans `tests/fixtures/import_export_kit/` ; il comprend une base SQLite isolée et des fichiers CSV/XLSX valides et invalides.

M1, M2, M3, M4 et le tableau Secrétariat sont intégrés dans la branche locale. Les suites automatisées passent ; recette visuelle M4/Secrétariat non réalisée dans cet environnement.

M4 applique la décision métier : annuler logiquement les positions actives chevauchantes, conserver les lignes et décisions de validation, passer les étapes en attente à A_REVOIR, puis créer les positions groupées. Une recette navigateur M4 reste à faire.

L'endpoint retourne aussi `cancelled_count` et `cancelled_ids`, en conservant `count` et `ids`. L'interface affiche les nombres créés/annulés et rappelle que l'historique est conservé. Le test HTTP M4 vérifie l'annulation d'une position validée et d'une position en attente, l'étape A_REVOIR, l'audit et la création. Suite complète après M4 : 120 tests OK. Le navigateur intégré ne peut pas accéder au serveur loopback lancé dans la session du dépôt ; le contrôle HTTP de page et les tests automatisés passent.

Terminer la consolidation architecture/contrats et le contrôle final Git. Le merge local vers `main` a été autorisé par l'utilisateur une fois la validation terminée ; ne pas pousser sans demande explicite. La recette visuelle reste une limite documentée : l'environnement navigateur intégré ne rejoint pas le serveur local et le contrôle natif n'a pas pu fournir d'état.

## 12. Liens utiles

- Dépôt : https://github.com/TerraShield/PlanningGeniePerso
- Branche de travail : https://github.com/TerraShield/PlanningGeniePerso/tree/refactor/architecture-maintainability
- Plan directeur : https://github.com/TerraShield/PlanningGeniePerso/blob/refactor/architecture-maintainability/docs/refactoring-plan.md
- PR antérieure #2 : https://github.com/TerraShield/PlanningGeniePerso/pull/2

Le plan directeur docs/refactoring-plan.md reste la feuille de route opérationnelle détaillée. Ce document est la passation de contexte et des décisions. En cas de divergence, vérifier le code et les commits; demander à l'utilisateur en cas d'ambiguïté métier.

## 13. Prompt de démarrage conseillé pour Codex

Tu reprends le projet PlanningGénie. Lis intégralement docs/CODEX_HANDOFF.md et docs/refactoring-plan.md. La branche main contient M1–M4, le tableau Secrétariat adapté, les échanges agents, SPA et rationnaire CSV/XLSX. Lis docs/validation.md pour le dernier résultat des tests. Protège les fichiers locaux non suivis et les résultats de benchmark ; ne pousse pas sans demande explicite.
