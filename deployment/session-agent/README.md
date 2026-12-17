# PlanningGénie Session Agent — prototype d'élection

**Statut : prototype de laboratoire, non destiné à la production.**

Ce programme explore deux mécanismes :
- un mutex nommé dans l'espace global Windows pour élire un seul agent chef entre plusieurs sessions ;
- l'énumération WTS des sessions utilisateur, en conservant les sessions déconnectées tant que Windows les expose avec un nom d'utilisateur.

Il ne démarre ni FastAPI ni la Gateway, ne configure aucun démarrage automatique, ne touche ni aux secrets ni à SQLite et ne modifie aucun service ou tâche planifiée.

## Construction

Sur une machine de préparation disposant du SDK .NET 10 :

```powershell
dotnet build .\deployment\session-agent\PlanningGenie.SessionAgent.csproj -c Release
```

## Exécution

Fournir le nom du groupe de sécurité Windows explicitement autorisé à héberger PlanningGénie. Il peut s'agir du groupe AD déjà utilisé dans les permissions du partage réseau, par exemple :

```powershell
.\PlanningGenie.SessionAgent.exe --operator-group "DOMAINE\\GG_PlanningGenie_Operators"
```

Un groupe local Windows peut également être fourni, par exemple `SERVEUR\\PlanningGenie_Operators`. L'agent résout le nom en SID au démarrage et construit les ACL du mutex à partir de ce SID. La résolution tient compte du fait que certains alias BUILTIN sont localisés ; l'alias invariant `BUILTIN\\Users` est reconnu explicitement pour le SID bien connu `S-1-5-32-545`. Si le déploiement possède déjà le SID, l'option `--operator-sid` reste disponible. Les deux options sont mutuellement exclusives.

Le descripteur de sécurité du mutex accorde :
- contrôle total à SYSTEM et aux Administrateurs locaux ;
- synchronisation et modification du mutex au seul SID fourni.

Ne pas utiliser un SID générique tel que Everyone ou Authenticated Users sur un serveur partagé. Le SID BUILTIN\\Users (S-1-5-32-545) a uniquement servi à un essai local exploratoire ; il est trop large pour la configuration de production. Préférer un groupe dédié d'opérateurs PlanningGénie.

Lancer le binaire dans deux sessions de recette autorisées. Une seule instance doit afficher LEADER. L'autre doit rester en attente. Fermer brutalement le processus leader : Windows abandonne le mutex et l'autre agent doit acquérir le leadership au prochain cycle. Arrêter avec Ctrl+C.

## Gestion des erreurs WTS

- Si WTSEnumerateSessions échoue, l'agent conserve le leadership et réessaie au cycle suivant.
- Si une requête WTSUserName échoue pour une session, le relevé complet est considéré comme inconnu. L'agent ne transforme pas cette erreur en nom vide, ne publie pas un décompte potentiellement incomplet et réessaie.
- Une fois WTS rétabli, l'agent journalise la reprise et publie à nouveau le relevé.
- Un relevé inconnu ne doit jamais être interprété comme un logoff ni déclencher un arrêt applicatif.

Cette politique protège contre une décision d'arrêt fondée sur une erreur temporaire de diagnostic. Elle ne constitue pas encore une logique de gestion du cycle de vie : aucun processus applicatif n'est démarré ou arrêté par ce prototype.

## Limites connues et critères bloquants

- La détection repose sur un polling de deux secondes, pas sur WTSRegisterSessionNotification / WM_WTSSESSION_CHANGE.
- Le comportement de WTSEnumerateSessions et les permissions réelles doivent être vérifiés sur le Windows Server cible.
- Ce prototype ne prouve pas qu'un utilisateur standard peut observer toutes les sessions d'autres utilisateurs sur la configuration cible.
- Le programme ne supervise aucun enfant. Il ne faut donc pas lui confier le serveur réel.
- L'arrêt gracieux au logoff de la dernière session n'est pas encore implémenté.
- Le nom du groupe doit être résolvable en SID sur le serveur ; les tests doivent couvrir le groupe AD réellement utilisé par le partage.
- Les problèmes DPAPI CurrentUser, certificat PFX, accès aux répertoires partagés et SQLite/WAL restent entièrement ouverts.

Aucune garantie de production ne découle d'une compilation ou d'un test mono-session.


## Secrets partagés — prototype de provisionnement

Un script distinct, `deployment/scripts/Set-PlanningGenieMachineSecrets.ps1`, prépare un nouveau fichier de secrets partagé via DPAPI `LocalMachine`. Il ne remplace pas et ne modifie pas `Set-PlanningGenieSecrets.ps1` ni les fichiers DPAPI `CurrentUser` existants.

Exemple sur une installation de recette isolée :

```powershell
.\deployment\scripts\Set-PlanningGenieMachineSecrets.ps1 -InstallRoot "D:\PlanningGenie-Recette" -OperatorGroup "DOMAINE\GG_PlanningGenie_Operators"
```

Le script résout le groupe Windows en SID, crée par défaut `security\secrets.machine.dpapi.json`, protège le dossier dédié et accorde la lecture du fichier au groupe configuré. Le provisionneur, SYSTEM et les administrateurs locaux conservent FullControl. Le fichier existant n'est jamais écrasé.

Le lanceur `Start-PlanningGenieServer.ps1` reconnaît les deux formats : schema 1 DPAPI CurrentUser (compatibilité historique) et schema 2 DPAPI LocalMachine. Pour le format machine, il vérifie l'appartenance au groupe, le SID enregistré, la DACL protégée du fichier et celle du dossier avant déchiffrement. Le paramètre `-OperatorGroup` peut être fourni explicitement au démarrage ; à défaut, le nom enregistré dans le fichier est résolu et contrôlé.

**Limites à qualifier avant production :**
- DPAPI LocalMachine ne restreint pas lui-même les utilisateurs autorisés à déchiffrer ; la sécurité dépend entièrement de la protection du fichier et de son répertoire.
- Le parent de `security\` doit être protégé contre la suppression ou le remplacement du sous-dossier par des comptes non autorisés.
- La DACL du code, du certificat, de SQLite/WAL/SHM et des journaux n'est pas configurée par ce script.
- Le script doit être testé sous Windows PowerShell 5.1 sur une machine de recette isolée, avec un vrai groupe AD et deux comptes membres/non membres.
- Ne pas utiliser `BUILTIN\Users`, `Everyone` ou `Authenticated Users` comme groupe opérateur de production.


**Correction de résolution des groupes intégrés :** le provisionneur reconnaît maintenant les alias intégrés anglais et français `BUILTIN\Users` / `BUILTIN\Utilisateurs` (SID `S-1-5-32-545`) et `BUILTIN\Administrators` / `BUILTIN\Administrateurs` (SID `S-1-5-32-544`), de façon cohérente avec l'agent .NET. Les autres noms AD ou locaux continuent d'être résolus par `NTAccount.Translate`.


## Recette multi-utilisateur des secrets machine

Le script `deployment/scripts/Test-PlanningGenieMachineSecretsAccess.ps1` permet de tester les deux cas sous de vrais comptes Windows, sans démarrer FastAPI ni la Gateway.

Sur le Windows Server de recette, créer au préalable un groupe de sécurité dédié, par exemple `DOMAINE\GG_PlanningGenie_Operators`, puis deux comptes de test membres et un compte de test non membre. Les comptes doivent ouvrir une nouvelle session Windows après modification de leur appartenance au groupe afin que leur jeton reflète celle-ci.

1. Provisionner un fichier de recette dans un répertoire local jetable avec `Set-PlanningGenieMachineSecrets.ps1`, en utilisant le vrai groupe dédié. Utiliser un PFX de recette et un mot de passe de recette, jamais un secret de production.
2. Depuis le premier compte membre, exécuter :

   ```powershell
   .\deployment\scripts\Test-PlanningGenieMachineSecretsAccess.ps1 -InstallRoot "D:\PlanningGenie-MultiUser-Recette" -OperatorGroup "DOMAINE\GG_PlanningGenie_Operators" -ExpectedAccess Allowed
   ```

3. Répéter depuis le deuxième compte membre. Les deux doivent valider l'appartenance, les DACL, puis le déchiffrement DPAPI LocalMachine.
4. Depuis le compte non membre, exécuter la même commande avec `-ExpectedAccess Denied`. Le résultat attendu est un refus de lecture du fichier.
5. Conserver les sorties, les SID et les ACL pour le rapport de recette. Ne pas publier le contenu du payload, la clé HMAC ou le mot de passe PFX.

Le script de test ne crée, n'active ni ne modifie aucun compte ou groupe. Il ne change aucune ACL et ne lance aucun composant applicatif. Il ne remplace pas un audit complet des permissions de l'arborescence d'installation, du certificat, de SQLite/WAL/SHM et des journaux. Ne pas employer `BUILTIN\Users` pour cette recette multi-utilisateur : le groupe AD dédié doit refléter exactement le périmètre d'exploitation autorisé.


### Contrôle de la racine d'installation

Pour les secrets DPAPI machine (schema 2), Start-PlanningGenieServer.ps1 et Test-PlanningGenieMachineSecretsAccess.ps1 contrôlent maintenant la DACL de InstallRoot et celle de son répertoire parent immédiat. Les deux DACL doivent être protégées contre l'héritage et contenir uniquement les identités prévues : provisionneur, SYSTEM et Administrateurs locaux en FullControl ; groupe opérateur en ReadAndExecute. Le groupe opérateur ne doit avoir aucun droit d'écriture, de suppression, de changement de permissions ou de prise de possession. Le propriétaire doit être le provisionneur ou Administrateurs locaux.

Cette vérification stricte empêche qu'un opérateur non administrateur puisse remplacer le dossier d'installation ou son sous-dossier security par les droits NTFS accordés sur ces deux niveaux. Elle ne modifie aucune ACL : elle refuse le démarrage ou le test si la préparation du répertoire n'est pas conforme. Le dossier parent doit donc être choisi et préparé comme un emplacement d'installation dédié, pas comme un répertoire temporaire ou un profil utilisateur. Les ACL des sous-répertoires data, logs, gateway et du code nécessitent toujours une qualification séparée.


## Mot de passe PFX généré automatiquement

Le provisionneur DPAPI machine demande maintenant un certificat déjà installé dans le magasin Windows et possédant une clé privée exportable. Exemple :

```powershell
.\deployment\scripts\Set-PlanningGenieMachineSecrets.ps1 -InstallRoot "D:\PlanningGenie-Recette" -OperatorGroup "DOMAINE\GG_PlanningGenie_Operators" -CertificatePath "Cert:\CurrentUser\My\EMPREINTE_DU_CERTIFICAT"
```

Aucun mot de passe PFX n'est demandé : le script génère un secret aléatoire cryptographique, exporte le certificat et sa clé privée dans `security\gateway.pfx`, puis protège le mot de passe dans le blob DPAPI LocalMachine. Le PFX reçoit une DACL protégée : provisionneur, SYSTEM et Administrateurs en FullControl ; groupe opérateur en lecture seule. Le lanceur charge désormais ce PFX depuis `security\gateway.pfx`. Le script de test vérifie l'ACL, l'ouverture du PFX et la présence de la clé privée.

Le certificat doit être émis/approuvé par l'autorité de certification prévue, être valide et déclarer l'EKU Server Authentication. Sa clé privée doit être exportable par le compte de provisionnement. L'émission/installation du certificat, son SAN correspondant au nom DNS du serveur, la chaîne de confiance côté clients et les permissions d'accès à la clé privée restent des prérequis distincts. Un certificat autosigné de laboratoire ne qualifie pas le HTTPS de production. Le mot de passe généré n'est jamais affiché.
