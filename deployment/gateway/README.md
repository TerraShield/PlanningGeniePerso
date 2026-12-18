# Passerelle PlanningGénie

Passerelle ASP.NET Core/Kestrel utilisant l'authentification Windows Negotiate et YARP pour relayer les requêtes vers FastAPI. Le code de production utilise Negotiate par défaut ; le mode d'authentification simulée est réservé au développement local.

## Prérequis de construction

- Machine de préparation Windows x64.
- SDK .NET 10.
- Accès réseau aux dépôts NuGet pendant la restauration des dépendances.

## Compilation et publication autonome

Depuis la racine du dépôt :

\`\`\`powershell
dotnet restore .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj

dotnet build .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj -c Release --no-restore

dotnet publish .\deployment\gateway\PlanningGenie.Gateway\PlanningGenie.Gateway.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=false -o .\deployment\artifacts\gateway\win-x64
\`\`\`

La publication autonome embarque le runtime .NET. Le SDK reste nécessaire sur la machine de préparation, pas sur la machine qui exécute le binaire publié.

Le workflow de bundle de développement construit et publie également une version autonome du Gateway. Voir [Guide de développement](../../docs/development.md).

## Configuration

Le fichier \`appsettings.json\` configure Kestrel sur HTTPS, avec un certificat PFX référencé par \`config/gateway.pfx\`, et YARP vers FastAPI sur \`http://127.0.0.1:8000/\`. Le chemin et le mot de passe du certificat doivent être configurés de manière sécurisée sur la machine cible. Ne jamais commiter un certificat ou son mot de passe.

FastAPI doit rester lié à loopback. Seule la Gateway est exposée au réseau interne autorisé.

## Authentification Windows et assertion HMAC

En mode de production, la Gateway utilise \`Microsoft.AspNetCore.Authentication.Negotiate\`. Après authentification du principal Windows, elle traite l'identité uniquement pour \`POST /api/auth/login\`.

La Gateway :
- supprime les en-têtes d'identité et \`Authorization\` transmis par le navigateur ;
- vérifie que le principal Windows est authentifié et que son nom est exploitable ;
- crée une assertion HMAC-SHA256 comprenant la version du protocole, l'audience, le login, l'horodatage et un nonce ;
- transmet l'assertion à FastAPI.

La variable \`PLANNINGGENIE_IDENTITY_HMAC_KEY\` doit contenir la même clé aléatoire Base64 sur les deux composants. La clé décodée doit contenir au moins 32 octets. L'audience par défaut est \`planninggenie-api\`. Côté Gateway, elle est configurée par \`PlanningGenieIdentity:Audience\` ; côté FastAPI, par \`PLANNINGGENIE_IDENTITY_AUDIENCE\` ou la valeur par défaut.

FastAPI vérifie la signature, l'audience, la fenêtre d'horloge de 60 secondes et la consommation unique du nonce. Les nonces consommés sont persistés dans SQLite. La table \`auth_identity_assertion_nonces\` est créée au démarrage de l'application ; ne pas la supprimer lors d'un nettoyage. Conserver un seul worker Uvicorn tant que le stockage atomique des nonces n'est pas externalisé.

La clé HMAC ne doit apparaître ni dans Git, ni dans les journaux, ni dans les arguments de commande, ni dans un partage accessible aux utilisateurs. Elle doit être provisionnée séparément sur le serveur avec des ACL limitées aux identités des deux processus. Une variable d'environnement machine lisible par tous n'est pas un stockage de secrets suffisant sur un serveur multi-utilisateur.

## Mode de développement local

Le mode simulé du Gateway exige simultanément :
- \`ASPNETCORE_ENVIRONMENT=Development\` ;
- \`PLANNINGGENIE_GATEWAY_AUTH_MODE=development\` ;
- \`PLANNINGGENIE_GATEWAY_ALLOW_DEVELOPMENT_AUTH=true\`.

Le code refuse ce mode si l'environnement ASP.NET Core ou \`APP_ENV\` est Production. Le gestionnaire de développement accepte uniquement des identités de test prédéfinies et des connexions loopback. Le lanceur \`PlanningGenie-Dev.ps1\` configure ces variables pour le développement local ; ne pas activer ce mode sur un réseau partagé ou en production.

Le fournisseur de développement FastAPI et le gestionnaire simulé de la Gateway sont des mécanismes de test. Ils ne remplacent pas Negotiate et ne créent pas de comptes Active Directory.

## État de qualification

Le code de la Gateway a été compilé et publié dans le bundle autonome. Le test du bundle 1.0.1 sur une VM Windows a démarré la Gateway et obtenu HTTP 200 sur \`/gateway/health\`. Le démarrage complet local FastAPI + Gateway et l'affichage navigateur ont également été confirmés.

Ces essais ne valident pas l'authentification Kerberos/NTLM réelle, le SPN du domaine, le comportement des navigateurs d'entreprise, le certificat de production, les ACL du compte de service ni la compatibilité sur le Windows Server cible. La production reste conditionnée à ces essais. Voir [Points restants de production](../../docs/REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md).
