# Architecture cible — orchestrateur multi-session sans service Windows

Statut : conception + premier prototype d'élection/énumération WTS ajouté dans `deployment/session-agent/`. Le prototype compile et ses scénarios locaux d'élection/reprise ont été testés manuellement ; CI et recette Windows Server multi-session restent à confirmer.
Branche de conception : `feature/session-aware-user-orchestrator-design`.
Base : `deployment/production-orchestrator` au commit `fb518c970e2c8ff57150147f11a232d1147f7ede`.
Objectif utilisateur : aucun administrateur requis pour installer/configurer/lancer/exploiter PlanningGénie, sous réserve des politiques et prérequis réseau déjà présents sur le serveur.

## 1. Comportement attendu

PlanningGénie doit être actif tant qu'au moins une session Windows utilisateur existe sur le serveur, y compris si une session est verrouillée ou déconnectée (RDP déconnecté, fenêtre cliente fermée sans fermeture de session). Le changement rapide d'utilisateur ne doit pas arrêter l'application. La dernière fermeture réelle de session entraîne un arrêt propre. Une nouvelle ouverture de session entraîne un redémarrage automatique. Un crash de FastAPI ou de la Gateway doit être détecté et réparé automatiquement.

Une seule instance FastAPI et une seule Gateway doivent écouter à la fois. Le serveur HTTP doit rester sur le port configuré, la Gateway Kestrel en HTTPS et FastAPI uniquement sur loopback HTTP. Le frontend, les journaux et la base restent locaux.

## 2. Mécanisme de lancement sans tâche planifiée ni service

- Installer un petit agent utilisateur dans le profil de chaque compte Windows autorisé à héberger l'application.
- Enregistrer son démarrage dans le mécanisme de démarrage de session de ce profil (clé HKCU Run ou dossier Startup), sans tâche au déclencheur système.
- Chaque agent s'exécute avec les droits limités de son utilisateur. Il ne demande ni élévation UAC ni privilège de service.
- L'agent observe les changements d'état des sessions Windows et réconcilie régulièrement l'état réel avec les notifications. Les événements à traiter comprennent logon/logoff, connect/disconnect RDP, lock/unlock. Le verrouillage et la déconnexion RDP ne sont pas des fins de session.
- L'agent doit pouvoir énumérer les sessions et déterminer si au moins une session utilisateur pertinente existe. Les notifications seules ne suffisent pas : une réconciliation périodique est nécessaire pour couvrir les événements perdus et les démarrages tardifs.
- Un mécanisme d'élection inter-session (mutex nommé avec ACL explicite ou verrou équivalent) désigne un seul agent responsable du lancement. L'agent leader démarre les deux processus enfants et les supervise. Les autres agents restent en attente et surveillent la disponibilité.
- Lorsqu'un leader reçoit son propre logoff, il tente l'arrêt gracieux. Si sa session est détruite brutalement, les autres agents constatent la disparition du serveur, attendent la libération du verrou puis élisent un nouveau leader.
- À la dernière session fermée, l'agent leader arrête FastAPI puis la Gateway (ou selon l'ordre d'arrêt vérifié), attend la fin effective des processus et libère l'élection.

L'API Windows `WTSRegisterSessionNotification` / `WM_WTSSESSION_CHANGE` fournit des notifications de changement d'état, notamment logon, logoff, verrouillage, déverrouillage, connexion et déconnexion distante. Le prototype doit vérifier les droits et la couverture réels de `NOTIFY_FOR_ALL_SESSIONS` sous Windows Server cible. Il ne faut pas supposer que la notification globale sera disponible dans toute stratégie serveur sans recette.

Références Microsoft :
- https://learn.microsoft.com/fr-fr/windows/win32/api/wtsapi32/nf-wtsapi32-wtsregistersessionnotification
- https://learn.microsoft.com/fr-fr/windows/win32/termserv/wm-wtssession-change

## 3. État du prototype d'élection et gestion des erreurs WTS

Le prototype `deployment/session-agent/` utilise un mutex global à ACL explicite et interroge WTS toutes les deux secondes. Les essais manuels rapportés sur Windows 10 Home ont confirmé : compilation .NET 10, élection exclusive entre deux processus dans une même session, relève après arrêt propre et récupération du mutex abandonné après terminaison forcée du leader. Ces essais n'établissent pas le fonctionnement entre deux comptes ni sur Windows Server.

Le code traite maintenant les erreurs WTS de façon conservatrice :
- un échec de `WTSEnumerateSessions` conserve le leadership et déclenche une nouvelle tentative au cycle suivant ;
- un échec de `WTSQuerySessionInformation(WTSUserName)` rend le relevé complet inconnu ; il n'est plus converti en nom d'utilisateur vide ;
- l'agent journalise l'incident une seule fois tant que l'erreur persiste, puis journalise le rétablissement ;
- aucun relevé incomplet ou inconnu n'est publié comme un décompte de sessions, afin qu'une future logique d'arrêt ne puisse pas le prendre pour un logoff.

Cette correction ne crée pas encore la logique d'arrêt de dernière session : aucun enfant applicatif n'est lancé ni supervisé. La compilation de cette révision et son test de non-régression WTS restent à effectuer par l'utilisateur sur le worktree isolé.

## 4. Point bloquant à traiter : identité, secrets et données partagés

Le lanceur actuel repose sur DPAPI `CurrentUser` et sur une DACL du fichier de secrets qui n'autorise que l'identité de provisionnement, SYSTEM et Administrateurs. C'est incompatible avec la reprise par un autre utilisateur : cet autre compte ne peut ni déchiffrer les secrets, ni nécessairement lire le fichier.

La documentation Microsoft précise que DPAPI protège par défaut pour le même compte utilisateur ; le drapeau `CRYPTPROTECT_LOCAL_MACHINE` permet à tout utilisateur de la machine de déchiffrer les données. Ce dernier choix élargit donc fortement le périmètre de confiance et ne doit jamais être adopté sans une ACL restrictive sur le fichier et une validation de sécurité.

Options à comparer avant implémentation :

1. **DPAPI machine + ACL dédiée** : un secret commun chiffré à l'échelle de la machine, lisible uniquement par le groupe AD explicitement autorisé à héberger PlanningGénie. Les utilisateurs de ce groupe peuvent alors déchiffrer ce secret sur ce serveur. Vérifier qu'un propriétaire non administrateur peut créer et maintenir les ACL du répertoire d'installation choisi. Ne pas utiliser `BUILTIN\Users` par défaut si tous les utilisateurs locaux ne sont pas autorisés.
2. **Secret distinct par utilisateur** : chaque compte possède son propre blob DPAPI CurrentUser. Cela réduit le partage cryptographique mais exige une procédure sûre de provisionnement de chaque compte et une cohérence des secrets HMAC/PFX entre les relèves ; ce n'est pas transparent sans préparation.
3. **DPAPI-NG / protection par principal** : à étudier si la version Windows Server et l'environnement AD le permettent. Cette option ne doit pas être présumée disponible ni sans configuration.

Référence Microsoft DPAPI :
- https://learn.microsoft.com/fr-fr/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata

Les mêmes comptes autorisés doivent disposer des droits NTFS nécessaires sur les répertoires partagés d'exécution, de données et de journaux. Le répertoire du code doit rester non modifiable par les utilisateurs qui n'administrent pas le déploiement ; les données SQLite/WAL et journaux doivent avoir des droits d'écriture limités au groupe d'exploitation. Ne pas rendre tout le répertoire applicatif modifiable par tous les utilisateurs.

Le certificat HTTPS est également à qualifier : éviter une dépendance à un magasin LocalMachine dont l'installation/ACL de clé privée peut exiger une élévation. Une option est de charger le PFX depuis le répertoire de configuration avec mot de passe protégé par le mécanisme multi-utilisateur retenu. Les postes clients doivent déjà approuver la chaîne et le SAN du nom réseau. Le pare-feu doit déjà autoriser le port ; un utilisateur standard ne peut pas garantir la création d'une règle pare-feu.

## 5. Limites et conditions de vérité

Cette architecture peut éviter un service Windows, une tâche planifiée au démarrage et l'élévation UAC pendant l'exploitation. Elle ne permet pas de promettre une installation universellement sans administrateur.

L'objectif « aucun administrateur » n'est réalisable sur un serveur donné que si :
- le compte qui prépare le paquet peut écrire dans le répertoire choisi et définir les ACL nécessaires pour le groupe d'exploitation ;
- tous les comptes concernés peuvent démarrer l'agent à l'ouverture de leur session ;
- les politiques locales/de domaine n'interdisent pas les mécanismes de démarrage utilisateur ou l'exécution des scripts/binaires ;
- le port entrant est déjà autorisé et le certificat est déjà approuvé par les clients ;
- le nom réseau et l'authentification Windows sont déjà utilisables par les clients ;
- le serveur n'est pas configuré pour fermer/terminer automatiquement les sessions RDP déconnectées d'une manière incompatible avec la disponibilité attendue.

Sans au moins une session Windows ouverte, cette architecture arrête volontairement l'application. Elle ne remplace donc pas un service système et ne garantit pas la disponibilité après redémarrage avant la première connexion utilisateur.

## 6. Stratégie de tests avant toute bascule

Tests déjà réalisés manuellement sur le poste de préparation :
- compilation .NET 10 du prototype avant la dernière correction WTS ;
- élection concurrente de deux agents dans une seule session ;
- relève après arrêt propre du premier agent ;
- récupération du mutex abandonné après arrêt forcé du leader.

Tests automatisés / simulés restant à réaliser :
- compilation du projet .NET 10 sous Windows via `.github/workflows/session-agent-build.yml` ;
- test WTS simulé : échec d'énumération et échec de lecture d'un nom utilisateur ne doivent pas produire un snapshot vide ;
- arrivée simultanée de deux sessions ;
- logoff du leader avec un autre utilisateur connecté : relève automatique ;
- fermeture de la dernière session : arrêt gracieux ;
- session verrouillée : serveur maintenu ;
- RDP disconnect puis reconnect : serveur maintenu ;
- crash FastAPI seul, crash Gateway seule, crash des deux : redémarrage borné, sans boucle rapide ;
- impossibilité de lire/déchiffrer les secrets par un compte non autorisé ;
- contrôle des ACL du code, secrets, certificat, DB, WAL, SHM et logs ;
- aucun doublon de port et aucune instance orpheline.

Recette Windows réelle obligatoire :
- deux comptes autorisés, deux sessions simultanées ;
- déconnexion du premier compte pendant que le second reste connecté ;
- fermeture du client RDP sans logoff ;
- verrouillage/déverrouillage ;
- fermeture de la dernière session ;
- reconnexion d'un utilisateur ;
- redémarrage du serveur puis ouverture de la première session ;
- test des politiques AD, certificat, pare-feu et authentification Windows.

Aucune modification de pare-feu, ACL système, tâche planifiée ou service Windows ne doit être tentée sur le poste de préparation sans accord explicite.

## 7. Décision de conception provisoire

Retenir l'agent par session + élection d'un leader + supervision locale comme piste principale, car elle correspond au comportement « actif tant qu'au moins une session existe » et évite de dépendre d'un service Windows.

Le prototype ne constitue pas encore le lanceur multi-session : il ne supervise pas FastAPI/Gateway, ne gère pas le logoff de la dernière session et ne prouve pas les droits WTS d'un utilisateur standard. Ne pas connecter ce prototype à l'environnement de recette existant.

Ne pas implémenter le lancement multi-session tant que les quatre points suivants ne sont pas spécifiés et testables :
1. méthode de notification/énumération des sessions et droits requis ;
2. mécanisme d'élection inter-session et sécurité de son ACL ;
3. stratégie multi-utilisateur des secrets DPAPI, du PFX et de SQLite ;
4. mécanisme de démarrage de l'agent pour chacun des comptes autorisés.

Ne pas supprimer ni remplacer `Register-PlanningGenieServerTask.ps1` : il reste un chemin d'exploitation distinct, non validé, et peut être conservé jusqu'à décision explicite.


## 8. Décision : groupe d'exploitation configurable comme ACL de partage

Le groupe autorisé à héberger/exploiter PlanningGénie est un paramètre de déploiement, et non une constante du code. Par défaut, il est recommandé de réutiliser le même groupe de sécurité AD que celui auquel les permissions du partage réseau PlanningGénie sont accordées. Cela évite de maintenir deux listes de membres divergentes.

Le déploiement doit accepter un nom qualifié Windows, par exemple `DOMAINE\\GG_PlanningGenie_Operators`, ou un groupe local, par exemple `SERVEUR\\PlanningGenie_Operators`. Le nom est résolu en SID sur le serveur et les ACL NTFS / objets nommés utilisent le SID résolu. Le SID peut également être fourni directement pour les environnements où la résolution du nom n'est pas souhaitée. Le code ne doit jamais supposer un nom de domaine, un nom de groupe, ni utiliser `BUILTIN\\Users`, `Everyone` ou `Authenticated Users` comme groupe opérateur par défaut.

Le prototype SessionAgent accepte maintenant `--operator-group` (nom Windows résolu en SID) ou `--operator-sid` (SID explicite), avec refus si les deux sont fournis. Exemple :

```powershell
.\\PlanningGenie.SessionAgent.exe --operator-group "DOMAINE\\GG_PlanningGenie_Operators"
```

Cette évolution concerne pour l'instant uniquement l'ACL du mutex d'élection. Elle ne configure pas encore les ACL du répertoire des secrets, du code, du certificat, de la base SQLite/WAL ou des journaux. Le partage SMB et les ACL NTFS locales restent deux couches de permissions distinctes : le groupe AD commun peut être utilisé pour les deux, mais il faudra vérifier séparément chaque ACL et chaque droit nécessaire. L'appartenance au groupe donne accès aux secrets communs et doit donc être limitée aux comptes de confiance autorisés à héberger l'application.

Pour la suite, le script de provisionnement devra prendre le nom du groupe comme paramètre, le résoudre en SID, protéger un répertoire de secrets dédié et créer un blob DPAPI machine lisible uniquement par ce groupe, SYSTEM et les administrateurs locaux. Le script de démarrage devra vérifier le SID configuré et les ACL avant de déchiffrer. Aucun secret existant CurrentUser ne sera converti, écrasé ou supprimé automatiquement ; la migration devra être explicite et réversible.


## 9. Prototype : secrets communs DPAPI machine

Un script séparé `deployment/scripts/Set-PlanningGenieMachineSecrets.ps1` a été ajouté pour explorer le provisionnement multi-session sans convertir les secrets historiques. Il crée un nouveau format schema 2 protégé par DPAPI `LocalMachine`, avec un groupe Windows opérateur fourni en paramètre et résolu en SID.

- Chemin par défaut : `<InstallRoot>\security\secrets.machine.dpapi.json`.
- Dossier dédié `security\` avec DACL protégée ; provisionneur, SYSTEM et Administrateurs locaux en FullControl ; groupe opérateur en ReadAndExecute.
- Fichier avec DACL protégée ; provisionneur, SYSTEM et Administrateurs locaux en FullControl ; groupe opérateur en Read.
- Le blob DPAPI contient ensemble la clé HMAC et le mot de passe PFX.
- Le script refuse tout écrasement et ne modifie pas les secrets schema 1 DPAPI CurrentUser.
- `Start-PlanningGenieServer.ps1` conserve le chemin schema 1 et ajoute la lecture schema 2. Pour schema 2, il vérifie le SID du groupe, l'appartenance du compte courant, les DACL du fichier et du dossier, puis déchiffre en portée machine.

Exemple de provisionnement sur une installation jetable :

```powershell
.\deployment\scripts\Set-PlanningGenieMachineSecrets.ps1 -InstallRoot "D:\PlanningGenie-Recette" -OperatorGroup "DOMAINE\GG_PlanningGenie_Operators"
```

**Ce lot est du code de prototype, pas une validation de sécurité ni une bascule de production.** DPAPI LocalMachine permet à tout utilisateur local qui obtient le blob de demander son déchiffrement ; les ACL sont donc une frontière critique. La DACL du parent de `security\` doit également empêcher les comptes non autorisés de supprimer/remplacer le sous-dossier. Le code n'applique pas encore les ACL au certificat, à la base SQLite/WAL/SHM, aux journaux ou au reste de l'arborescence. Le groupe AD réel, deux comptes autorisés et un compte non autorisé doivent être testés sur le Windows Server cible. Les droits nécessaires à la création des ACL dépendent du propriétaire et des permissions du répertoire d'installation.

Aucun secret CurrentUser existant n'a été lu, converti, écrasé ou supprimé par ce lot.


### Correctif de résolution des groupes intégrés

La première recette sur Windows localisé a montré que `NTAccount.Translate` ne résolvait pas le libellé invariant `BUILTIN\Users`, alors que l'agent .NET le traitait explicitement. Le provisionneur applique désormais la même correspondance explicite vers les SID connus pour les alias Users/Utilisateurs et Administrators/Administrateurs. Les groupes AD et locaux nommés continuent d'utiliser la résolution Windows standard. Ce correctif doit être retesté sur le poste de recette.


## 10. Recette des secrets machine entre comptes Windows

Un script sans effet de bord applicatif, `deployment/scripts/Test-PlanningGenieMachineSecretsAccess.ps1`, permet de qualifier le partage DPAPI sous des identités distinctes. Il ne crée ni ne modifie aucun compte, groupe ou ACL ; il vérifie l'appartenance au groupe, les DACL du fichier et du dossier dédiés, puis tente le déchiffrement pour un compte autorisé. En mode `-ExpectedAccess Denied`, il exige que le compte courant ne soit pas membre du groupe et que la lecture du fichier soit refusée.

La recette doit être menée sur un Windows Server isolé avec un vrai groupe AD dédié et trois comptes de test : deux membres, un non-membre. Après modification des appartenances, chaque compte doit ouvrir une nouvelle session pour obtenir un jeton à jour. Provisionner un fichier jetable avec un PFX de test et exécuter sous chacun des comptes :

```powershell
# Sous chacun des deux comptes membres
.\deployment\scripts\Test-PlanningGenieMachineSecretsAccess.ps1 -InstallRoot "D:\PlanningGenie-MultiUser-Recette" -OperatorGroup "DOMAINE\GG_PlanningGenie_Operators" -ExpectedAccess Allowed

# Sous le compte non membre
.\deployment\scripts\Test-PlanningGenieMachineSecretsAccess.ps1 -InstallRoot "D:\PlanningGenie-MultiUser-Recette" -OperatorGroup "DOMAINE\GG_PlanningGenie_Operators" -ExpectedAccess Denied
```

Résultats attendus : les deux comptes membres lisent le blob et déchiffrent le même secret machine ; le compte non membre ne peut pas lire le fichier. Les sorties ne doivent jamais contenir le payload, la clé HMAC ni le mot de passe PFX. Ce test n'active ni ne crée aucun compte et ne modifie aucune ACL.

Le lanceur schema 2 refuse désormais aussi les droits d'écriture du groupe opérateur sur le fichier et le dossier de secrets, et résout les alias BUILTIN localisés de la même façon que le provisionneur. Cette recette ne valide toujours pas l'arborescence complète, les permissions de SQLite/WAL/SHM, le PFX, les journaux ou les transitions WTS multi-session.


### Contrôle complémentaire de l'arborescence d'installation (schema 2)

Le lanceur et le script de recette vérifient désormais la DACL de InstallRoot et celle de son parent immédiat, en plus du fichier de secrets et du dossier security. Les deux répertoires doivent avoir une DACL protégée contre l'héritage, sans identité inattendue ni ACE Deny : provisionneur, SYSTEM et Administrateurs locaux en FullControl ; groupe opérateur en ReadAndExecute uniquement. Le propriétaire doit être le provisionneur ou Administrateurs locaux. Les droits d'écriture, de suppression, de modification des ACL et de prise de possession sont interdits au groupe opérateur.

Ce contrôle est volontairement en lecture seule : aucun ACL n'est corrigé automatiquement. Un dossier temporaire ou un profil utilisateur n'est pas un emplacement de qualification adapté. La racine et son parent doivent être des répertoires dédiés, préparés avec les ACL attendues. La protection de ces deux niveaux évite qu'un membre du groupe opérateur remplace l'arborescence ou le dossier security via les droits accordés sur le parent immédiat. Elle ne remplace pas l'audit séparé des ACL de app, runtime, gateway, data, logs, du certificat et des fichiers SQLite/WAL/SHM.


## 11. Génération automatique du mot de passe PFX

Le provisionneur schema 2 ne demande plus de mot de passe PFX. Il prend en paramètre `-CertificatePath`, qui doit pointer vers un certificat déjà installé dans le magasin Windows (par exemple `Cert:\\CurrentUser\\My\\<thumbprint>`). Le certificat doit être valide, posséder une clé privée exportable et déclarer explicitement l'EKU Server Authentication (1.3.6.1.5.5.7.3.1).

Le script génère 48 octets aléatoires avec `RandomNumberGenerator`, les encode en Base64 pour former un mot de passe PFX fort, puis exporte le certificat et sa chaîne dans `security\\gateway.pfx`. Le mot de passe n'est jamais affiché et est inclus uniquement dans le payload DPAPI LocalMachine avec la clé HMAC. Le PFX est placé dans le dossier `security` protégé et reçoit une DACL explicite : provisionneur, SYSTEM et Administrateurs locaux en FullControl ; groupe opérateur en lecture seule. Le lanceur charge désormais le PFX à cet emplacement. Le script de recette vérifie la DACL du PFX et tente de l'ouvrir avec le mot de passe déchiffré, sans afficher ce dernier.

Cette automatisation supprime la saisie manuelle du mot de passe PFX, mais ne supprime pas l'étape d'obtention du certificat. En production, celui-ci doit être délivré par l'autorité de certification approuvée par les postes clients, avec SAN correspondant au nom DNS réellement utilisé et EKU Server Authentication. Sa clé privée doit être exportable par le compte de provisionnement ; une clé non exportable ou inaccessible fera échouer le provisionnement sans contourner cette protection. Un certificat autosigné n'est acceptable que pour une recette isolée. Aucun certificat ni secret existant n'est écrasé automatiquement.
