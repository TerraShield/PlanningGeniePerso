# Architecture technique de PlanningGénie

Dernière mise à jour : 18 décembre 2026  
Branche de référence : \`main\`

## Vue d'ensemble

PlanningGénie est une application web centralisée. Les postes utilisateurs n'installent aucun composant applicatif : ils utilisent un navigateur. En production, la Gateway ASP.NET Core/Kestrel est le point d'entrée HTTPS ; FastAPI et SQLite restent sur le serveur.

\`\`\`text
Poste utilisateur
  Navigateur + compte Windows du domaine
          |
          | HTTPS / Windows Negotiate
          v
Serveur applicatif Windows
  Gateway ASP.NET Core / Kestrel + YARP
  - authentification Windows
  - suppression des en-têtes d'identité entrants
  - assertion d'identité HMAC pour le backend
          |
          | HTTP sur loopback : 127.0.0.1:8000
          v
  FastAPI / Uvicorn (un worker dans la configuration actuelle)
  - vérification HMAC et anti-rejeu
  - sessions applicatives, rôles et autorisations
  - pages HTML / CSS / JavaScript
          |
          v
  SQLite sur disque local du serveur
\`\`\`

Ce schéma décrit l'architecture cible de production implémentée dans le code. Il ne signifie pas que l'infrastructure Active Directory, Kerberos, HTTPS et Windows Server a été qualifiée sur le site de production.

En développement, Gateway et FastAPI écoutent uniquement sur localhost : Gateway sur \`127.0.0.1:8443\`, FastAPI sur \`127.0.0.1:8000\`. L'authentification simulée est explicitement activée par le lanceur de développement et ne doit pas être utilisée en production.

## Organisation du code

| Répertoire / fichier | Responsabilité |
|---|---|
| \`app.py\` | Composition de FastAPI, configuration, cycle de vie, middleware Origin/CSRF et assemblage des routeurs |
| \`auth/\` | Fournisseurs d'identité, vérification HMAC, sessions, cookies et dépendances d'authentification |
| \`routers/\` | Contrats HTTP et contrôle d'accès des espaces Agent, Admin, Manager et secrétariat |
| \`services/\` | Règles métier, imports/exports, notifications et opérations applicatives |
| \`repositories/\` | Requêtes SQL et persistance des agents et sessions |
| \`db/\` | Connexions, transactions et configuration SQLite |
| \`SQL/\` | Schéma initial, migrations versionnées et initialisation de base |
| \`jobs/\` | Exécution des notifications planifiées |
| \`html/\` | Interfaces HTML, CSS, JavaScript et fragments |
| \`deployment/gateway/\` | Passerelle ASP.NET Core, authentification Windows et proxy YARP |
| \`deployment/scripts/\` | Préparation, tests, démarrage et arrêt des environnements |
| \`tests/\` | Tests unitaires et HTTP sur des bases temporaires |
| \`docs/\` | Architecture, décisions, validation et consignes d'exploitation |

## Authentification et rattachement d'un agent

L'import CSV Admin enregistre l'agent et son identifiant Windows dans \`agents.login_windows\`. Il ne crée pas de compte Active Directory, ne définit aucun mot de passe et ne prouve pas l'identité de la personne.

En production, le parcours est le suivant :

1. L'agent ouvre l'URL HTTPS depuis son poste et son compte Windows professionnel.
2. La Gateway authentifie le principal Windows avec ASP.NET Core Negotiate (Kerberos ou NTLM selon la configuration et la politique du domaine).
3. Pour \`POST /api/auth/login\`, la Gateway supprime les en-têtes d'identité fournis par le navigateur, puis crée une assertion HMAC-SHA256 comprenant l'identifiant authentifié, l'audience, un horodatage et un nonce.
4. FastAPI vérifie la signature, l'audience, la fenêtre temporelle et la consommation unique du nonce. Les nonces consommés sont conservés dans SQLite pour résister au redémarrage du processus.
5. Le login Windows est normalisé puis recherché dans \`agents.login_windows\`. Le compte doit exister et être actif.
6. FastAPI crée une session applicative opaque, stockée sous forme de hash, et renvoie les cookies de session et CSRF.
7. Les requêtes suivantes utilisent la session PlanningGénie ; les autorisations sont relues et appliquées côté serveur.

Un login Windows absent ou un agent inactif est refusé. Les rôles et permissions proviennent de la fiche agent en base, jamais d'un rôle envoyé par le navigateur. Les détails et limites de l'import sont décrits dans [Identité des agents et import CSV](agent-identity-and-csv.md).

## Cycle d'une requête après connexion

1. Le navigateur envoie le cookie de session.
2. \`get_current_agent\` valide la session et retrouve l'agent actif associé.
3. Les routeurs et services vérifient les rôles, permissions et périmètres métier côté serveur.
4. Pour les mutations, le middleware vérifie l'origine autorisée et le jeton CSRF.
5. Le gestionnaire ouvre et ferme la connexion SQLite dans le contexte de l'opération.

L'interface peut masquer des actions non autorisées pour améliorer l'expérience, mais ce masquage n'est jamais considéré comme une protection d'accès.

## Sessions et protections HTTP

- Jeton de session aléatoire ; seul son hash est conservé en base.
- Cookie de session \`HttpOnly\`, \`SameSite=Lax\`, \`Secure\` en HTTPS.
- Expiration après 30 minutes d'inactivité, avec une durée absolue maximale de 8 heures.
- Révocation à la déconnexion et invalidation des sessions expirées.
- Contrôle de l'en-tête Origin sur les requêtes mutantes.
- Jeton CSRF séparé exigé pour les mutations authentifiées.
- Le backend n'est pas exposé sur le réseau : il écoute sur loopback derrière la Gateway.

## SQLite : configuration actuelle

Le gestionnaire SQLite applique \`journal_mode=DELETE\`, \`synchronous=FULL\`, \`foreign_keys=ON\` et \`busy_timeout=15000\` ms. Certaines écritures utilisent \`BEGIN IMMEDIATE\`.

La base active est prévue sur un disque local NTFS du serveur applicatif. Le partage SMB peut accueillir des sauvegardes, mais n'est pas retenu pour la base active sans campagne de qualification spécifique. Le code actuel ne configure pas WAL. Le nombre de workers ne doit pas être augmenté sans tests de concurrence et réexamen du stockage des nonces/session.

## Développement et distribution

Le dépôt fournit un bundle de développement autonome publié par GitHub Actions. La version \`dev-bundle-1.0.1\` a été construite, contrôlée puis extraite sur une VM Windows : le test du bundle a validé Python portable et le point de santé Gateway ; le démarrage a initialisé SQLite et appliqué les migrations 0001 à 0006 ; l'utilisateur a confirmé l'affichage de l'application dans le navigateur.

Ce résultat valide le parcours local de développement, pas l'authentification AD réelle, Kerberos, le certificat de production, le relais Exchange ni le déploiement Windows Server. Voir [Guide de développement](development.md), [État des validations](validation.md) et [Points restants de production](REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md).

## Principes de déploiement à préserver

- Un seul point d'entrée réseau : Gateway HTTPS.
- FastAPI lié à \`127.0.0.1:8000\`, non exposé aux postes.
- Aucun agent ou runtime applicatif à installer sur les postes utilisateurs.
- SQLite active sur disque local du serveur ; sauvegardes séparées et restaurables.
- Secrets, certificats et configuration machine hors du dépôt.
- Compte d'exploitation à privilèges minimaux et ACL vérifiées.
- Pas de dépendance Internet en fonctionnement de production.
- Ne pas déclarer la production prête avant la qualification AD, Kerberos/NTLM, certificat, compte de service, pare-feu, sauvegarde/restauration et charge.
