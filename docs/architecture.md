# Architecture technique actuelle

Dernière mise à jour : 15 décembre 2026  
Référence : branche `main`

## Vue d'ensemble

PlanningGenie est une application web centralisée. Le navigateur charge les pages HTML/JavaScript et échange avec une API FastAPI hébergée sur le serveur. Les postes utilisateurs n'ont pas à exécuter Python ni à ouvrir directement la base SQLite.

```text
Navigateur utilisateur
        |
        | HTTPS / API HTTP
        v
Serveur applicatif Windows
  - FastAPI (`app.py`)
  - pages et ressources statiques (`html/`)
  - authentification et sessions (`auth/`)
  - routes métier (`routers/`)
  - règles métier (`services/`)
  - accès aux données (`repositories/`)
  - gestion des connexions (`db/connection.py`)
        |
        v
Base SQLite de PlanningGenie
        |
        +---- Sauvegardes vers stockage séparé / partage SMB
```

Le schéma est conceptuel : il ne représente pas une configuration de production déjà déployée.

## Organisation du code

| Répertoire / fichier | Responsabilité |
|---|---|
| `app.py` | Fabrique d'application `create_app()`, configuration, middleware HTTP/CSRF, routes communes et assemblage des routeurs |
| `auth/` | Contrat du fournisseur d'identité, fournisseur de développement, gestion des sessions et résolution Windows |
| `routers/` | Endpoints HTTP Agent, Admin, Manager et suppléances |
| `services/` | Règles métier, validation des positions, contrôle des accès Manager, échanges de fichiers et notifications |
| `repositories/` | Accès SQL aux entités et sessions |
| `db/` | Gestionnaire de connexions SQLite et transactions |
| `SQL/` | Schéma initial, moteur de migration et migrations versionnées |
| `jobs/` | Tâches planifiées, notamment l'orchestration des notifications e-mail |
| `html/` | Pages, scripts et fragments d'interface |
| `tests/` | Tests unitaires et tests HTTP via une base SQLite temporaire |
| `bench/` | POC de charge HTTP isolé |
| `docs/` | Décisions, architecture, validations et consignes d'exploitation |

## Cycle d'une requête authentifiée

1. Le navigateur appelle l'API avec le cookie de session.
2. `get_current_agent` valide la session via le service et le repository de sessions.
3. Le compte Agent actif est relu en base.
4. Les routeurs et services appliquent les autorisations métier côté serveur.
5. Le gestionnaire de connexions ouvre une connexion SQLite limitée à la requête / opération, configure les PRAGMA et ferme la connexion à la sortie du contexte.
6. Pour les mutations, le middleware vérifie l'origine ; les requêtes authentifiées doivent également présenter le jeton CSRF attendu.

Les droits affichés dans l'interface améliorent l'expérience utilisateur, mais ne constituent jamais la seule barrière d'autorisation.

## SQLite : configuration actuelle

La configuration appliquée par `DatabaseConnectionManager` est `journal_mode=DELETE`, `synchronous=FULL`, `foreign_keys=ON` et `busy_timeout=15000` ms. Certaines opérations utilisent `BEGIN IMMEDIATE` afin de réserver le verrou d'écriture avant la séquence de lecture et de modification.

Le code actuel ne configure pas WAL. Toute modification du mode journal doit être accompagnée d'une décision documentée, d'une sauvegarde et de tests de concurrence / récupération sur la cible exacte.

La recommandation actuelle est une base active sur disque local du serveur applicatif. Le partage Windows/SMB peut servir aux sauvegardes. Une base active sur SMB reste un scénario à qualifier sur l'infrastructure réelle et n'est pas considéré comme validé par le seul fait que le volume soit NTFS.

## Authentification

L'application sépare l'identité fournie par l'environnement (`IdentityProvider`) de la session applicative. Le fournisseur de développement est strictement conditionné à un environnement de développement, à une option explicite et à une origine loopback.

Le fournisseur Windows de production n'est pas encore validé en conditions réelles. La cible de POC est une passerelle ASP.NET Core/Kestrel autonome utilisant Windows Negotiate/Kerberos, sans IIS. Kestrel terminera HTTPS et relaiera vers FastAPI lié à `127.0.0.1`. Un assertion signé sera vérifié par un `IdentityProvider` dédié ; les en-têtes d'identité fournis par le navigateur seront supprimés. Le runtime .NET sera embarqué dans le package (*self-contained*) et ne nécessitera pas d'installation sur le serveur. Le SPN, le compte de service, la version Windows Server et le comportement des navigateurs restent à valider.

## Principes de déploiement

- Un point d'entrée applicatif central, exposé uniquement via HTTPS sur le réseau autorisé.
- Pas de connexion directe des postes utilisateurs au fichier SQLite.
- Un seul processus applicatif propriétaire de la base active tant que le modèle de déploiement SQLite n'a pas été explicitement validé pour davantage de workers.
- Compte de service Windows dédié avec droits minimaux sur la base, les journaux et les sauvegardes.
- Sauvegardes testées et restaurables, distinctes de la base active.
- Aucun secret, identifiant SMB ou chemin personnel dans le dépôt.
- Packaging autonome à valider sur une machine Windows propre ; ne pas supposer qu'il est déjà finalisé.

## Cible de déploiement portable Windows Server

La cible proposée est détaillée dans [deployment-portable.md](deployment-portable.md). Le partage `P:\\PlanningGenie` fournit le lanceur `index.html`, qui redirige vers l'origine HTTPS de FastAPI ; il ne sert pas directement les appels API et ne contient pas la base active. FastAPI, son runtime Python embarqué et SQLite résident sur le serveur Windows membre du domaine. SQLite reste sur disque local NTFS. Le backend sera lancé par un mécanisme Windows natif, avec un compte de service dédié. L'authentification AD réelle reste à prototyper : l'identité du processus Python ne représente pas celle du navigateur.
