# Guide de développement

Ce document décrit l'organisation du code, les règles de contribution et le parcours de développement local de PlanningGénie.

## Organisation du code

Le sens général des dépendances est :

\`app.py → routers → services → repositories → db\`

- \`app.py\` est le point de composition de FastAPI : configuration, cycle de vie, middleware et assemblage des routeurs.
- Les routeurs définissent les contrats HTTP, valident les entrées et traduisent les erreurs en réponses HTTP.
- Les services portent les cas d'usage et les règles métier. Ils ne dépendent pas de FastAPI, des objets Request ou des routeurs.
- Les repositories regroupent les requêtes et la persistance.
- La couche \`db/\` gère les connexions et transactions SQLite.
- Les dépendances d'infrastructure sont injectées explicitement, notamment via \`Depends\`, les fabriques et \`application.state\`. Éviter les singletons globaux.

## Sécurité et règles métier

- L'identité de l'utilisateur provient du fournisseur d'identité configuré et de la session côté serveur ; elle ne doit jamais être choisie par un paramètre libre du navigateur.
- En production, la Gateway authentifie Windows et transmet une assertion HMAC vérifiée par FastAPI.
- Le mode d'identité simulée est strictement réservé au développement local sur loopback.
- Les autorisations et périmètres d'équipe sont vérifiés côté serveur. Masquer un bouton dans l'interface ne constitue pas un contrôle d'accès.
- Préserver les protections de session, cookies, CSRF et contrôle d'origine.
- Pour les écritures concurrentes sensibles, conserver les transactions immédiates (\`BEGIN IMMEDIATE\` / \`connect(immediate=True)\`) et les contrôles de version optimiste lorsqu'ils sont utilisés.
- Préserver l'audit et l'historique métier. Une annulation fonctionnelle ne doit pas être remplacée par une suppression physique sans décision métier explicite.
- Toute évolution de structure SQLite passe par une migration versionnée et testée sur une base de test.

## Méthode de modification

1. Vérifier la branche courante, l'état Git et les changements locaux avant de commencer.
2. Délimiter un changement cohérent et éviter les modifications opportunistes sans rapport avec celui-ci.
3. Préserver les contrats HTTP, les permissions, les transactions et les comportements existants, sauf changement explicitement décidé.
4. Ajouter ou adapter les tests en même temps que le code.
5. Mettre à jour la documentation concernée.
6. Examiner le diff complet avant de créer un commit ou une demande de fusion. Ne pas écraser les fichiers locaux non suivis ou les résultats de benchmark.

## Vérifications locales

Depuis la racine du dépôt :

\`\`\`powershell
python -m unittest discover -s tests -v
\`\`\`

Pour les fichiers JavaScript modifiés, utiliser \`node --check chemin/du/fichier.js\`. Vérifier également les scripts PowerShell lorsqu'ils sont modifiés.

Une recette navigateur est nécessaire lorsqu'un changement affecte l'interface ou un parcours utilisateur. Les tests automatisés ne remplacent pas les vérifications d'infrastructure décrites dans [l'état des validations](validation.md).

## Documentation de référence

- [Architecture technique](architecture.md)
- [Identité des agents et import CSV](agent-identity-and-csv.md)
- [Décisions d'architecture](decisions.md)
- [Plan de refactoring](refactoring-plan.md)
- [Validations et recette](validation.md)
- [Notifications](notifications.md)
- [Déploiement Windows Server](deployment-portable.md)

## Bundle autonome de développement

Le bundle de développement est une distribution complète de PlanningGénie. Il contient le projet applicatif (frontend HTML/CSS/JavaScript, backend FastAPI, règles métier, routes, services, repositories, schéma et migrations SQL), le runtime Python portable avec ses dépendances et la Gateway .NET publiée en autonome.

### Préparer et contrôler un bundle

La préparation s'effectue sur une machine Windows de build disposant de Python 3.14 x64, du SDK .NET 10 et d'un accès aux dépendances pendant la construction :

\`\`\`powershell
.\deployment\scripts\Prepare-PlanningGenieDev.ps1
.\deployment\scripts\Test-PlanningGenieDevBundle.ps1
\`\`\`

L'arborescence préparée est \`deployment/artifacts/dev-bundle/\` et l'archive produite est \`deployment/artifacts/PlanningGenie-DevBundle-win-x64.zip\`.

### Utiliser le bundle sur une VM

La VM n'a besoin ni de Git, ni de Python, ni de .NET, ni de Node.js. Elle télécharge l'archive d'une Release GitHub, la décompresse puis utilise le point d'entrée \`PlanningGenie-Dev.ps1\` :

\`\`\`powershell
.\PlanningGenie-Dev.ps1 -Action Test
.\PlanningGenie-Dev.ps1 -Action Start
.\PlanningGenie-Dev.ps1 -Action Stop
\`\`\`

Exécuter \`Test\` avant \`Start\`. L'action \`Test\` contrôle les fichiers du projet, l'isolation du Python embarqué et le démarrage temporaire du Gateway jusqu'à son endpoint de santé. Elle arrête ensuite le processus de test.

L'action \`Start\` initialise la base SQLite locale si elle est absente, applique les migrations, démarre FastAPI sur \`127.0.0.1:8000\` et le Gateway de développement sur \`127.0.0.1:8443\`. L'interface est accessible à l'adresse \`http://127.0.0.1:8443\`. L'action \`Stop\` arrête les deux processus.

Les journaux et l'état de processus du lanceur sont stockés sous \`%LOCALAPPDATA%\PlanningGenie\dev\`. La base locale de développement est située dans \`SQL/fichier.sqlite\` à la racine du bundle : conserver ce fichier si les données de test doivent être gardées lors d'un remplacement du bundle.

### Publication

Le workflow \`.github/workflows/publish-dev-bundle.yml\` se déclenche sur un tag \`dev-bundle-<version>\` ou manuellement. Il reconstruit et teste le bundle sur un runner Windows. Lors d'un déclenchement par tag, il publie le ZIP dans une Release GitHub. Un déclenchement manuel effectue la construction et les tests, sans créer de Release.

La version \`dev-bundle-1.0.1\` a été publiée et validée sur une VM Windows : test automatisé du bundle, health check Gateway HTTP 200, initialisation SQLite et migrations 0001 à 0006, démarrage des deux composants et affichage navigateur confirmés.

Le bundle ne contient aucune base utilisateur, aucun secret de production, aucun certificat ni aucune clé DPAPI. Aucun compte de test n'est créé automatiquement dans SQLite. Le mode de développement peut proposer des identités de test prédéfinies ; celles-ci sont strictement séparées de l'authentification Windows de production.

Cette validation du développement local ne constitue pas une validation de l'authentification Active Directory, de Kerberos/NTLM, du certificat HTTPS de production, du relais Exchange ni de l'orchestrateur Windows Server.
