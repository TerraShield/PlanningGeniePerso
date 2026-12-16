# Décisions et état d'architecture — PlanningGenie

Dernière mise à jour : 16 décembre 2026  
Branche de référence : `main`

Ce document distingue les décisions déjà matérialisées dans le code, les choix d'exploitation retenus comme cible et les points qui restent à valider avant la mise en production.

## 1. Architecture applicative retenue

- Application web centralisée : les utilisateurs accèdent à PlanningGenie depuis leur navigateur.
- Le serveur applicatif héberge FastAPI et sert les fichiers HTML/JavaScript.
- Aucun runtime Python ni dépendance applicative n'est à installer sur les postes utilisateurs.
- Le code est organisé autour de `create_app()`, avec injection des dépendances d'infrastructure via `application.state`. Les tests peuvent fournir une base isolée et un fournisseur d'identité factice.
- Les accès SQLite passent par `DatabaseConnectionManager`; chaque contexte ouvre et ferme sa connexion et valide ou annule sa transaction.
- Les fonctionnalités sont séparées entre routes, services, repositories, authentification et interface web.

## 2. Stockage SQLite et partage Windows

### Configuration réellement appliquée par le code

Le gestionnaire SQLite (`db/connection.py`) applique actuellement :

- `journal_mode=DELETE` (et vérifie que le mode obtenu est bien DELETE) ;
- `synchronous=FULL` ;
- `foreign_keys=ON` ;
- `busy_timeout=15000` ms ;
- délai de connexion de 15 secondes ;
- `BEGIN IMMEDIATE` pour les opérations qui doivent réserver le verrou d'écriture avant une séquence lecture-vérification-écriture.

**Important :** le code actuel n'utilise pas WAL. Ne pas documenter WAL comme configuration active ni changer le mode sans campagne de tests et décision explicite.

### Cible d'exploitation

La cible privilégiée reste un serveur applicatif centralisé sous Windows Server. Le stockage de fichiers de l'environnement repose sur un serveur Windows / NAS avec NTFS.

La recommandation prudente est de conserver la base active sur un disque local du serveur applicatif et d'utiliser le partage SMB pour les sauvegardes et les fichiers qui ne sont pas la base SQLite active. Le fait que le partage soit formaté en NTFS ne suffit pas, à lui seul, à garantir que les primitives de verrouillage et de durabilité attendues par SQLite sont correctement relayées par SMB.

Si l'exploitation impose de placer la base active sur le partage SMB, cela reste conditionné à un test représentatif sur l'infrastructure réelle : plusieurs processus, plusieurs postes clients, pertes de connexion, verrouillages, intégrité et récupération après arrêt brutal. Aucun résultat de benchmark ne doit être extrapolé à un autre NAS, serveur SMB, réseau ou paramétrage.

### Règles de sécurité des données

- Ne jamais exécuter les benchmarks sur la base métier.
- Utiliser une base et un répertoire de test dédiés.
- Faire une sauvegarde vérifiée avant toute migration de la base réelle.
- Ne jamais écraser une sauvegarde existante ; créer des noms horodatés.
- Ne pas commiter de chemin réseau privé, secret ou identifiant SMB.

## 3. Authentification et sécurité HTTP

### Déjà présent dans le code

- Interface `IdentityProvider` pour découpler l'identité Windows du mécanisme applicatif.
- Fournisseur de test activable uniquement en développement, avec `APP_ENV=development`, `APP_ENABLE_TEST_LOGIN=true` et une origine locale loopback.
- Sessions applicatives opaques, stockées sous forme de hash en base, avec expiration et révocation.
- Cookie de session `HttpOnly`, cookies `Secure` par défaut et `SameSite=Lax`.
- Contrôle de l'origine pour les mutations HTTP ; jeton CSRF séparé vérifié pour les mutations authentifiées.
- L'identité ne peut pas être remplacée par un paramètre libre fourni par le navigateur.
- Les routes Manager relisent les rôles et permissions côté serveur ; les contrôles d'interface ne remplacent pas l'autorisation backend.
- Les sorties de tableau Agent ont fait l'objet d'une correction contre l'injection HTML : les valeurs issues des données sont insérées avec `textContent` et les nœuds sont construits explicitement.

### À finaliser avant production

Le fournisseur d'identité Windows réel (SSPI / Kerberos / NTLM, ou frontal IIS avec authentification Windows) n'est pas encore validé sur le serveur cible depuis un second poste. Le mode de test local n'est pas un mécanisme d'authentification de production.

Il reste à réaliser un POC sur l'environnement Windows cible, à définir le canal de confiance entre le frontal éventuel et FastAPI et à vérifier la configuration navigateur / DNS / HTTPS / Intranet. Ne jamais faire confiance à un en-tête d'identité directement accessible depuis le réseau.

## 4. Fonctionnalités présentes sur main

### Agent

- Tableau de bord et planning individuel.
- Saisie et suivi des positions administratives.
- Préférences de couleurs personnelles par type de position.
- Déclaration des exclusions de repas / non-mangeant.
- Affichage des informations de session et raccourci vers l'espace Manager lorsque les droits le permettent.

### Manager

- Dashboard d'équipe et navigation hebdomadaire.
- Consultation et traitement des demandes : validation, refus, modification et suppression selon les droits.
- Transfert de positions et opérations groupées.
- Gestion des suppléances, avec droits de validation et de planning séparés, contrôle des chevauchements et historique.
- Effectif rationnaire de la semaine S+1, du lundi au vendredi, avec les règles métier décrites dans le code et les tests.

### Admin

- Dashboard d'administration.
- Gestion des lieux autorisés.
- Mise à jour des rôles et permissions.
- Forçage encadré de positions.
- Import/export CSV des agents avec contrôles de format et application transactionnelle ; l'import Admin accepte plusieurs fichiers en une opération atomique.
- Import/export SPA en CSV et XLSX, avec correspondance configurable des catégories de grade et import Admin multi-fichiers atomique.
- Import/export du rationnaire en CSV et XLSX, avec import atomique et périmètres Admin/Manager ; l'import Admin accepte plusieurs fichiers en une opération atomique. Les exports CSV et XLSX couvrent une seule semaine (semaine suivante) ; les imports restent compatibles avec les anciens fichiers sur deux semaines.
- Configuration Admin des notifications e-mail, des destinataires et des horaires ; envoi SMTP et tâche Windows planifiée à configurer sur le serveur cible.

Le périmètre exact des routes et de l'interface doit être vérifié dans le code courant avant toute extension. Les fonctionnalités non terminées ou seulement esquissées dans une ancienne branche ne sont pas considérées comme disponibles.

## 5. Schéma et migrations

- Le schéma initial est dans `SQL/BDD.sql`.
- Le mécanisme de migration est dans `SQL/migrate.py`, avec les scripts versionnés dans `SQL/migrations/`.
- Les migrations doivent être appliquées dans l'ordre et testées sur une copie de la base.
- `CREATE TABLE IF NOT EXISTS` rend certaines créations réexécutables mais ne remplace pas une migration de structure.
- La création de la table des préférences de couleurs est également assurée au démarrage pour compatibilité avec les bases existantes ; ce point devra être harmonisé avec la stratégie de migrations avant un gel de schéma.

## 6. Tests et état de validation

Le dépôt contient une suite automatisée sous `tests/` couvrant notamment :

- contrats HTTP d'authentification, sessions, cookies, CSRF et origines ;
- injection des dépendances de l'application ;
- transactions et concurrence de positions ;
- migrations de schéma ;
- exclusions de repas ;
- autorisations Manager et suppléances ;
- effectif rationnaire ;
- endpoints Admin ;
- sécurité du tableau de positions Agent.

Dernière validation communiquée le 16 décembre 2026 : **164 tests réussis**. Le détail du périmètre, de la recette et des validations encore nécessaires est tenu à jour dans [`validation.md`](validation.md) ; relancer la suite après chaque modification. Ce résultat est une validation locale rapportée, pas une preuve d'exécution par une CI GitHub.

## 7. Points restant à traiter avant production

1. Valider le fournisseur d'identité Windows réel sur le serveur cible et depuis plusieurs postes.
2. Confirmer l'hébergement de la base active sur disque local ou, si le partage SMB est impératif, terminer les tests de qualification sur l'infrastructure exacte.
3. Définir les sauvegardes, leur rétention et un exercice réel de restauration.
4. Définir HTTPS, nom DNS, certificat, frontal éventuel et règles de pare-feu.
5. Définir le compte de service Windows, les droits NTFS et le démarrage / redémarrage du service.
6. Valider le mécanisme de notifications et les paramètres fournis par l'établissement.
7. Valider le packaging et l'installation sur une machine Windows propre, sans dépendance sur les postes utilisateurs.
8. Tester les migrations sur une copie récente de la base métier, avec sauvegarde préalable.

## 8. Historique de la baseline initiale

La baseline du 13 décembre 2026 a été réalisée sur l'ancienne branche `feature/server-architecture`. Elle documentait une étape précoce : compilation syntaxique et premiers contrôles d'une base temporaire. Ses constats sur l'absence de tests et de manifeste de dépendances sont historiques et ne décrivent plus l'état actuel du dépôt.

La branche de référence est désormais `main`. Les informations opérationnelles et les validations récentes de ce document prévalent sur cette baseline historique.

## 9. Cible portable Windows Server — 16 décembre 2026

- **Décision de cadrage :** conserver FastAPI et SQLite ; aucun Python ni paquet applicatif ne sera installé sur les postes. Python et les dépendances seront embarqués dans le package serveur.
- **Parcours utilisateur :** ouverture de `P:\\PlanningGenie\\index.html`, puis navigation vers l'application HTTPS centrale. Le partage n'héberge pas la base active et le navigateur n'accède jamais directement à SQLite.
- **Hébergement :** Windows Server membre du domaine AD ; HTTPS accessible sur le réseau interne ; IIS non prévu à ce stade. Le backend sera exécuté sous un compte de service et démarré par un mécanisme natif Windows.
- **Stockage :** SQLite sur disque local NTFS. Le mode journal actuel DELETE et les paramètres actuels restent inchangés jusqu'à qualification.
- **Concurrence :** un worker initial ; charge de plus de 50 utilisateurs à mesurer. La validation de capacité n'est pas acquise par la seule présence de SQLite.
- **Authentification :** le fournisseur Windows actuel basé sur l'identité du processus n'est pas adapté au serveur central. La cible est une passerelle ASP.NET Core/Kestrel avec Negotiate/Kerberos et assertion signé vérifié par FastAPI via `IdentityProvider`.
- **Détails, arborescence cible, critères d'acceptation et questions IT :** [deployment-portable.md](deployment-portable.md).
- **Non décidé :** URL HTTPS finale, DNS/IP, port, format du certificat, stratégie de sauvegarde, runtime Python exact et mécanisme de surveillance/redémarrage.


### Profils de déploiement Windows Server — 16 décembre 2026

- [x] Ajouter un catalogue de profils x64 pour Windows Server 2016, 2019, 2022 et 2025.
- [x] Ajouter `deployment/scripts/Get-PlanningGenieDeploymentProfile.ps1` : détection du build Windows Server, refus des systèmes clients / versions inconnues / architectures non x64, sortie objet et export JSON facultatif.
- [x] Ajouter `-TargetVersion` pour simuler un profil pendant les tests sur une machine de préparation ; ce paramètre ne doit pas être utilisé pour contourner la détection sur le serveur de production.
- **Socle initial commun :** Python 3.14, .NET 10 (`net10.0`), publication autonome `win-x64`. Chaque version Windows possède son identifiant de profil, même si les paramètres de runtime sont identiques au démarrage.
- **Qualification en attente :** le profil sélectionné ne prouve pas la compatibilité des dépendances natives, du navigateur, de Negotiate/Kerberos, du SPN ou du certificat. Une recette sur le Windows Server cible reste obligatoire.
- Le script de détection ne modifie ni le système, ni le registre, ni les services, ni le pare-feu. Il ne lance pas encore l'application.


### Validation du lot P2 — 16 décembre 2026

Le runtime Python 3.14.11 x64 construit avec le profil simulé Windows Server 2022 a été testé avec un PATH système minimal et sans variables Python externes. Les imports applicatifs et la commande Uvicorn ont réussi. Cette validation porte sur le package exécuté depuis Windows 11 ; elle ne qualifie pas encore Windows Server 2022.

### Décision d'architecture — passerelle AD

La cible reste ASP.NET Core/Kestrel en point d'entrée HTTPS, authentification Windows Negotiate et reverse proxy YARP vers FastAPI lié à `127.0.0.1`. La passerelle supprimera les en-têtes d'identité clients et transmettra une assertion HMAC à durée de vie courte ; FastAPI vérifiera signature, destination, horodatage et anti-rejeu via un `IdentityProvider` dédié. Le secret partagé sera fourni par configuration protégée hors dépôt. Aucun login ne sera inféré du compte de service et aucun header libre ne sera accepté.

La publication .NET sera autonome `win-x64` : le runtime .NET sera inclus au package, mais le SDK sera requis sur la machine de préparation. La compatibilité de chaque version Windows Server et le comportement Kerberos/SPN restent à tester sur les serveurs cibles.

### Résultat P3.4 — session applicative derrière la passerelle

Le test local de bout en bout confirme que Kestrel/YARP transmet le cookie de session à FastAPI après le login initial : cookie valide = HTTP 200 et profil agent ; absence de cookie et cookie falsifié = HTTP 401 côté FastAPI ; login sans identité Windows = HTTP 401 côté Kestrel. L'authentification Windows est donc requise à l'établissement de la session, tandis que FastAPI reste l'autorité pour les sessions, rôles et permissions des appels suivants. Cette validation utilise le mode d'identité fictive en loopback et ne remplace pas la recette Negotiate/Kerberos sur le domaine et le Windows Server réels.
