# Guide de développement

Ce document décrit les conventions à respecter lors de l'évolution de PlanningGénie.

## Organisation du code

Le sens général des dépendances est :

`app.py → routers → services → repositories → db`

- `app.py` reste le point de composition de l'application : configuration, cycle de vie, middleware et assemblage des routeurs.
- Les routeurs définissent les contrats HTTP, valident les entrées et traduisent les erreurs en réponses HTTP.
- Les services portent les cas d'usage et les règles métier. Ils ne dépendent pas de FastAPI, des objets Request ou des routeurs.
- Les repositories regroupent les requêtes et la persistance.
- La couche `db/` gère les connexions et transactions SQLite.
- Les dépendances d'infrastructure sont injectées explicitement, notamment via `Depends`, les factories et `application.state`. Éviter les singletons globaux.

## Sécurité et règles métier

- L'identité de l'utilisateur provient du fournisseur d'identité et de la session côté serveur ; elle ne doit jamais être choisie par un paramètre libre du navigateur.
- Les autorisations et périmètres d'équipe sont vérifiés côté serveur. Masquer un bouton dans l'interface ne constitue pas un contrôle d'accès.
- Préserver les protections de session, cookies, CSRF et contrôle d'origine.
- Pour les écritures concurrentes sensibles, conserver les transactions immédiates (`BEGIN IMMEDIATE` / `connect(immediate=True)`) et les contrôles de version optimiste lorsqu'ils sont utilisés.
- Préserver l'audit et l'historique métier. Une annulation fonctionnelle ne doit pas être remplacée par une suppression physique sans décision métier explicite.
- Toute évolution de structure SQLite passe par une migration versionnée et testée sur une base de test.

## Méthode de modification

1. Vérifier la branche courante, l'état Git et les changements locaux avant de commencer.
2. Délimiter un changement cohérent et éviter les modifications opportunistes sans rapport avec celui-ci.
3. Préserver les contrats HTTP, les permissions, les transactions et les comportements existants, sauf changement explicitement décidé.
4. Ajouter ou adapter les tests au même moment que le code.
5. Mettre à jour la documentation concernée, notamment le plan de refactoring, les décisions ou les consignes d'exploitation.
6. Examiner le diff complet avant de créer un commit ou une demande de fusion. Ne pas écraser les fichiers locaux non suivis ou les résultats de benchmark.

## Vérifications locales

Depuis la racine du dépôt, exécuter la suite complète :

```powershell
python -m unittest discover -s tests -v
```

Pour les fichiers JavaScript modifiés, utiliser `node --check chemin/du/fichier.js`. Vérifier également les scripts PowerShell lorsqu'ils sont modifiés.

Une recette navigateur est nécessaire lorsqu'un changement affecte l'interface ou un parcours utilisateur. Les tests automatisés ne remplacent pas les vérifications d'infrastructure décrites dans [l'état des validations](validation.md).

## Documentation de référence

- [Architecture technique](architecture.md) : composants, dépendances et flux.
- [Décisions d'architecture](decisions.md) : choix retenus et points ouverts.
- [Plan de refactoring](refactoring-plan.md) : lots, audits et travaux restants.
- [Validations et recette](validation.md) : résultats datés et contrôles préproduction.
- [Notifications](notifications.md) : configuration et exploitation du service de messagerie.

## Distribution locale autonome

Le bundle de développement est une distribution complète de PlanningGénie. Il embarque le projet applicatif (frontend HTML/CSS/JavaScript, backend FastAPI, logique métier, modules, routes, services, repositories, schéma et migrations SQL), le runtime Python portable avec toutes les dépendances épinglées et le Gateway .NET publié en self-contained.

La préparation s'effectue sur une machine Windows de build disposant de Python 3.14 x64, du SDK .NET 10 et d'un accès aux dépendances lors de la construction :

```powershell
.\\deployment\\scripts\\Prepare-PlanningGenieDev.ps1
.\\deployment\\scripts\\Test-PlanningGenieDevBundle.ps1
```

Le résultat est :
- `deployment/artifacts/dev-bundle/` : arborescence complète exécutable ;
- `deployment/artifacts/PlanningGenie-DevBundle-win-x64.zip` : archive autonome à distribuer.

La VM cible n'a besoin ni de Git, ni de Python, ni de .NET, ni de Node.js. Elle télécharge l'archive de Release GitHub, la décompresse et utilise le point d'entrée `PlanningGenie-Dev.ps1` :

```powershell
.\\PlanningGenie-Dev.ps1 -Action Test
.\\PlanningGenie-Dev.ps1 -Action Start
.\\PlanningGenie-Dev.ps1 -Action Stop
```

Pour préparer une Release, pousser un tag `dev-bundle-<version>`. Le workflow `.github/workflows/publish-dev-bundle.yml` reconstruit le bundle sur un runner Windows, exécute le contrôle de contenu et le smoke test du Gateway, puis attache le ZIP à la Release.

Le manifeste indique le commit source et les empreintes des éléments de build. Le bundle n'embarque jamais de base SQLite utilisateur, de secret, de certificat, de clé DPAPI ou de configuration machine. La base locale est créée au premier démarrage si elle est absente. Aucun compte fictif ni jeu de données de test n'est créé automatiquement ; les quatre identités de développement restent fournies par le mode de développement existant.

La recette complète de l'application (authentification, parcours des quatre profils, persistance après redémarrage) reste à exécuter sur la VM. Le contrôle automatisé du bundle vérifie le contenu source, l'isolation Python et le démarrage du Gateway ; il ne prétend pas remplacer cette recette navigateur.

Le mode HTTP et les identités fictives sont strictement réservés à localhost en développement. La production conserve son orchestrateur, son HTTPS et Windows Negotiate.
