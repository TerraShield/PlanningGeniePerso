# Déploiement portable sur Windows Server

Dernière mise à jour : 18 décembre 2026

## Objet et statut

Ce document décrit l'architecture de production visée par PlanningGénie et les conditions à réunir avant sa mise en service. Les composants Gateway et FastAPI sont présents dans le dépôt. Le bundle autonome de développement a été construit et validé sur une VM Windows.

**La production n'est pas encore qualifiée.** Une validation sur localhost ou une VM de développement ne prouve pas le fonctionnement d'Active Directory, de Kerberos/NTLM, du certificat, du compte de service, du pare-feu ou de l'orchestrateur au sein du domaine cible.

## 1. Architecture cible

- Les utilisateurs ouvrent PlanningGénie depuis un navigateur, sur le réseau interne.
- La Gateway ASP.NET Core/Kestrel est le seul point d'entrée exposé ; elle termine HTTPS et utilise Windows Negotiate.
- YARP relaie les requêtes vers FastAPI sur \`127.0.0.1:8000\`.
- FastAPI vérifie l'assertion d'identité HMAC créée par la Gateway lors de la connexion initiale.
- FastAPI sert l'interface web, les API et les règles métier.
- SQLite est stockée sur un disque local NTFS du serveur applicatif.
- Aucun agent, Python, .NET ou paquet applicatif n'est installé sur les postes utilisateurs.

\`\`\`text
Postes clients / navigateur
        |
        | HTTPS + Windows Negotiate
        v
Gateway ASP.NET Core / Kestrel + YARP
        |
        | HTTP loopback uniquement
        v
FastAPI / Uvicorn
        |
        v
SQLite sur disque local du serveur
\`\`\`

IIS n'est pas requis par l'architecture actuelle. Un éventuel lanceur HTML sur partage réseau peut rediriger vers l'URL HTTPS de l'application ; il ne sert ni l'API ni la base de données.

## 2. Authentification et rattachement des agents

Le compte Windows de l'agent doit exister dans Active Directory. L'administrateur PlanningGénie importe séparément sa fiche au moyen du CSV Admin, avec le login Windows correspondant dans \`agents.login_windows\`.

Lors de la connexion :
1. le navigateur négocie l'authentification Windows avec la Gateway ;
2. la Gateway supprime les en-têtes d'identité fournis par le client ;
3. après authentification du principal, elle signe le login avec HMAC-SHA256 (audience, horodatage et nonce inclus) ;
4. FastAPI vérifie la signature et l'anti-rejeu ;
5. FastAPI retrouve l'agent actif dans SQLite et crée sa session applicative.

L'import CSV ne crée pas de compte AD et ne contourne pas l'authentification Windows. Voir [Identité des agents et import CSV](agent-identity-and-csv.md).

## 3. Écoute réseau et certificat

- Kestrel écoute sur l'adresse et le port HTTPS retenus par l'informatique.
- Le certificat doit contenir dans son SAN le nom DNS ou l'adresse IP effectivement utilisés par les navigateurs.
- La chaîne de certification doit être approuvée par les postes clients.
- Le pare-feu n'autorise l'accès à la Gateway que depuis les réseaux internes prévus.
- FastAPI reste lié à \`127.0.0.1:8000\` et ne doit pas être publié sur le réseau.
- Les navigateurs doivent être configurés pour l'authentification intégrée automatique selon les politiques de l'organisation.

L'origine publique définitive, le port et le certificat restent à fournir et à valider avec l'équipe informatique. Ne pas déployer une URL d'exemple ou un certificat de développement.

## 4. Active Directory, Kerberos et NTLM

La Gateway utilise \`Microsoft.AspNetCore.Authentication.Negotiate\`. Kerberos dépend notamment du nom d'accès, du SPN HTTP associé au compte qui exécute la Gateway, de la configuration du domaine et du navigateur. NTLM ne doit être utilisé que si la politique de sécurité de l'organisation l'autorise.

À qualifier sur le domaine cible :
- appartenance au domaine et version Windows Server supportée ;
- compte d'exploitation de la Gateway et SPN HTTP ;
- Kerberos effectivement négocié depuis plusieurs postes ;
- comportement de repli NTLM, s'il est autorisé ;
- politique de zone Intranet / authentification automatique des navigateurs ;
- mapping du nom Windows reçu vers \`agents.login_windows\` ;
- refus d'un utilisateur non authentifié, inconnu ou désactivé.

La délégation Kerberos n'est pas nécessaire pour simplement authentifier l'utilisateur et ne doit pas être activée sans besoin démontré.

## 5. Secrets et permissions

La clé HMAC partagée entre Gateway et FastAPI doit être aléatoire, contenir au moins 32 octets après décodage Base64 et rester hors du dépôt. Les deux processus doivent recevoir la même clé et la même audience.

Le certificat, sa clé privée et les secrets SMTP doivent être protégés par des ACL adaptées. Le compte d'exploitation doit avoir uniquement les droits nécessaires :
- lecture/exécution sur le code et les runtimes ;
- lecture/écriture sur la base et les journaux ;
- accès aux sauvegardes selon la procédure retenue ;
- lecture des secrets nécessaires au processus, sans accès utilisateur général.

Le choix du compte d'exploitation et le mécanisme de protection des secrets doivent être testés dans le contexte réel d'exécution, notamment après redémarrage et sans session interactive.

## 6. SQLite, sauvegardes et charge

La base active doit être placée sur un disque local NTFS du serveur applicatif. Les postes clients ne doivent jamais ouvrir le fichier SQLite. Le partage SMB peut être utilisé pour les sauvegardes, sous réserve d'une procédure de copie cohérente et d'un exercice de restauration.

Configuration actuelle à préserver tant qu'une campagne dédiée n'a pas justifié un changement :
- \`journal_mode=DELETE\` ;
- \`synchronous=FULL\` ;
- \`foreign_keys=ON\` ;
- \`busy_timeout=15000\` ms ;
- un worker Uvicorn.

Plus de 50 utilisateurs connectés ne signifie pas 50 écritures simultanées : SQLite sérialise les écritures. Il faut mesurer les parcours réels, la contention, les latences, les erreurs de verrouillage et la récupération après arrêt. Ne pas activer WAL sur un partage SMB.

## 7. Démarrage et cycle de vie

Les scripts d'orchestration de production sont présents dans \`deployment/scripts/\`, mais leur qualification sur le serveur Windows membre du domaine reste à effectuer. Le choix entre tâche planifiée Windows et autre mécanisme d'exploitation doit être confirmé avec l'équipe informatique.

La recette doit démontrer :
- démarrage automatique sans ouverture de session ;
- identité et droits effectifs du compte d'exploitation ;
- chargement des secrets et déchiffrement DPAPI dans ce contexte ;
- contrôle de santé de la Gateway et du backend ;
- arrêt propre et libération des ports ;
- reprise après échec et redémarrage du serveur ;
- conservation et rotation des journaux.

Ne pas enregistrer de tâche, modifier les ACL ou provisionner des secrets sur le serveur de production sans validation et autorisation explicites.

## 8. Packaging et distinction développement / production

Le bundle de développement \`dev-bundle-1.0.1\` embarque le code applicatif, le Python portable et ses dépendances, ainsi que la Gateway .NET autonome. Il a été testé sur une VM Windows en mode localhost. Il sert à reproduire l'environnement de développement sans installer Git, Python ou .NET sur la VM.

Ce bundle n'est pas un package de production prêt à déployer : le mode de développement utilise HTTP loopback et une identité simulée explicitement activée. La production exige HTTPS, Negotiate réel, provisionnement des secrets, configuration du certificat, compte de service et contrôles d'infrastructure.

## 9. Liste de qualification avant mise en production

- [ ] Windows Server cible, version et architecture confirmés.
- [ ] Compte d'exploitation et droits de tâche/service validés.
- [ ] SPN HTTP et authentification Kerberos/Negotiate vérifiés.
- [ ] Politique NTLM et navigateurs confirmée.
- [ ] Certificat HTTPS, SAN et chaîne de confiance validés sur plusieurs postes.
- [ ] Origine publique et règles de pare-feu validées.
- [ ] Gateway seule accessible depuis le réseau ; FastAPI reste sur loopback.
- [ ] Clé HMAC provisionnée de façon sécurisée pour les deux processus.
- [ ] Correspondance CSV / login Windows vérifiée avec de vrais comptes de recette.
- [ ] Refus testé pour agent absent et agent inactif.
- [ ] ACL du compte d'exploitation vérifiées.
- [ ] Base locale migrée sur une copie de recette, sauvegarde et restauration démontrées.
- [ ] Test de charge représentatif réalisé.
- [ ] Démarrage, arrêt, redémarrage et journaux qualifiés.
- [ ] Relais Exchange/SMTP et notifications testés avec l'infrastructure réelle.

Le registre détaillé des blocages et contraintes est maintenu dans [Points restants de production](REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md).
