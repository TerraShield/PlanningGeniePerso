# Déploiement portable Windows Server

État : cible d'architecture proposée, non encore déployée ni validée en production.  
Branche de travail : `architecture/portable-windows-server`.

## 1. Contraintes confirmées

- Le serveur cible est un Windows Server membre du domaine Active Directory.
- Un port HTTPS peut être exposé aux utilisateurs du réseau interne.
- Python sera embarqué dans le répertoire PlanningGénie ; aucun Python ni paquet applicatif ne sera installé sur les postes.
- SQLite est conservé.
- Plus de 50 utilisateurs peuvent être connectés simultanément.
- Le parcours demandé commence par l'ouverture directe de `P:\PlanningGenie\index.html`.
- IIS n'est pas prévu. Le nom DNS interne dédié n'est pas encore confirmé ; le nom/IP et le certificat HTTPS restent à fournir par l'informatique.

## 2. Principe d'architecture

Le partage réseau est le point d'entrée utilisateur et le lieu de distribution du petit lanceur, pas le lieu d'exécution de l'application ni celui de la base active.

1. L'utilisateur ouvre `P:\PlanningGenie\index.html`.
2. Cette page statique effectue une redirection de navigation vers l'origine HTTPS configurée de PlanningGénie. Elle n'effectue aucun appel API depuis l'origine `file://`.
3. Le navigateur charge ensuite l'interface et ses ressources depuis FastAPI en HTTPS.
4. FastAPI authentifie l'utilisateur par un mécanisme Windows/AD fiable, puis crée/valide la session applicative existante.
5. Tous les accès métier passent par l'API et les repositories.
6. SQLite reste sur un volume local NTFS du serveur, jamais ouvert directement depuis les postes ni placé sur le partage SMB pour la base active.

Le lanceur contiendra une URL HTTPS de déploiement explicite. Tant que le nom/IP, le port et le certificat ne sont pas connus, le modèle de lanceur reste un gabarit à configurer ; aucune URL fictive ne doit être mise en production.

## 3. Arborescence cible indicative

Exemple de répertoire local du serveur (à confirmer avec l'administrateur) :

```text
D:\PlanningGenie\
  app\
    app.py
    auth\
    db\
    routers\
    services\
    repositories\
    html\
    SQL\
    jobs\
  runtime\
    python\
      python.exe
      python*.dll
      Lib\
      site-packages\
  config\
    production.env.example
  data\
    fichier.sqlite
  logs\
  backups\
  scripts\
    Start-PlanningGenie.ps1
    Register-PlanningGenie.ps1
    Stop-PlanningGenie.ps1
```

Cette arborescence est une cible logique, pas encore un package produit. Le chemin de la base et des journaux sera configurable et distinct du code pour faciliter les mises à jour sans écraser les données.

Le package Python devra être construit sur une machine de préparation avec une version CPython et des dépendances strictement épinglées. Le runtime et les dépendances seront copiés avec l'application ; aucun `pip install`, accès Internet ou modification du PATH système ne sera nécessaire sur le serveur. Le choix final entre distribution Python embarquée et autre packaging autonome sera arrêté après un prototype Windows propre, en tenant compte des dépendances natives et de la maintenance des mises à jour de sécurité.

## 4. Exécution du backend

- FastAPI/Uvicorn est lancé localement sur le serveur et écoute sur l'interface réseau prévue.
- HTTPS est terminé directement par Uvicorn dans la cible sans IIS, sous réserve de valider la gestion du certificat et de sa clé privée.
- Le port est limité par le pare-feu au réseau interne autorisé.
- Le processus tourne sous un compte de service dédié, avec droits minimaux.
- Le Planificateur de tâches Windows, composant natif, peut démarrer le backend au démarrage du serveur et le lancer avec le répertoire de travail attendu. La politique de redémarrage/surveillance doit être testée ; une tâche planifiée n'est pas, à elle seule, une supervision complète.
- Un seul processus applicatif / worker est retenu pour le premier déploiement qualifié. Toute augmentation du nombre de workers est conditionnée à une campagne de tests SQLite multi-processus et à l'analyse de l'authentification.
- Les tâches de notifications restent séparées du serveur HTTP et utilisent le même chemin de base configuré.

## 5. SQLite et charge

SQLite est conservé. La base active doit être sur disque local NTFS du serveur, avec un seul hôte qui l'ouvre. Les clients n'accèdent jamais au fichier `.sqlite`.

La présence de plus de 50 utilisateurs connectés ne signifie pas 50 écritures simultanées : SQLite sérialise les écritures. La capacité doit être établie par des scénarios réalistes de charge et de contention, avec mesures de latence, erreurs de verrouillage, durée des transactions, intégrité et récupération après arrêt.

Configuration actuelle à préserver avant qualification : `journal_mode=DELETE`, `synchronous=FULL`, `foreign_keys=ON`, `busy_timeout=15000` ms et délai de connexion 15 s. Aucun passage à WAL ou changement de timeout n'est décidé par ce document.

Point d'audit prioritaire : `auth/dependencies.py::get_current_agent` ouvre actuellement une transaction `immediate=True` pour valider chaque session. Cette réservation du verrou d'écriture sur les requêtes authentifiées doit être examinée dans le lot de concurrence ; toute modification devra préserver la révocation/expiration des sessions et être couverte par tests.

## 6. Identité Active Directory

Le serveur est membre du domaine, mais l'identité du compte de service Python ne représente pas l'utilisateur du navigateur. `USERNAME`, `getpass.getuser()` ou l'identité du processus ne doivent donc jamais servir à identifier les agents.

Il faut un mécanisme d'authentification Windows intégré (par exemple Negotiate/Kerberos, avec NTLM uniquement si la politique de sécurité l'autorise) qui authentifie le navigateur et transmet une identité vérifiée au backend par un canal de confiance. FastAPI ne doit jamais accepter un nom d'utilisateur provenant d'un en-tête libre accessible directement depuis le réseau. Le fournisseur `IdentityProvider` existant est le point d'intégration à conserver.

Le POC doit vérifier : navigateur/domaine, SPN si nécessaire, délégation non requise sauf justification, canal proxy-vers-application si un composant intermédiaire est finalement retenu, mapping du login AD vers `agents.login_windows`, refus des identités non authentifiées et tests depuis plusieurs postes.

## 7. Sécurité, sauvegardes et exploitation

- Certificat HTTPS dont le SAN correspond exactement au nom DNS ou à l'adresse utilisée par le lanceur ; chaîne approuvée par les postes.
- Secrets et chemins de production hors du dépôt ; ACL NTFS strictes.
- Compte de service autorisé uniquement sur le code en lecture/exécution, la base en lecture/écriture et les journaux/sauvegardes selon besoin.
- Sauvegarde SQLite cohérente (API de backup SQLite ou procédure garantissant un snapshot cohérent), copie vers stockage distinct et test de restauration.
- Journaux avec rotation et protection des données personnelles.
- Mise à jour du package par remplacement contrôlé du code/runtime, sans écraser `data\fichier.sqlite`, la configuration ni les sauvegardes.
- Procédure documentée d'arrêt, sauvegarde, mise à jour, migration, redémarrage et retour arrière.

## 8. Critères d'acceptation du prototype

1. Sur un Windows Server propre, démarrage avec le runtime embarqué sans Python installé et sans installation de paquets.
2. Ouverture de `P:\PlanningGenie\index.html` depuis au moins deux postes et redirection HTTPS correcte.
3. Certificat approuvé, port accessible uniquement depuis le réseau prévu.
4. Authentification AD distincte pour deux utilisateurs, sans possibilité d'usurper un login via un en-tête ou paramètre.
5. Plus de 50 sessions simultanées et scénarios de lecture/écriture réalistes ; mesures et erreurs documentées.
6. Redémarrage du serveur et restauration d'une sauvegarde démontrés.
7. Vérification que notifications et API utilisent la même base et la bonne configuration.

## 9. Points restant à confirmer avec l'informatique

- Nom DNS ou adresse IP stable à utiliser dans le lanceur ; port HTTPS.
- Format, emplacement et permissions du certificat et de sa clé privée (PEM/PFX ou autre).
- Adresse/nom réseau utilisé par les postes et présence du certificat racine sur ceux-ci.
- Compte de service et autorisation d'une tâche au démarrage, même sans session interactive.
- Chemin local NTFS réservé aux données, espace disque et ACL.
- Politique de sauvegarde, rétention, stockage indépendant et exercice de restauration.
- Version Windows Server et architecture CPU (x64).
- Méthode AD autorisée (Kerberos/Negotiate, contraintes NTLM, SPN et navigateurs).


## 2.1. Lanceur réseau fourni dans le dépôt

Le modèle `deployment/launcher/index.html` est une page autonome sans module ES ni appel réseau depuis `file://`. Le script `deployment/launcher/Configure-PlanningGenieLauncher.ps1` génère le fichier final dans le répertoire du partage. Il exige une origine HTTPS explicite, refuse les URL avec identifiants, chemin, paramètres ou fragment, et sauvegarde l'ancien lanceur avant remplacement avec `-Force`.

Exemple à exécuter par l'administrateur depuis le dépôt ou le package :

```powershell
.\deployment\launcher\Configure-PlanningGenieLauncher.ps1 `
  -SharePath 'P:\PlanningGenie' `
  -ApplicationUrl 'https://nom-dns-ou-ip:port/'
```

L'exemple d'URL est un placeholder : remplacer par l'origine réelle et certifiée fournie par l'informatique. Le fichier final du partage n'est pas commité, car il dépend de l'environnement de déploiement.
