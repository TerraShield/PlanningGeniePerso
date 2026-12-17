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
3. Le navigateur se connecte en HTTPS à une passerelle ASP.NET Core/Kestrel, qui authentifie l'utilisateur par Windows Negotiate (Kerberos prioritaire).
4. La passerelle relaie les requêtes vers FastAPI sur `127.0.0.1`, supprime tout en-tête d'identité fourni par le client et transmet uniquement l'identité authentifiée via un assertion signé.
5. FastAPI vérifie cet assertion avec un secret partagé conservé hors du dépôt, puis son `IdentityProvider` fournit le login AD au parcours de session applicative existant.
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

- ASP.NET Core/Kestrel est le point d'entrée HTTPS exposé au réseau interne et réalise l'authentification Windows Negotiate.
- FastAPI/Uvicorn écoute uniquement sur `127.0.0.1` et n'est jamais directement accessible depuis le réseau.
- La passerelle relaie les requêtes vers FastAPI et transmet l'identité authentifiée au moyen d'un assertion signé avec un secret partagé. Elle doit écraser/supprimer les éventuels en-têtes d'identité entrants avant d'en créer un nouveau.
- Le certificat HTTPS est installé/configuré sur Kestrel ; Uvicorn ne termine plus le HTTPS public.
- La passerelle est publiée en déploiement autonome (*self-contained*) x64 : le runtime .NET est embarqué dans le package et aucun runtime .NET ne doit être installé sur le serveur. Le SDK .NET reste nécessaire uniquement sur la machine de préparation.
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

La passerelle ASP.NET Core/Kestrel utilise `Microsoft.AspNetCore.Authentication.Negotiate` pour authentifier le navigateur (Kerberos prioritaire ; NTLM uniquement selon la politique IT). Kestrel est le point d'entrée direct : aucun proxy supplémentaire ne doit se trouver entre le navigateur et Kestrel. Les connexions clientes doivent conserver l'affinité de connexion nécessaire à Negotiate.

La passerelle retire les en-têtes d'identité fournis par le client, puis transmet au backend un assertion d'identité signé avec un secret partagé. FastAPI écoute exclusivement sur la boucle locale, vérifie la signature et la fraîcheur de l'assertion, puis l'implémentation de `IdentityProvider` extrait le login. Ne jamais faire confiance à un en-tête libre ni à `USERNAME` / `getpass` du processus serveur.

Le POC doit vérifier : version Windows Server compatible, navigateur/domaine, SPN HTTP associé au compte qui exécute la passerelle, Kerberos réellement négocié, NTLM autorisé ou non, mapping du login AD vers `agents.login_windows`, refus des identités non authentifiées et tests depuis plusieurs postes. La délégation Kerberos n'est pas nécessaire pour simplement authentifier l'utilisateur et ne doit pas être activée sans besoin démontré.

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
- Méthode AD autorisée (Kerberos/Negotiate, contraintes NTLM, SPN et navigateurs), compte de service dédié et version exacte de Windows Server.
- Autorisation d'un exécutable ASP.NET Core/Kestrel publié en autonome x64 ; aucun runtime .NET ne sera installé sur le serveur.


## 2.1. Lanceur réseau fourni dans le dépôt

Le modèle `deployment/launcher/index.html` est une page autonome sans module ES ni appel réseau depuis `file://`. Le script `deployment/launcher/Configure-PlanningGenieLauncher.ps1` génère le fichier final dans le répertoire du partage. Il exige une origine HTTPS explicite, refuse les URL avec identifiants, chemin, paramètres ou fragment, et sauvegarde l'ancien lanceur avant remplacement avec `-Force`.

Exemple à exécuter par l'administrateur depuis le dépôt ou le package :

```powershell
.\deployment\launcher\Configure-PlanningGenieLauncher.ps1 `
  -SharePath 'P:\PlanningGenie' `
  -ApplicationUrl 'https://nom-dns-ou-ip:port/'
```

L'exemple d'URL est un placeholder : remplacer par l'origine réelle et certifiée fournie par l'informatique. Le fichier final du partage n'est pas commité, car il dépend de l'environnement de déploiement.

## 10. Construction et démarrage du runtime portable

Les scripts d'exploitation sont fournis dans \`deployment/scripts/\`. Ils constituent un premier outillage à valider sur une machine Windows de préparation puis sur le serveur cible ; ils ne signifient pas que le runtime ou la tâche Windows sont déjà construits/enregistrés.

### 10.1 Construire le runtime

Préparer sur une machine Windows x64 :
- une installation Python x64 de préparation, avec \`pip\` ;
- l'archive officielle *Windows embeddable package (64-bit)* de la même version majeure et mineure ;
- un accès aux dépôts de paquets pendant la construction.

Exemple :

\`\`\`powershell
.\deployment\scripts\Build-PortableRuntime.ps1 \`
  -PythonBuildExecutable 'C:\Python313\python.exe' \`
  -PythonEmbeddableZip 'C:\Packages\python-3.13.x-embed-amd64.zip' \`
  -OutputRuntimePath 'D:\Build\PlanningGenie\runtime\python'
\`\`\`

Les chemins et la version de l'exemple sont à adapter. Le script installe les dépendances de \`requirements.txt\` sous forme de wheels dans le package embeddable, active \`site-packages\`, puis vérifie les imports FastAPI, Uvicorn, multipart et openpyxl avec le Python embarqué. Il refuse les dépendances nécessitant une compilation depuis les sources. Un inventaire des versions réellement installées est écrit dans \`runtime-manifest.txt\`.

Le fichier \`requirements.txt\` actuel ne fixe pas encore toutes les versions : conserver l'archive Python, le fichier de dépendances et le manifeste de chaque livraison. Le runtime doit être reconstruit et retesté lors des mises à jour de sécurité.

### 10.2 Préparer le package serveur

Copier le code applicatif dans \`D:\PlanningGenie\app\\\`, le runtime construit dans \`D:\PlanningGenie\runtime\python\\\`, les scripts dans \`D:\PlanningGenie\scripts\\\` (les quatre scripts doivent rester ensemble), puis préparer séparément :
- \`data\fichier.sqlite\` : une base initialisée et migrée, jamais une base vide créée par le script de démarrage ;
- \`config\certificat.pem\` et \`config\cle-privee.pem\` : fichiers fournis par l'informatique, avec ACL strictes ;
- \`logs\\\` : dossier inscriptible par le compte de service.

La clé privée ne doit pas être ajoutée au dépôt ni distribuée sur le partage utilisateurs.

### 10.3 Démarrer en HTTPS

Le script \`Start-PlanningGenie.ps1\` lance un seul worker Uvicorn en HTTPS direct. Il exige l'origine HTTPS, le port, le certificat PEM, la clé privée PEM, le runtime et une base SQLite existante. Il définit explicitement \`APP_DB_PATH\`, \`APP_PUBLIC_ORIGIN\` et les options de production qui désactivent les connexions de test et les substitutions de login.

Exemple :

\`\`\`powershell
.\scripts\Start-PlanningGenie.ps1 \`
  -InstallRoot 'D:\PlanningGenie' \`
  -PublicOrigin 'https://planninggenie.exemple.local:8443/' \`
  -Port 8443 \`
  -CertificateFile 'D:\PlanningGenie\config\certificat.pem' \`
  -PrivateKeyFile 'D:\PlanningGenie\config\cle-privee.pem'
\`\`\`

L'origine est un exemple fictif. Elle doit être remplacée par le nom/IP, le port et le certificat réellement validés par l'informatique. Le script ne convertit pas un certificat PFX : si l'informatique ne fournit qu'un PFX, la méthode de conversion et de protection de la clé devra être définie avec elle avant d'activer HTTPS.

### 10.4 Démarrage automatique

Depuis une console PowerShell administrateur, enregistrer la tâche de démarrage :

\`\`\`powershell
.\scripts\Register-PlanningGenieServerTask.ps1 \`
  -InstallRoot 'D:\PlanningGenie' \`
  -PublicOrigin 'https://planninggenie.exemple.local:8443/' \`
  -Port 8443 \`
  -CertificateFile 'D:\PlanningGenie\config\certificat.pem' \`
  -PrivateKeyFile 'D:\PlanningGenie\config\cle-privee.pem' \`
  -RunAsUser 'DOMAINE\svc_planninggenie'
\`\`\`

Le mot de passe est demandé de façon interactive et n'est pas écrit dans le script. Le compte doit disposer du droit d'ouverture de session en tant que tâche, des ACL nécessaires sur le code, la base et les journaux, ainsi que de la lecture de la clé privée. La tâche est configurée pour démarrer à l'amorçage et effectuer jusqu'à trois redémarrages en cas d'échec. Le comportement réel doit être testé sur la version Windows Server cible.

Arrêt demandé via :

\`\`\`powershell
.\scripts\Stop-PlanningGenieServerTask.ps1
\`\`\`

L'arrêt via le Planificateur de tâches doit être validé avec le processus enfant Uvicorn sur le serveur cible. La supervision, la rotation des journaux, les alertes et la procédure de reprise restent à qualifier.

### 10.5 Validation obligatoire avant production

1. Vérifier la syntaxe des quatre scripts PowerShell.
2. Construire le runtime sur Windows x64 et vérifier les imports depuis le Python embarqué.
3. Copier le package sur un Windows propre sans Python installé et sans accès Internet.
4. Vérifier les permissions de la clé privée, le certificat et la chaîne de confiance depuis un poste utilisateur.
5. Tester démarrage, arrêt, redémarrage automatique, journaux et utilisation du bon fichier SQLite.
6. Confirmer que le serveur n'accepte pas les identités de test ni un login fourni librement par le navigateur.
7. Réaliser les tests de charge et de sauvegarde/restauration décrits plus haut.



## 11. Profils Windows Server et sélection automatique

Le catalogue versionné se trouve dans `deployment/profiles/windows-server-profiles.json`. Le script `deployment/scripts/Get-PlanningGenieDeploymentProfile.ps1` détecte le build Windows Server via `Win32_OperatingSystem`, vérifie l'architecture x64 et sélectionne le profil correspondant.

Profils déclarés :
- Windows Server 2016 — build 14393 ;
- Windows Server 2019 — build 17763 ;
- Windows Server 2022 — build 20348 ;
- Windows Server 2025 — build 26100.

Le premier catalogue conserve volontairement le même socle pour ces quatre profils : Python 3.14 et passerelle .NET 10 publiée en autonome `win-x64`. Les profils distincts constituent des points d'extension ; nous ne créons pas artificiellement quatre runtimes différents tant qu'aucune incompatibilité mesurée ne le justifie.

Exécution sur le serveur cible :

```powershell
.\deployment\scripts\Get-PlanningGenieDeploymentProfile.ps1
```

Pour écrire le profil sélectionné dans un fichier de diagnostic :

```powershell
.\deployment\scripts\Get-PlanningGenieDeploymentProfile.ps1 -OutputPath '.\deployment-profile.json'
```

Pour tester un profil depuis une machine de préparation (simulation uniquement) :

```powershell
.\deployment\scripts\Get-PlanningGenieDeploymentProfile.ps1 -TargetVersion 2022
```

Le mode simulation ne valide pas l'OS courant ; il sert uniquement à vérifier le contenu d'un profil. Sur un serveur, la détection réelle est le comportement par défaut. Une version ou architecture inconnue entraîne un arrêt explicite, sans sélection de secours.

**Important :** cette étape ne fait que détecter et décrire le profil. Elle ne modifie pas Windows et ne démarre aucun service. Le script actuel `Start-PlanningGenie.ps1` correspond encore au prototype historique Uvicorn en HTTPS direct ; il ne constitue pas le démarrage cible de production, qui devra passer par Kestrel en HTTPS et Uvicorn en HTTP sur loopback. La compatibilité finale de chaque profil reste à confirmer par une recette sur l'OS cible, notamment les dépendances natives Python et l'authentification AD.


## 12. Associer le runtime Python au profil Windows Server

Le script `Build-PortableRuntime.ps1` accepte désormais le paramètre facultatif `-DeploymentProfilePath`. Il vérifie la cohérence du profil (schéma, identifiant/version, x64, cible .NET autonome) et refuse de construire si le Python de préparation ou l'archive embeddable ne correspond pas à la ligne Python déclarée.

Sur la machine de préparation, générer d'abord un profil simulé correspondant au serveur cible. Exemple pour Windows Server 2022 :

```powershell
$profilePath = '.\deployment\artifacts\windows-server-2022-profile.json'

.\deployment\scripts\Get-PlanningGenieDeploymentProfile.ps1 -TargetVersion 2022 |
    ConvertTo-Json -Depth 5 |
    Set-Content -LiteralPath $profilePath -Encoding UTF8
```

Puis construire le runtime en lui associant ce profil :

```powershell
.\deployment\scripts\Build-PortableRuntime.ps1 `
  -PythonBuildExecutable 'C:\Python314\python.exe' `
  -PythonEmbeddableZip 'C:\Packages\python-3.14.x-embed-amd64.zip' `
  -OutputRuntimePath '.\deployment\artifacts\runtime\windows-server-2022\python' `
  -DeploymentProfilePath $profilePath
```

Adapter les chemins et la version de correctif à l'archive réellement téléchargée. Le Python de préparation et l'archive embeddable doivent partager la même version majeure et mineure, ici 3.14. Le profil de simulation sert à préparer le package sur un poste de build ; il ne constitue pas une détection ni une qualification du serveur final.

Le runtime construit contient alors :
- `runtime-manifest.txt`, avec le profil cible et les versions utilisées ;
- `deployment-profile.json`, copie normalisée des métadonnées de déploiement utiles au package.

Sans `-DeploymentProfilePath`, le comportement générique historique est conservé et le manifeste indique qu'aucun profil Windows Server n'a été associé. Le paramètre `-Force` conserve son comportement existant : il remplace le dossier runtime de sortie s'il existe déjà. Ne l'utiliser que lorsque le chemin de sortie est bien un artefact de build remplaçable.


## 13. État de validation du packaging Python

Le 16 décembre 2026, le profil simulé `windows-server-2022-x64` a été associé à un runtime Python 3.14.11 x64. La construction a réussi, les imports applicatifs et la commande `uvicorn --version` ont fonctionné avec un PATH limité aux composants Windows et sans `PYTHONHOME` / `PYTHONPATH`.

Ce résultat valide le packaging Python autonome sur la machine de préparation Windows 11. Il ne valide pas encore l'exécution sur Windows Server 2022 réel, ni les dépendances natives dans cet environnement.

## 14. Prochaine étape : passerelle ASP.NET Core

La prochaine implémentation est une passerelle ASP.NET Core/Kestrel auto-hébergée et publiée en autonome `win-x64`, utilisant Windows Negotiate et YARP. Kestrel terminera HTTPS et relaiera vers Uvicorn en HTTP sur `127.0.0.1`. Le proxy devra supprimer les en-têtes d'identité entrants et créer un assertion signé depuis le principal authentifié. FastAPI vérifiera cet assertion via un `IdentityProvider` dédié.

Le secret partagé ne sera jamais commité. L'accès réseau direct à Uvicorn sera interdit. La passerelle ne sera pas considérée prête tant que compilation, tests de falsification/rejeu et recette Kerberos/SPN sur serveur cible ne seront pas réalisés. Le script historique `Start-PlanningGenie.ps1` (HTTPS Uvicorn direct) est un prototype intermédiaire, pas le démarrage cible.


## 15. Prototype de passerelle ASP.NET Core — lot P3.1

Le squelette initial est dans `deployment/gateway/`. Il cible .NET 10, utilise `Microsoft.AspNetCore.Authentication.Negotiate` et YARP 2.3.0, expose Kestrel en HTTPS (port prototype 8443) et relaie vers FastAPI sur `127.0.0.1:8000`.

La politique d'autorisation par défaut protège les routes proxy ; seul `/gateway/health` est anonyme. Le transform proxy retire les en-têtes client `Authorization`, `X-Remote-User`, `X-Authenticated-User` et les en-têtes réservés à l'assertion PlanningGénie.

Publication autonome de préparation :

```powershell
dotnet restore .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj
dotnet build .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj -c Release --no-restore
dotnet publish .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=false -o .\deployment\artifacts\gateway\win-x64
```


**Validation sur la machine de préparation (16 décembre 2026) :** avec le SDK .NET 10.0.405, la restauration, la compilation Release et la publication autonome `win-x64` ont réussi sans avertissement après mise à jour de `Microsoft.AspNetCore.Authentication.Negotiate` vers la version 10.0.16. L'artefact local a été généré dans `deployment/artifacts/gateway/win-x64`. Cette validation confirme la construction, pas encore l'exécution sur Windows Server, le handshake Kerberos/SPN ni l'identité relayée à FastAPI.

Le certificat PFX est une configuration externe attendue sous `config/gateway.pfx` ; aucun certificat ni mot de passe n'est versionné. Ce squelette n'est pas prêt pour la production : il authentifie au niveau ASP.NET Core mais ne relaie pas encore d'identité de confiance vers FastAPI. Le backend ne doit donc pas considérer un header d'identité comme fiable avant l'implémentation du protocole HMAC, de son anti-rejeu et des tests associés. Uvicorn doit rester inaccessible hors loopback.

## 16. Assertion d'identité signée — lot P3.2 (prototype compilé, intégration à valider)

Le flux de confiance est limité au endpoint `POST /api/auth/login` :

1. Kestrel authentifie la connexion avec Windows Negotiate.
2. Le transform YARP supprime les en-têtes d'identité et d'assertion fournis par le navigateur, ainsi que `Authorization`.
3. Pour le seul POST de connexion, la passerelle lit le nom du principal Windows authentifié et crée un assertion HMAC-SHA256.
4. L'assertion contient le login Windows, l'horodatage Unix, un nonce GUID, l'audience `planninggenie-api` et la signature.
5. FastAPI vérifie tous les champs, la signature en temps constant, l'audience et une fenêtre d'horloge de 60 secondes. Le login est normalisé puis recherché dans `agents.login_windows`.
6. Le nonce est consommé atomiquement dans la table SQLite `auth_identity_assertion_nonces`. Les nonces consommés restent enregistrés jusqu'à l'expiration de leur fenêtre, y compris après redémarrage du processus.

La chaîne signée commune aux deux langages est UTF-8 et respecte exactement le format :

```text
planninggenie-identity-v1
{audience}
{login}
{timestamp-unix}
{nonce-guid-32-hex}
```

La signature est l'hexadécimal minuscule de HMAC-SHA256 sur ces octets. Les cinq en-têtes internes sont `X-PlanningGenie-Identity`, `X-PlanningGenie-Timestamp`, `X-PlanningGenie-Nonce`, `X-PlanningGenie-Signature` et `X-PlanningGenie-Audience`. Ils ne sont jamais acceptés directement depuis le navigateur : le transform les retire puis les recrée après authentification Windows.

Le même secret aléatoire Base64 d'au moins 32 octets doit être injecté dans les deux processus via `PLANNINGGENIE_IDENTITY_HMAC_KEY`. Il ne doit être ni commité, ni inscrit dans `appsettings.json`, ni passé en argument de commande. Pour le backend, le fournisseur HMAC est activé lorsque `APP_ENV=production`; l'absence ou l'invalidité de la clé empêche le démarrage. La configuration de production devra fournir le secret via un mécanisme protégé avec ACL limitées aux comptes de service. Ne pas considérer une variable d'environnement machine lisible par tous les utilisateurs comme un coffre de secrets.

Le magasin de nonces SQLite est initialisé au démarrage de FastAPI. Il utilise une transaction `BEGIN IMMEDIATE` pour garantir une consommation atomique. Le déploiement reste limité à un worker Uvicorn avec une base locale unique ; ne pas multiplier les workers ou instances sans magasin de rejeu partagé et atomique.

**Validation locale du 16 décembre 2026 :** les 9 tests ciblés du fournisseur HMAC sont passés, puis la suite complète Python a donné **180 tests OK**. Sur la machine de préparation avec .NET SDK 10.0.405, `dotnet restore`, `dotnet build -c Release --no-restore` et `dotnet publish -c Release -r win-x64 --self-contained true` ont réussi sans avertissement. La publication P3.2 a été générée dans `deployment/artifacts/gateway/win-x64-p3.2`, sans écraser la publication précédente.

La parité de protocole a été relue dans les deux implémentations : mêmes cinq champs, même ordre, UTF-8, séparateur LF et HMAC-SHA256 hexadécimal minuscule. La parité a été confirmée le 16 décembre 2026 : les 10 tests Python ciblés passent, dont le test du vecteur, et le runner .NET retourne exactement la signature attendue `f2f14ab521ff809fcba9f3765ac5940569de5fd3b884336a788005cc90b1d3c6`. Les essais de falsification/rejeu en intégration, la connexion de bout en bout, ainsi que la recette Kerberos/SPN sur le domaine restent obligatoires. Cette validation ne qualifie pas encore Windows Server et n'autorise pas le déploiement en production.


### Vérification croisée du protocole HMAC

Un vecteur commun non-secret est versionné dans `tests/fixtures/hmac/identity-vector.json`. Sa clé est réservée exclusivement aux tests. Le helper `HmacIdentityProtocol.cs` est utilisé directement par la passerelle et lié au petit runner `PlanningGenie.HmacVector`, afin de tester exactement le code de signature de production sans démarrer Kestrel.

Après récupération du lot, exécuter depuis la racine du dépôt :

```powershell
python -m unittest discover -s tests -p "test_hmac_identity_provider.py" -v
dotnet run --project .\deployment\gateway\PlanningGenie.HmacVector\PlanningGenie.HmacVector.csproj -- .\tests\fixtures\hmac\identity-vector.json
```

Les deux commandes doivent confirmer la même signature attendue. Le runner C# utilise le helper lié depuis le projet de passerelle. Ce contrôle confirme la sérialisation et le calcul HMAC communs ; il ne remplace pas le test HTTP de bout en bout, le rejeu via la passerelle réelle ni la recette Negotiate/Kerberos.


### Tests HTTP d'intégration FastAPI avec assertion HMAC

Le fichier `tests/test_auth_session_contract.py` contient maintenant des tests qui injectent le véritable `HmacWindowsIdentityProvider` et le magasin anti-rejeu SQLite dans l'application FastAPI, puis passent par les routes HTTP réelles avec `TestClient`. Ils couvrent la création d'une session pour l'agent actif, la récupération du profil, l'identité modifiée, la signature invalide, le rejeu du même assertion et un compte valide cryptographiquement mais inconnu de l'application.

Ces tests simulent l'émission d'un assertion par la passerelle avec une clé fictive de test. Ils n'exécutent pas encore Kestrel/YARP et ne prouvent donc ni le handshake Windows Negotiate ni la configuration SPN/Kerberos. Ne jamais utiliser la clé de test en environnement réel.

Commande ciblée :

```powershell
python -m unittest discover -s tests -p "test_auth_session_contract.py" -v
```

**Résultats du 16 décembre 2026 :** 29 tests du contrat HTTP/authentification OK en 3,267 secondes, puis suite Python complète OK avec **185 tests en 23,628 secondes** après ajout de ces tests. Cela valide les routes HTTP FastAPI et la session applicative avec une assertion HMAC simulée. La passerelle Kestrel/YARP et Windows Negotiate ne sont pas encore exercés.


## 17. Simulation locale d'une identité Active Directory — lot P3.3

Le mode DevelopmentIdentityProvider de FastAPI existait déjà. Il reste réservé aux connexions de test locales et n'authentifie pas un principal Windows au niveau de Kestrel. Le lot P3.3 ajoute donc un mécanisme distinct dans la passerelle .NET.

Le comportement par défaut reste Windows Negotiate. Le mode fictif ne s'active que si les trois paramètres sont définis explicitement : ASPNETCORE_ENVIRONMENT=Development, PLANNINGGENIE_GATEWAY_AUTH_MODE=development et PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH=true. Il refuse le démarrage si ASPNETCORE_ENVIRONMENT ou APP_ENV vaut Production.

Le handler ne reconnaît que quatre comptes fictifs prédéfinis du domaine CONTOSO et refuse toute requête dont le pair TCP n'est pas loopback. Il crée un véritable ClaimsPrincipal ASP.NET Core pour permettre au transform YARP existant de signer l'assertion HMAC. L'en-tête de test est X-PlanningGenie-Development-Login ; une valeur arbitraire ou un compte hors liste est rejeté.

Ce mécanisme ne simule ni Kerberos, ni NTLM, ni SPN, ni ticket de domaine. Il permet uniquement de tester localement le trajet Kestrel → YARP → HMAC → FastAPI. Le fournisseur de développement FastAPI est indépendant ; pour exercer l'assertion HMAC de bout en bout, le backend doit utiliser le fournisseur HMAC, une base isolée et une clé de test jetable. Aucun secret de test ne doit être commité ou réutilisé.

**Validation locale du 16 décembre 2026 :** restauration, compilation Release et publication autonome `win-x64` réussies sur Windows 11 avec .NET 10.0.405, sans avertissement. Le mode fictif a été refusé avec les deux variables d'environnement en Production, puis a démarré avec les trois opt-in Development. Le certificat PFX temporaire de développement a permis de démarrer Kestrel en HTTPS sur le port 8443 et `/gateway/health` a répondu `status=ok`. Sur `POST /api/auth/login`, le compte autorisé `CONTOSO\\j.dupont` a produit HTTP 502 lorsque FastAPI était arrêté (preuve d'une tentative de proxy), tandis que `CONTOSO\\intrus` a produit HTTP 401. Cela valide le garde d'authentification fictive et le proxy jusqu'à sa destination, mais pas encore la vérification HMAC par FastAPI, la protection de l'en-tête de simulation relayé, le contrat Origin, le refus non-loopback ni Negotiate/Kerberos. Le certificat et la clé HMAC utilisés sont exclusivement temporaires et ne doivent pas être réutilisés.

Ne pas publier ce mode comme configuration de production.

### Validation de bout en bout du lot P3.4 — 16 décembre 2026

La passerelle P3.4 a été republiée en autonome `win-x64`, puis démarrée en HTTPS sur le port 8443 avec un certificat PFX de développement conservé hors dépôt. Le backend FastAPI utilisait une base SQLite isolée et le même secret HMAC temporaire que la passerelle.

Résultats observés depuis le client local :
- `GET /api/auth/session` avec le cookie de session valide : **HTTP 200**, `authenticated=true`, profil agent et permissions présents.
- Même route sans cookie : **HTTP 401**, session absente.
- Même route avec cookie falsifié : **HTTP 401**, session invalide ou expirée.
- `POST /api/auth/login` sans identité Windows : **HTTP 401** émis par Kestrel.
- La publication .NET P3.4 a compilé et été publiée sans avertissement ni erreur.

Cela valide le trajet local Kestrel → YARP → FastAPI → SQLite ainsi que la séparation entre authentification Windows au login et session applicative sur les requêtes suivantes. Les essais ont utilisé l'identité fictive CONTOSO en loopback ; ils ne qualifient pas encore Negotiate/Kerberos, SPN, le compte de service, le certificat de production, le Windows Server cible ni la charge de plus de 50 utilisateurs. Le certificat PFX et la clé HMAC de test sont temporaires et ne doivent pas être réutilisés en production.



## 18. Automatisation de l'installation — lot P4
### P4.2.1 — initialiser l'arborescence d'installation sans toucher aux données

Le script `deployment/scripts/Initialize-PlanningGenieInstallRoot.ps1` prépare la structure cible, sans copier de contenu ni installer/démarrer de composant. Il fonctionne en aperçu par défaut ; le paramètre explicite `-Apply` crée les répertoires manquants.

```powershell
.\deployment\scripts\Initialize-PlanningGenieInstallRoot.ps1 -InstallRoot "D:\PlanningGenie"
```

Après vérification de la liste des chemins, appliquer explicitement :

```powershell
.\deployment\scripts\Initialize-PlanningGenieInstallRoot.ps1 -InstallRoot "D:\PlanningGenie" -Apply
```

Remplacer le chemin d'exemple par le volume local NTFS retenu sur le serveur. Le script refuse les chemins relatifs, les partages UNC/SMB, les volumes non fixes/non NTFS et les fichiers en collision. Les répertoires déjà présents sont conservés. Il ne supprime, ne remplace et ne copie aucun fichier ; il ne crée pas de base SQLite, de certificat, de secret, de service ou de règle pare-feu. L'exécution sur le poste de préparation doit commencer en mode aperçu et utiliser un chemin de test dédié.


Le premier incrément est un précontrôle avant installation, sans modification de l'application ou du système : `deployment/scripts/Test-PlanningGenieProductionReadiness.ps1`.

Exemple d'appel sur le véritable Windows Server, depuis une console PowerShell élevée :

```powershell
.\deployment\scripts\Test-PlanningGenieProductionReadiness.ps1 `
    -ApplicationPath "D:\PlanningGenie\app" `
    -PythonRuntimePath "D:\PlanningGenie\runtime\python" `
    -GatewayPath "D:\PlanningGenie\gateway" `
    -DatabasePath "D:\PlanningGenie\data\fichier.sqlite" `
    -PublicOrigin "https://planninggenie.intra.example:8443/" `
    -CertificatePath "D:\PlanningGenie\gateway\config\gateway.pfx" `
    -Port 8443 `
    -OutputPath "D:\PlanningGenie\logs\readiness-report.json"
```

Les chemins et l'origine ci-dessus sont des exemples à remplacer par les valeurs validées par l'informatique. Le script ne doit pas être lancé avec une URL fictive sur le serveur de production.

Le contrôle vérifie le profil Windows Server x64, le domaine AD, l'élévation, l'origine HTTPS/DNS, les artefacts applicatifs, les imports Python, la publication .NET, la destination YARP loopback, la présence du certificat, la base SQLite locale NTFS existante et la disponibilité du port. Il ne crée jamais une base vide. L'option `-TargetVersion` n'est permise qu'avec `-AllowProfileSimulation` et le rapport est alors explicitement non éligible à la production.

**Essai de simulation du 16 décembre 2026 :** depuis un poste Windows 11 non joint au domaine et sans élévation administrateur, le profil Windows Server 2022 a été simulé. Le rapport complet a été produit. Le runtime Python portable, les imports applicatifs, la passerelle .NET autonome avec backend YARP limité à `127.0.0.1:8000`, la présence du PFX, la base SQLite locale NTFS et la disponibilité du port de test ont été validés. Les contrôles domaine, élévation, origine loopback et mode simulation ont émis les avertissements attendus ; `productionReady=false` et `simulation=true` sont donc le résultat correct. Deux défauts de construction du rapport PowerShell ont été corrigés avant cet essai (commits `c9c5658` et `0335ab3`). Cet essai ne qualifie pas un serveur de production.

**Évolution P4.5 — qualification du certificat (implémentation publiée, validation locale en attente) :** `Test-PlanningGenieProductionReadiness.ps1` charge le PFX sans écrire de secret dans le rapport, vérifie la présence de la clé privée, la période de validité, l'EKU Server Authentication, la correspondance du SAN DNS avec l'hôte de `PublicOrigin`, la chaîne de confiance et la protection par mot de passe. Le mot de passe est lu uniquement depuis la variable de processus `Kestrel__Endpoints__Https__Certificate__Password` ; il ne doit jamais être placé dans `appsettings.json`, les arguments ou les journaux. En simulation uniquement, une chaîne non approuvée et un PFX sans mot de passe produisent des avertissements ; en exécution réelle ils bloquent la readiness. Le contrôle SAN analyse directement l'extension DER pour ne pas dépendre de la langue du système. Ces contrôles doivent encore être validés sur le poste de préparation avec le profil de simulation, puis sur un serveur réel avec une PKI approuvée. Le compte de service, SPN/Kerberos, ACL, pare-feu, sauvegarde/restauration, supervision et restriction de `AllowedHosts` restent à qualifier.


### P4.3.1 — copier les composants portables (runtime et passerelle)

Le script `deployment/scripts/Copy-PlanningGeniePortableComponents.ps1` copie uniquement les deux artefacts déjà construits : runtime Python embeddable et publication autonome de la passerelle .NET. Il exige une arborescence cible initialisée et des répertoires de destination vides. Le dossier `gateway\\config` peut exister s'il est vide ; il est toujours exclu de la copie.

Exemple d'aperçu (adapter les chemins aux artefacts réellement construits) :

```powershell
.\\deployment\\scripts\\Copy-PlanningGeniePortableComponents.ps1 \\
    -InstallRoot "D:\\PlanningGenie-P4.2-test" \\
    -PythonRuntimeSourcePath ".\\deployment\\artifacts\\runtime\\windows-server-2022\\python" \\
    -GatewaySourcePath ".\\deployment\\artifacts\\gateway\\win-x64-p3.4"
```

Le script vérifie la présence de `python.exe`, du manifeste et du profil Python, de l'exécutable gateway et de `appsettings.json`. Il contrôle le profil x64 autonome et impose la destination YARP `http://127.0.0.1:8000/`. Il refuse toute destination non vide plutôt que d'écraser un composant existant. Après inspection du rapport, la copie est déclenchée uniquement en ajoutant `-Apply`.

La copie exclut `gateway\\config` et ne touche pas aux répertoires `app`, `config`, `data`, `logs` et `backups`. Les certificats et secrets doivent être provisionnés séparément avec des ACL adaptées. Cette première version ne copie pas encore le code FastAPI : un paquet applicatif dédié sera défini séparément plutôt que de recopier la racine Git. Le script ne crée aucun service, ne modifie pas le pare-feu et ne réalise pas de retour arrière transactionnel ; valider d'abord aperçu et copie sur une arborescence de test isolée.


**Validation locale P4.3.1 — 16 décembre 2026 :** le script de copie a été exécuté avec `-Apply` sur l'arborescence isolée `D:\\PlanningGenie-P4.2-test`. Il a copié les 1 563 fichiers runtime Python et les 342 fichiers gateway prévus. L'utilisateur a confirmé que les exécutables et `appsettings.json` sont présents, que `gateway\\config` reste vide et que le fichier témoin de données conserve son contenu. Le script n'a pas copié les certificats, secrets ni données persistantes. La validation de hash de tous les fichiers et le démarrage des composants copiés restent des étapes distinctes.


**P4.3.2 — contrôle d'intégrité réussi, 16 décembre 2026 :** comparaison SHA-256 source/cible sur l'installation de test `D:\PlanningGenie-P4.2-test`. Les 1 563 fichiers Python et les 342 fichiers gateway (hors `config`) sont présents et identiques : 1 905 vérifications, 0 erreur. Étape suivante : tester l'interpréteur Python depuis le runtime copié. Aucun démarrage de gateway à ce stade.


**P4.3.3 — runtime portable copié validé, 16 décembre 2026 :** exécution directe de `D:\PlanningGenie-P4.2-test\runtime\python\python.exe` : Python 3.14.11 x64 ; `sys.executable` et `sys.prefix` confirment l'utilisation du runtime de destination. Imports FastAPI/Uvicorn/python-multipart/openpyxl OK ; OpenSSL 3.5.10 et SQLite 3.50.4 disponibles. Aucun serveur n'a été lancé.


**Inspection P4.3.4/P4.3.5 — installation de test, 16 décembre 2026 :** configuration statique confirmée : Kestrel HTTPS `0.0.0.0:8443`, chemin du certificat `config/gateway.pfx` (certificat volontairement absent), YARP `http://127.0.0.1:8000/`, audience `planninggenie-api`. `AllowedHosts: *` reste à restreindre au DNS prévu avant production. Aucune variable `PLANNINGGENIE_*` n'était définie. Les dossiers `config` et `gateway\config` sont vides. Aucun certificat ni secret n'a été copié ; l'unique résultat du filtre de noms est `Microsoft.Extensions.Configuration.UserSecrets.dll`, DLL du framework et non un secret. Ne pas démarrer la gateway avant configuration d'un certificat de test dédié et des variables requises.


### P4.4 — démarrage local et validation E2E de l'authentification, des sessions et du CSRF (16 décembre 2026)

Sur l'installation isolée `D:\PlanningGenie-P4.2-test`, le runtime Python embarqué, FastAPI/Uvicorn et la passerelle .NET autonome ont été démarrés ensemble. Uvicorn écoute uniquement sur `127.0.0.1:8000`; Kestrel HTTPS répond sur le port local 8443 et YARP cible `http://127.0.0.1:8000/`. Les tests ont été exécutés via `https://localhost:8443`, avec le mode d'identité fictive limité au loopback.

**Tests automatisés ciblés :** les groupes AUTH HTTP, contrat authentification/CSRF, signatures HMAC/anti-rejeu et sessions/expiration ont tous terminé avec ExitCode 0.

**Campagne E2E authentification et session — 8/8 réussis :**
- Connexion et session valides : HTTP 200.
- Déconnexion sans CSRF : HTTP 403 ; session toujours valide : HTTP 200.
- Déconnexion avec jeton CSRF erroné : HTTP 403 ; session toujours valide : HTTP 200.
- Déconnexion avec jeton CSRF valide : HTTP 200 ; réutilisation de la session révoquée : HTTP 401.

**Campagne E2E routes métier et origine — 8/8 réussis :**
- Connexion : HTTP 200.
- `POST /api/positions` sans CSRF : HTTP 403.
- `PATCH /api/agent/settings/colors` sans CSRF : HTTP 403.
- `DELETE /api/agent/settings/colors/1` sans CSRF : HTTP 403.
- Origine étrangère avec jeton CSRF valide : HTTP 403.
- Session conservée après les refus : HTTP 200.
- Déconnexion valide : HTTP 200 ; session révoquée : HTTP 401.

Les réponses de refus sont produites par le middleware transversal avant les traitements métier ; aucun corps de requête valide accompagné d'un jeton CSRF n'a été envoyé aux routes de mutation métier. Les deux campagnes ont utilisé des cookie jars séparés, conservés localement dans les journaux ; leurs valeurs ne doivent pas être publiées.

**Limites impératives :** cette recette valide le trajet local Kestrel → YARP → FastAPI → SQLite et les contrôles HTTP testés, pas l'authentification Windows réelle. Le certificat PFX de recette est auto-signé, avec SAN `localhost`, EKU client et serveur, chaîne non approuvée par une autorité de confiance et durée courte ; il est exclusivement local et ne doit pas être réutilisé. Le mode d'authentification utilisé est le handler fictif CONTOSO, strictement loopback. Aucun résultat ne qualifie Kerberos/Negotiate, SPN, DNS de production, certificat de production, ACL, compte de service, Windows Server réel ni charge multi-utilisateur.

**P4.5 — contrôles du certificat implémentés et testés en simulation, 16 décembre 2026 :** le script de readiness charge le PFX, valide la clé privée, la période de validité, l'EKU Server Authentication et le SAN DNS correspondant à `PublicOrigin`. Le parseur SAN DER a été corrigé pour parcourir la séquence ASN.1 externe avant les entrées DNS (commit `04ae78a`). Sur l'installation isolée, le certificat `CN=localhost` est reconnu : contrôle `Certificat HTTPS` PASS, SAN DNS=localhost, EKU serveur et clé privée présents, dates valides. La chaîne auto-signée non approuvée et le PFX sans mot de passe sont tous deux WARN en simulation. Le rapport indique `failedRequiredChecks=0`, `simulation=True` et `productionReady=False`. Cette validation a été effectuée sur Windows 11 avec profil Windows Server 2022 simulé ; elle ne qualifie aucun certificat ni serveur de production.

**Étapes restantes avant toute production :** obtenir un certificat approuvé avec SAN DNS réel, protéger le PFX/la clé privée avec un mot de passe et des ACL adaptées, restreindre `AllowedHosts` au DNS approuvé, puis préparer la recette AD/Negotiate/Kerberos, SPN, compte de service, ACL NTFS, pare-feu, sauvegarde/restauration, supervision et charge sur un véritable Windows Server. Ne pas réutiliser le certificat localhost ni le mode de développement de cette campagne.


## P4.6 — audit de confinement réseau (16 décembre 2026)

### Décisions d'architecture qui remplacent les hypothèses DNS précédentes

- PlanningGénie ne nécessite aucun accès Internet à l'exécution et ne doit contacter aucun service public ou tiers.
- Aucun DNS applicatif dédié ne sera créé. L'accès utilisateur est prévu via le nom réseau existant du serveur Windows, sur HTTPS et le port retenu. Le nom machine exact reste à relever sur le serveur cible ; il servira au SAN du certificat et à l'origine publique, sans créer d'alias DNS applicatif.
- Le partage réseau ne sert qu'à distribuer le lanceur statique. Le navigateur est redirigé vers l'origine HTTPS interne ; les appels API sont ensuite relatifs à cette même origine.
- Les échanges internes autorisés sont navigateur/poste → Kestrel, Kestrel → FastAPI sur loopback, FastAPI → SQLite locale, et les communications nécessaires à l'authentification Windows/AD. Un relais SMTP n'est autorisé que s'il est explicitement confirmé comme interne et approuvé ; aucune destination externe ne doit être configurée.

### Résultats statiques observés sur la branche

- Dépendance externe bloquante : html/index.html, html/agent/agent.html, html/admin/admin.html, html/manager/manager.html et html/manager/delegations.html chargent Tailwind depuis https://cdn.tailwindcss.com. Ces pages ne sont donc pas autonomes hors ligne aujourd'hui. html/secretariat/secretariat.html ne présente pas cette référence dans son en-tête.
- Les scripts applicatifs examinés utilisent des URL relatives (/api/...) pour les appels métier ; aucun endpoint HTTP externe n'a été observé dans les fichiers JS principaux examinés.
- Le lanceur deployment/launcher/index.html ne fait pas d'appel fetch depuis file:// ; il redirige vers une origine HTTPS configurée. Son générateur accepte actuellement toute origine HTTPS syntaxiquement valide : la restriction à une adresse interne devra être explicitée dans le contrôle de configuration.
- La passerelle utilise Kestrel sur 0.0.0.0:8443 et YARP vers http://127.0.0.1:8000/. Le backend est bien limité à loopback. AllowedHosts vaut actuellement * et doit être restreint au nom réseau réel du serveur, sans inventer de DNS applicatif.
- Les notifications utilisent SMTP configurable par SMTP_HOST, SMTP_PORT et SMTP_SECURITY. Le code ne garantit pas à lui seul que l'hôte SMTP est interne : la configuration de production devra imposer un relais interne autorisé, ou désactiver les notifications tant qu'il n'est pas fourni. Ne pas configurer un SMTP public.
- Le script de préparation du runtime exécute pip install vers un répertoire cible. Cette opération appartient à la construction du package sur la machine de préparation, jamais au serveur en production. Les roues/dépendances doivent être préassemblées et vérifiées avant transfert ; aucun pip, NuGet ou téléchargement de dépendance ne doit être exécuté au démarrage.

Cet audit est une inspection statique ciblée des points d'entrée, pages principales, scripts applicatifs principaux, passerelle, notifications et script de construction. Il ne constitue pas encore une preuve exhaustive d'absence de toute communication sortante. Une campagne de recherche sur tous les fichiers, puis un test réseau en environnement isolé avec journalisation/filtrage des sorties, restent requis.

### Correctifs à réaliser avant qualification hors ligne

1. Remplacer le chargement Tailwind CDN par une feuille CSS compilée et servie localement, versionnée dans le package. La compilation doit être faite sur la machine de préparation ; aucun CDN ni Node/npm ne sera requis sur le serveur.
2. Ajouter un contrôle de configuration qui refuse les origines de lanceur non internes selon la politique retenue et documente l'usage du nom machine existant.
3. Remplacer AllowedHosts: * par une configuration explicite liée au nom machine réellement utilisé ; le nom sera relevé sur le serveur cible avant génération du certificat et configuration finale.
4. Encadrer SMTP par une liste/validation de relais internes approuvés et désactiver l'envoi si aucun relais interne n'est configuré.
5. Vérifier les communications sortantes par inspection complète du dépôt et par essai réseau contrôlé ; la politique pare-feu serveur doit refuser les sorties Internet non nécessaires tout en autorisant les flux internes indispensables (notamment AD/DNS et relais SMTP approuvé si utilisé).

Aucune modification de configuration de production, de certificat, de pare-feu, de DNS, de service ou de données n'a été effectuée dans cet audit.



## P4.7 — préparation de compilation frontend hors ligne

Un pipeline de compilation local est ajouté. Le CSS a été généré, versionné et relié aux cinq pages qui utilisaient le CDN Tailwind. La recette visuelle et fonctionnelle des cinq pages a été confirmée par l'utilisateur le 17 décembre 2026. Le test avec accès Internet bloqué reste distinct et non effectué à ce stade.

- Configuration Tailwind CLI épinglée à la version 3.4.17 : deployment/frontend/tailwind.config.cjs.
- Feuille d'entrée : deployment/frontend/tailwind.input.css.
- Script PowerShell : deployment/scripts/Build-PlanningGenieOfflineFrontend.ps1.
- Sortie attendue : html/assets/css/planninggenie.css.
- Le scan Tailwind couvre les fichiers HTML/JS sous html, les templates HTML/JS et les sources Python pour récupérer les classes statiques utilisées par les vues et fragments.
- Les couleurs Marianne sont basées sur des variables CSS afin de préserver les palettes distinctes des pages d'accueil, Agent, Administration et Manager dans une feuille compilée commune.
- La compilation s'exécute sur la machine de préparation. Sans -TailwindCliPath, npx récupère la version épinglée ; cette opération peut nécessiter Internet sur la machine de préparation. Le serveur cible n'exécute jamais Node, npm ou npx.
- Le script refuse un CSS absent, anormalement petit ou contenant des ressources externes réellement utilisées dans `url()` ou `@import`. Les commentaires CSS sont exclus du contrôle (notamment l'URL documentaire de la licence MIT Tailwind), car ils ne déclenchent aucun chargement réseau.

**État au 17 décembre 2026 :** la compilation Tailwind 3.4.17 a réussi sur le poste de préparation ; le fichier `html/assets/css/planninggenie.css` (31 046 octets) a été versionné dans le commit `7213173`. Les cinq pages `html/index.html`, `html/agent/agent.html`, `html/admin/admin.html`, `html/manager/manager.html` et `html/manager/delegations.html` chargent maintenant cette feuille locale et ne chargent plus `cdn.tailwindcss.com`. Les palettes Marianne spécifiques à l'accueil/Agent, Administration et Manager sont conservées via variables CSS propres à chaque page. Le contrôle CSS a ignoré les commentaires et n'a détecté aucune ressource externe dans `url()` ou `@import`. Les références CDN ont été retirées des cinq pages connues ; la recherche GitHub ne retourne plus de correspondance pour `cdn.tailwindcss.com`. Une revue statique des modules JavaScript et fragments HTML confirme que les classes utilisées dans les interfaces construites dynamiquement sont, dans les cas examinés, écrites littéralement dans les sources et donc détectables par le scan Tailwind configuré sur `html/**/*.{html,js}`. Les classes de navigation, grilles adaptatives, badges conditionnels, menus et modales examinés sont présentes dans le CSS compilé (contrôle ciblé des sélecteurs). **Recette visuelle et fonctionnelle validée le 17 décembre 2026** : l'utilisateur a confirmé que la recette des cinq pages était bonne après retrait du CDN et chargement de la feuille compilée locale. Cette validation couvre le parcours navigateur essayé, mais ne vaut pas preuve d'absence de trafic externe. **Reste à faire :** effectuer une recette avec accès Internet bloqué et vérifier les connexions sortantes. Le frontend ne doit pas encore être déclaré entièrement autonome hors ligne tant que ce test distinct n'est pas passé.


### Complément de recette réseau sans élévation de privilèges — 17 décembre 2026

- La recette des cinq pages a été répétée dans une instance Edge dédiée avec un profil distinct et un proxy local volontairement inaccessible ; les exceptions localhost/127.0.0.1/[::1] ont permis de conserver l'accès à FastAPI local. L'utilisateur confirme que la recette fonctionne. Ce test isole les requêtes du navigateur, mais ne constitue pas un blocage réseau du processus serveur.
- Une observation en lecture seule des connexions TCP établies des processus Uvicorn/reloader pendant 60 secondes de navigation n'a relevé aucune connexion TCP vers une adresse publique. Il s'agit d'une observation ponctuelle : elle ne couvre pas exhaustivement UDP/DNS, les connexions trop brèves ou les tentatives échouées.
- Revue statique ciblée du backend à la révision 20cab421eaf5940b12ecbfc521ce5ce8c982a1eb : aucun client HTTP générique (requests/httpx/urllib/aiohttp) n'a été identifié dans les fichiers applicatifs inspectés. Le mécanisme réseau sortant explicite identifié est SMTP via `smtplib` dans `services/email_notifications.py`, appelé par le job planifié `jobs/send_scheduled_notification.py`. Il doit rester désactivé tant qu'un relais SMTP interne approuvé n'est pas configuré ; le code ne force pas lui-même le caractère interne de `SMTP_HOST`.
- Les appels frontend examinés restent relatifs à l'origine applicative. La feuille CSS compilée est locale et les cinq pages testées n'ont plus de dépendance Tailwind CDN.
- Tous ces contrôles ont été réalisés sans privilèges administrateur et sans modifier le pare-feu, la configuration réseau, les données ou les processus de l'application.

**Conclusion provisoire :** la recette navigateur en mode proxy inaccessible est validée et aucune connexion TCP publique du backend n'a été observée pendant la fenêtre de surveillance. L'autonomie hors ligne complète n'est pas encore certifiée : une inspection exhaustive des points d'entrée réseau et un test contrôlé couvrant également UDP/DNS restent à réaliser. Pour la production, aucune sortie Internet n'est requise ; seul un relais SMTP interne explicitement approuvé peut être autorisé si les notifications sont conservées.


### Audit statique étendu des communications — 17 décembre 2026

Inspection complémentaire de la révision `6cc051a59f9d662d2857b14948b86d7d1eaeb897` : sources Python applicatives, passerelle C#/.NET, scripts PowerShell de déploiement, pages HTML, modules JavaScript et CSS compilé.

- Aucun appel HTTP vers un service externe n'a été identifié dans les modules applicatifs Python inspectés. Les occurrences de `urllib.parse` servent uniquement à analyser/normaliser des URL et ne réalisent pas de requête réseau.
- Les appels API frontend examinés utilisent des chemins relatifs à l'origine de l'application ; aucun `fetch()` vers une URL HTTP(S) absolue, WebSocket externe, script CDN ou feuille de style distante n'a été identifié dans les 48 ressources HTML/JS/CSS examinées. L'unique URL HTTPS retrouvée dans le CSS compilé est le commentaire de licence Tailwind, non une ressource chargée.
- Le seul client réseau applicatif explicite identifié est SMTP (`smtplib`) dans `services/email_notifications.py`, utilisé par le test d'envoi Admin et le job de notifications planifiées. Aucun garde-fou de code n'impose que `SMTP_HOST` soit un relais interne : laisser SMTP non configuré et désactiver les envois jusqu'à approbation d'un relais interne.
- La passerelle utilise YARP vers `http://127.0.0.1:8000/`. En mode production, ASP.NET Core Negotiate s'appuie sur l'authentification Windows/SSPI ; les échanges avec les services du domaine/contrôleurs AD et la résolution DNS interne sont des communications d'infrastructure attendues, pas des accès Internet applicatifs.
- `Build-PortableRuntime.ps1` exécute `pip install` pour assembler le runtime sur le poste de préparation. Cela ne doit pas être exécuté sur le serveur cible. Les scripts de démarrage n'ont pas de téléchargement de dépendances identifié.
- Les scripts d'audit/configuration peuvent effectuer une résolution DNS du nom de serveur ; cette vérification est une opération d'administration/qualification et non une dépendance d'exécution Internet.

**Limites :** cet audit est statique sur les sources du commit indiqué et ne couvre pas toutes les dépendances binaires transitives ni les comportements de Windows/SSPI. La capture TCP précédente n'a détecté aucune destination publique pendant 60 secondes, mais ne couvre pas UDP/DNS ni les tentatives très brèves. Une vérification locale des journaux DNS disponibles et des endpoints UDP est donc la prochaine étape sans élévation de privilèges. Aucune règle pare-feu, donnée ou configuration d'exécution n'a été modifiée.


### Verrouillage des dépendances Python de production — 17 décembre 2026

Le fichier `requirements.txt` est désormais épinglé à des versions exactes issues du runtime Python 3.14.11 x64 qualifié localement. La dépendance `uvicorn[standard]` a été remplacée par `uvicorn` sans extras : l'application ne déclare pas de routes WebSocket et le démarrage de production ne doit pas utiliser `--reload`. Les composants facultatifs `watchfiles`, `websockets`, `httptools`, `python-dotenv` et `PyYAML` ne sont donc plus demandés par le manifeste de production. Les outils de test restent dans `requirements-dev.txt`.

**Validation encore requise sur le poste de préparation :** reconstruire un runtime dans un nouveau répertoire d'artefacts (ne pas remplacer le runtime déjà qualifié), vérifier le manifeste et les imports, puis exécuter la suite complète de tests et une recette HTTP/HTTPS. Ne pas lancer `Build-PortableRuntime.ps1 -Force` sur un répertoire contenant un runtime ou des données à préserver.

**Blocage d'exploitation à résoudre avant de déclarer la portabilité terminée :** `Start-PlanningGenie.ps1` est encore le prototype historique Uvicorn HTTPS direct. Il ne doit pas être utilisé en production. Le script cible devra orchestrer Uvicorn HTTP sur loopback et la passerelle Kestrel HTTPS, injecter les secrets par un mécanisme protégé propre au compte de service, gérer proprement les deux processus et leurs journaux, et être testé avec un compte non administrateur. La tâche de démarrage automatique et les droits d'installation initiale resteront une opération ponctuelle de préparation/administration.


### Isolation du runtime Python embeddable — 17 décembre 2026

La première reconstruction avec les 17 versions épinglées a révélé que import site dans python314._pth ajoutait le répertoire utilisateur %APPDATA%\\Python\\PythonXY\\site-packages au sys.path. Le runtime chargeait donc les versions locales épinglées, mais exposait aussi les anciens paquets du profil Windows (dont watchfiles, websockets et httptools). Le script Build-PortableRuntime.ps1 a été corrigé : il ajoute explicitement Lib\\site-packages au _pth sans importer site, et vérifie que le site utilisateur n'est pas dans sys.path. Les fichiers du runtime déjà construit ne sont pas modifiés ; reconstruire dans un nouveau dossier après récupération du correctif.


### Suite complète de tests avec dépendances verrouillées — 17 décembre 2026

La suite a été exécutée dans un worktree Git détaché et un répertoire de dépendances temporaires, sans utiliser ni modifier le dossier de travail courant, ses fichiers non suivis ou sa fixture SQLite locale. Les dépendances applicatives correspondent aux 17 versions épinglées de `requirements.txt` ; `httpx==0.28.1` a été ajouté uniquement à l'environnement temporaire de test.

**Résultat : 185 tests exécutés, 185 réussis, 0 échec, 0 erreur, en 20,897 secondes (code retour 0).** La première tentative avait échoué à l'import de 13 modules car le mode `APP_ENV=test` n'autorise pas HTTP ; la relance a utilisé explicitement `APP_ENV=development`, `APP_ALLOW_LOCAL_HTTP=true`, `APP_PUBLIC_ORIGIN=http://localhost:8001`, le test login désactivé et un `APP_DB_PATH` temporaire. Aucun test SMTP réel n'a été déclenché ; les transports SMTP sont simulés par les tests.

**Limite :** cette suite a utilisé l'interpréteur système Python 3.14.2 avec les paquets exacts dans un répertoire temporaire, et non le Python embeddable 3.14.11. Le runtime portable embeddable a été vérifié séparément (versions verrouillées et exclusion du site utilisateur). Il reste à exécuter la suite depuis ce runtime portable, puis à construire et tester l'orchestrateur de production Kestrel HTTPS + Uvicorn HTTP loopback. Cette validation ne qualifie pas encore un vrai Windows Server, Kerberos/SPN, certificat de production, ACL ou service Windows.


### Suite complète avec le runtime Python embeddable — 17 décembre 2026

La suite complète a ensuite été exécutée avec le runtime réellement assemblé : Python embeddable **3.14.11 x64**, depuis le worktree Git temporaire. Le répertoire de dépendances de test temporaire a été ajouté explicitement au `sys.path`, ainsi que la racine du worktree ; aucun changement n'a été apporté au fichier `python314._pth` ni aux paquets du runtime. Les 17 dépendances applicatives correspondent aux versions exactes épinglées dans `requirements.txt`. `httpx==0.28.1` est présent uniquement dans le répertoire temporaire de test.

**Résultat communiqué par l'utilisateur : 185 tests exécutés, 185 réussis, 0 échec, 0 erreur, en 21,399 secondes (code retour 0).** L'exécution a utilisé explicitement `APP_ENV=development`, `APP_ALLOW_LOCAL_HTTP=true`, `APP_PUBLIC_ORIGIN=http://localhost:8001`, `APP_ENABLE_TEST_LOGIN=false` et une base SQLite située dans le répertoire temporaire de test. Le chemin du site utilisateur Windows était absent de `sys.path`.

Cette campagne valide l'exécution de la suite applicative sous le runtime embeddable isolé sur le poste Windows 11 de préparation. Elle ne constitue pas encore une validation sur un véritable Windows Server, ni une qualification de Kerberos/Negotiate, SPN, certificat de production, ACL, service Windows ou charge multi-utilisateur. Le warning de dépréciation émis par Starlette au sujet de l'utilisation de HTTPX dans TestClient a été observé ; il n'a provoqué aucun échec et devra être évalué séparément avant une éventuelle évolution des dépendances.


### Correctif de démarrage avec Python embeddable isolé — 17 décembre 2026

L'orchestrateur cible `deployment/scripts/Start-PlanningGenieServer.ps1` a été corrigé après constat que le runtime Python embeddable isolé n'ajoute pas le répertoire courant à `sys.path` : le fichier `python314._pth` contient `python314.zip`, `.` et `Lib\\site-packages`, mais le point `.` est résolu depuis le répertoire du runtime, pas depuis le répertoire de travail de l'application. Le mécanisme `PYTHONPATH` n'est pas retenu car le runtime _pth isolé ignore les variables d'environnement Python.

Le script génère désormais un petit bootstrap Python temporaire dans `logs`, insère explicitement le chemin absolu de `app` dans `sys.path`, puis démarre Uvicorn via `uvicorn.run()` sur `127.0.0.1:8000`, avec un seul worker. Le bootstrap est supprimé à l'arrêt de l'orchestrateur ; les journaux stdout/stderr restent conservés. Le fichier `python314._pth` et le runtime portable ne sont pas modifiés, et le site utilisateur Windows reste exclu.

**État : correctif commité, non encore exécuté localement.** Étape de recette suivante : parser le script, vérifier la syntaxe du bootstrap avec le Python embeddable, puis effectuer un démarrage complet FastAPI + Kestrel avec secrets/certificat de test isolés, contrôler les health checks et l'arrêt. Aucun test ne doit utiliser la base métier ni le certificat de production. Cette modification ne qualifie pas encore un vrai Windows Server.

### Fiabilisation de la sonde HTTPS et de l'arrêt de l'orchestrateur — 17 décembre 2026

À la suite de la recette locale Kestrel + YARP + FastAPI, le contrôle HTTPS a répondu HTTP 200 avec validation TLS standard depuis PowerShell et depuis .NET HttpClient. La sonde de démarrage initiale, limitée à trois secondes, était donc trop courte et masquait les exceptions de résolution, connexion et TLS. Elle utilise maintenant un délai de dix secondes et conserve le dernier statut/diagnostic pour l'inclure dans l'erreur de démarrage.

Le nettoyage des processus a également été renforcé : arrêt direct du PID détenu par l'orchestrateur, repli sur Stop-Process -Force sous le même compte, attente de fin et vérification de l'état final. Le bootstrap Python temporaire n'est supprimé que si FastAPI a confirmé son arrêt ; en cas d'échec, il est conservé pour diagnostic.

**Correctif commité sur deployment/production-orchestrator :** `6d61cd3`.

**Statut :** correctif publié, mais pas encore retesté localement. La recette précédente a montré que les deux processus pouvaient survivre à la fin de la commande PowerShell ; il faut donc revalider un démarrage complet, une demande d'arrêt par fichier, la libération effective des ports 8000/18443 et le comportement Ctrl+C. La machine de préparation est en WORKGROUP et ne permet pas de qualifier Kerberos/AD. Aucun processus actuellement démarré, fichier de données, certificat ou secret n'a été modifié par ce correctif.

### Compatibilité de la sonde HTTP avec Windows PowerShell 5.1 — 17 décembre 2026

Le premier nouvel essai a échoué avant le démarrage de Kestrel : Windows PowerShell n'avait pas chargé l'assembly .NET Framework `System.Net.Http`, et `New-Object System.Net.Http.HttpClientHandler` a levé une erreur de type introuvable. Le script charge maintenant explicitement l'assembly avec `Add-Type -AssemblyName System.Net.Http` et construit `HttpClientHandler` / `HttpClient` avec `::new()`. Correctif publié : `430c9ac`. La syntaxe et l'exécution locale de ce correctif restent à valider après récupération.


### Préparation de la tâche de démarrage Windows — 17 décembre 2026

La recette locale de l'orchestrateur est maintenant positive sur le poste Windows 11 de préparation : FastAPI répond sur `127.0.0.1:8000`, Kestrel HTTPS répond sur `0.0.0.0:18443`, le health check Gateway retourne HTTP 200, OpenAPI est accessible via YARP en HTTP 200 et l'arrêt Ctrl+C libère les deux ports. Cette machine est en WORKGROUP ; elle ne qualifie ni Negotiate/Kerberos ni le comportement d'un compte de service sur Windows Server.

Le script `Register-PlanningGenieServerTask.ps1` a été corrigé pour ne plus enregistrer une tâche qui dépend du clone Git de la machine de préparation : il installe une copie du script d'orchestration dans `<InstallRoot>\\scripts\\Start-PlanningGenieServer.ps1`, puis la tâche référence cette copie. La copie est créée uniquement si elle est absente ; si un fichier différent existe déjà, l'enregistrement est refusé et le fichier est préservé. Le script de démarrage doit donc voyager avec le paquet installé.

**Sécurité et limites à qualifier avant d'activer la tâche :** les secrets actuels sont protégés par DPAPI-CurrentUser et ne sont déchiffrables que par le même compte Windows qui les a créés. Le compte configuré dans la tâche doit donc correspondre exactement à `createdFor`. Le planificateur stocke le mot de passe du compte via son mécanisme de gestion des tâches ; un changement de mot de passe peut nécessiter la mise à jour de la tâche. Le compte doit disposer du droit « Ouvrir une session en tant que tâche » et des ACL NTFS nécessaires sur app, runtime, gateway, config, data et logs. L'enregistrement d'une tâche au déclencheur système peut être soumis à la stratégie locale/de domaine et peut nécessiter une intervention initiale de l'administrateur. Le niveau d'exécution reste `Limited` : la tâche n'est pas élevée.

**Non validé :** enregistrement/exécution réelle de la tâche au démarrage, déchiffrement DPAPI dans une session non interactive après redémarrage, renouvellement du mot de passe du compte, récupération après panne, et exécution sous un compte dédié/gMSA. La recette de la tâche ne doit pas être lancée sur le poste WORKGROUP comme si elle qualifiait la production AD. L'objectif reste une exploitation quotidienne sans droits administrateur ; l'installation initiale et l'octroi des droits Windows/AD peuvent nécessiter une intervention ponctuelle autorisée.


### Durcissement de l'enregistrement de la tâche planifiée — 17 décembre 2026

Le script `Register-PlanningGenieServerTask.ps1` effectue désormais les contrôles DPAPI/identité et vérifie l'absence d'une tâche de même nom avant toute création de dossier ou copie de script. Une tâche déjà existante entraîne un refus explicite : aucun `-Force` ne vient la remplacer. Une copie de démarrage différente déjà présente dans `<InstallRoot>\\scripts` est également préservée et provoque un refus. La copie du script portable est différée jusqu'après les contrôles et la saisie des identifiants ; une annulation de la boîte de dialogue est traitée explicitement.

Correctif publié sur `deployment/production-orchestrator` : `494b24c`. La syntaxe et le comportement de précontrôle restent à vérifier après récupération. Aucun enregistrement de tâche n'a été exécuté dans le cadre de ce correctif.


### Vérification stricte de l'enregistrement de la tâche — 17 décembre 2026

Un essai local a révélé que `Register-ScheduledTask` pouvait renvoyer une erreur d'accès refusé sans interrompre le script, qui affichait alors à tort un message de succès. Le script impose désormais `-ErrorAction Stop` et n'annonce la réussite qu'après confirmation de la tâche par `Get-ScheduledTask -ErrorAction Stop`. Le refus Windows observé sur le poste WORKGROUP ne crée pas de tâche. La copie du script de démarrage déjà déposée dans le dossier de recette est conservée.

Correctif : `8f552aa`. L'enregistrement de tâche n'est pas validé ; la recette doit être répétée uniquement sur un serveur/VM adapté avec les droits et la stratégie de sécurité appropriés.


### Protection des secrets DPAPI par ACL NTFS — 17 décembre 2026

Le provisionnement des secrets crée désormais un fichier temporaire à nom aléatoire dans le dossier de configuration, protège sa DACL avant d'y écrire le JSON, puis le déplace vers la destination sans écrasement. Les seules identités autorisées sont le compte Windows courant, LocalSystem et le groupe local Administrateurs ; l'héritage des permissions du parent est désactivé sur le fichier. Le script de démarrage vérifie cette DACL protégée avant de lire/déchiffrer les secrets et refuse toute identité supplémentaire, règle de refus, permission incomplète ou héritage résiduel.

Cette protection vise le fichier de secrets, pas l'ensemble du dossier config ni le PFX. Le compte d'exploitation doit disposer des droits nécessaires aux autres fichiers de configuration. Le fichier DPAPI existant n'est pas migré automatiquement : il doit être sauvegardé puis reprovisionné explicitement sous l'identité d'exploitation après validation. Aucun fichier de l'installation de test n'a été modifié par ce changement de code.

Qualification restante : parser et tester les deux scripts après récupération ; créer un nouveau fichier de secrets dans un dossier de recette distinct ; vérifier ses ACL et le refus au démarrage d'un fichier volontairement trop permissif, sans toucher au fichier existant. La tâche non interactive et le redémarrage restent à qualifier sur le Windows Server cible.


Correctif de compatibilité Windows PowerShell 5.1 : les cmdlets `Get-Acl` et `Set-Acl` utilisent leur paramètre `-Path` (et non `-LiteralPath`). Le chemin temporaire est généré par le script dans le dossier de configuration validé. Le message final précise désormais que la DACL du fichier est privée ; le dossier parent n'est pas présenté à tort comme restreint.


Complément Windows PowerShell 5.1 : `New-Item` utilise également `-Path` et non `-LiteralPath` pour créer le fichier temporaire protégé. Les appels ACL et création de fichier ont été harmonisés avec les paramètres réellement pris en charge par Windows PowerShell 5.1.


Compatibilité Windows PowerShell 5.1 du contrôle de démarrage : `Start-PlanningGenieServer.ps1` lit la DACL du fichier DPAPI avec `Get-Acl -Path` (et non `-LiteralPath`), conformément aux paramètres pris en charge par cette version.
