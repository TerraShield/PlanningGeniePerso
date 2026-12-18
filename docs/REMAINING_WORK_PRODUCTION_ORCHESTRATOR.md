# Points restants — orchestrateur de production Windows

Dernière revue documentaire : 18 décembre 2026. Ce registre concerne les scripts d'orchestration de production désormais présents dans `main` (notamment après l'intégration de la documentation du PR #8). La présence des scripts dans le dépôt ne signifie pas que le déploiement Windows Server/AD est qualifié.

## Bloquants à traiter avant une mise en production

### 1. Origine réseau : IP ou DNS

Le script `deployment/scripts/Start-PlanningGenieServer.ps1` valide actuellement l'origine publique avec `Uri.CheckHostName(...)=Dns` et rejette donc une adresse IP. Cela ne correspond pas à la contrainte initiale qui autorise une adresse IP privée et un port, sans DNS applicatif dédié.

À faire :
- décider si l'origine de production sera une IP privée ou un nom DNS ;
- si l'IP doit être prise en charge, adapter la validation sans affaiblir les contrôles d'origine ;
- vérifier que le certificat HTTPS possède un SAN correspondant exactement à l'adresse IP ou au nom retenu ;
- tester l'accès navigateur et l'authentification Windows avec cette origine.

### 2. Chemin par défaut du fichier DPAPI

Le script `deployment/scripts/Set-PlanningGenieSecrets.ps1` construit son chemin de configuration par défaut relativement à `$PSScriptRoot` avec deux niveaux `..\..\config`. Lorsque le script est installé dans `<InstallRoot>\scripts`, ce chemin sort de la racine d'installation au lieu de viser `<InstallRoot>\config`.

À faire :
- corriger le chemin par défaut vers `..\config` ou rendre le chemin obligatoire ;
- ajouter un test de chemin couvrant l'arborescence installée ;
- vérifier que le script de démarrage lit exactement le même fichier.

### 3. Tâche Windows au démarrage (AtStartup)

La recette locale interactive FastAPI + Gateway a été documentée, mais l'enregistrement et l'exécution non interactive de la tâche au démarrage ne sont pas qualifiés sur Windows Server membre AD.

À faire :
- valider la création de tâche avec le compte d'exploitation réellement retenu ;
- démontrer un démarrage après redémarrage du serveur sans ouverture de session ;
- confirmer le droit « Ouvrir une session en tant que tâche », les ACL et le comportement de reprise après échec ;
- confirmer l'arrêt propre des processus enfants et la libération des ports.

### 4. DPAPI et identité du compte d'exploitation

Les secrets sont protégés avec DPAPI `CurrentUser`. Ils ne sont déchiffrables que par le même compte Windows que celui qui les a créés. Le provisionnement, l'exécution de la tâche et les changements de mot de passe doivent donc être cohérents.

À faire :
- arrêter le choix du compte de service ;
- provisionner les secrets sous cette identité précise ;
- tester le déchiffrement après redémarrage, dans le contexte non interactif de la tâche ;
- décider explicitement si gMSA est requis. Le parcours actuel `Get-Credential` / mot de passe ne démontre pas la prise en charge gMSA.

### 5. Recette des derniers correctifs

Plusieurs derniers correctifs PowerShell/DPAPI sont documentés comme publiés mais non retestés après récupération.

À faire :
- parser tous les scripts avec Windows PowerShell 5.1 ;
- tester les scénarios positifs et les refus attendus dans un répertoire de recette isolé ;
- refaire le cycle démarrage, health check, arrêt, contrôle des ports et conservation des journaux ;
- ne pas utiliser la base métier, les secrets réels ou le certificat de production pendant ces tests.

## Qualification infrastructure encore nécessaire

- Windows Server cible et architecture x64 réellement retenus ;
- appartenance AD, SPN HTTP, Kerberos/Negotiate et politique NTLM ;
- certificat HTTPS et chaîne de confiance installée sur les postes ;
- pare-feu limité au réseau interne et Gateway seule exposée ;
- ACL NTFS du compte d'exploitation sur code, runtime, Gateway, données, journaux et sauvegardes ;
- disque NTFS local pour SQLite, sauvegarde cohérente et test de restauration ;
- antivirus/EDR/AppLocker/WDAC et autorisation d'exécuter le package ;
- test de charge et contention SQLite avec le nombre d'utilisateurs attendu.

## Contraintes à préserver

- aucun agent ni logiciel à installer sur les postes utilisateurs ;
- accès utilisateur via navigateur ;
- FastAPI accessible uniquement sur `127.0.0.1:8000` ;
- seule la Gateway HTTPS est exposée sur le réseau ;
- base SQLite sur disque local du serveur, jamais sur le partage SMB ;
- aucune dépendance Internet en installation ou en production ;
- aucun secret, certificat ou mot de passe dans le dépôt ;
- ne pas démarrer ni modifier l'environnement de production pendant les validations.

## Statut

Ce document est un registre de travail. Les points ci-dessus ne sont pas réputés résolus par la simple fusion du code dans `main`. La mise en production reste interdite tant que les validations bloquantes et infrastructure ne sont pas terminées.
