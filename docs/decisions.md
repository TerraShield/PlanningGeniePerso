# Décisions et état de l'architecture — PlanningGénie

Dernière mise à jour : 18 décembre 2026  
Branche de référence : \`main\`

Ce document sépare les décisions matérialisées dans le code, les validations réalisées et les points encore à qualifier. La présence d'un composant dans le dépôt ne signifie pas que son exploitation en production est validée.

## 1. Architecture applicative

- Application web centralisée : les utilisateurs accèdent à PlanningGénie depuis leur navigateur.
- Les postes clients n'installent aucun runtime Python, .NET ou paquet applicatif.
- FastAPI sert l'interface et l'API ; la Gateway ASP.NET Core/Kestrel est le point d'entrée de production et utilise YARP pour relayer vers FastAPI.
- En production, FastAPI écoute sur \`127.0.0.1:8000\` et la Gateway est seule exposée sur le réseau.
- En développement, Gateway et FastAPI fonctionnent sur localhost, respectivement sur les ports 8443 et 8000, avec authentification simulée explicitement activée.
- Le code conserve une séparation entre routeurs, services, repositories, authentification et accès aux données.

## 2. Identité des agents et authentification

### Décision

L'identité de connexion est le compte Windows professionnel. PlanningGénie ne gère pas de mot de passe utilisateur distinct.

### Mise en œuvre

1. L'administrateur importe la fiche agent depuis un CSV, avec le login Windows dans \`agents.login_windows\`.
2. Le compte Windows doit exister indépendamment dans Active Directory.
3. La Gateway authentifie le principal Windows avec Negotiate.
4. La Gateway retire les en-têtes d'identité du client et signe le login authentifié avec HMAC-SHA256.
5. FastAPI vérifie la signature, l'audience, l'horodatage et le nonce à usage unique.
6. FastAPI retrouve l'agent actif et crée une session applicative ; les rôles et permissions sont lus en base.

L'import CSV ne crée pas de compte AD et ne confère pas d'accès Windows. Un compte inconnu ou désactivé dans PlanningGénie est refusé. Les détails sont dans [agent-identity-and-csv.md](agent-identity-and-csv.md).

### Limites

Le code Gateway/Negotiate et le fournisseur HMAC sont présents. Les essais de production avec SPN, Kerberos/NTLM, navigateurs du domaine et compte de service restent à réaliser sur l'infrastructure cible. Le mode d'identité simulée n'est jamais un mécanisme de production.

## 3. Sécurité des sessions et des requêtes

- Jetons de session aléatoires, conservés sous forme de hash en base.
- Cookie de session HttpOnly, SameSite=Lax et Secure en HTTPS.
- Expiration après 30 minutes d'inactivité et durée absolue maximale de 8 heures.
- Révocation à la déconnexion.
- Vérification Origin pour les mutations et jeton CSRF séparé.
- Autorisations et périmètres métier contrôlés côté serveur.
- Assertion HMAC réservée à la connexion initiale ; les requêtes suivantes utilisent la session PlanningGénie.

Le HMAC sécurise le canal d'identité Gateway-vers-FastAPI. Il ne remplace pas l'authentification Windows initiale.

## 4. Stockage SQLite

Le gestionnaire de connexions applique actuellement :
- \`journal_mode=DELETE\` ;
- \`synchronous=FULL\` ;
- \`foreign_keys=ON\` ;
- \`busy_timeout=15000\` ms ;
- transactions immédiates pour certaines opérations de lecture-modification-écriture.

La base active est prévue sur un disque local NTFS du serveur. SMB peut être utilisé pour les sauvegardes, mais la base active sur partage réseau n'est pas qualifiée. Un seul worker Uvicorn est retenu tant que les tests de concurrence et le stockage atomique des nonces ne justifient pas un changement.

SQLite a été retenu pour simplifier le déploiement centralisé et éviter un service de base de données supplémentaire. Ce choix devra être réévalué si la charge d'écriture, la haute disponibilité ou le nombre de serveurs évolue.

## 5. Import/export des agents

L'import Admin accepte plusieurs CSV dans une opération atomique, valide les références et écrit une entrée d'audit. Le login Windows importé est la clé de correspondance avec l'identité authentifiée. L'import ne crée aucun compte de domaine.

## 6. Notifications e-mail

La configuration SMTP/Exchange est gérée dans l'espace Admin. Les paramètres sont enregistrés en base dans la configuration système ; le mot de passe est protégé par DPAPI et n'est jamais renvoyé au navigateur. Le code prévoit un relais Exchange interne, avec authentification facultative selon la politique du relais.

La génération des messages, les pièces jointes, le test d'envoi et le déclenchement planifié sont implémentés. Les tests utilisent un transport simulé ; le relais Exchange réel et le cycle complet sur le serveur cible restent à qualifier.

## 7. Développement et livraison

Le workflow GitHub Actions \`.github/workflows/publish-dev-bundle.yml\` construit un bundle Windows x64 lors d'un tag \`dev-bundle-*\` ou d'un lancement manuel. Il prépare le Python portable, publie la Gateway .NET en autonome, assemble le projet et exécute les contrôles du bundle. Le ZIP est attaché à une Release lorsque le workflow est déclenché par un tag.

La Release \`dev-bundle-1.0.1\` a été construite avec succès et validée sur une VM Windows : test de portabilité, health check Gateway, initialisation SQLite, migrations 0001 à 0006, démarrage des deux composants et affichage navigateur confirmés.

Cette livraison est un environnement de développement local, pas un package de production. Elle n'embarque ni base métier, ni secret, ni certificat de production.

## 8. État de validation et prérequis de production

La validation du bundle local ne couvre pas :
- l'authentification réelle depuis des postes membres du domaine ;
- Kerberos, SPN, NTLM et politiques de navigateur ;
- certificat HTTPS et chaîne de confiance ;
- DPAPI et ACL dans le contexte du compte d'exploitation cible ;
- tâche de démarrage non interactive et reprise après redémarrage ;
- sauvegarde/restauration, charge réelle et relais Exchange.

Le détail des essais et des résultats datés est dans [validation.md](validation.md). Les blocages d'infrastructure sont suivis dans [REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md](REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md).

## 9. Règle de statut

Les documents historiques et les résultats de branches antérieures ne doivent pas être présentés comme l'état actuel de \`main\`. Pour toute nouvelle validation, préciser la date, le commit ou la version testée, l'environnement et le périmètre exact.
