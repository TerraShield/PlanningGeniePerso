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

## Démarrage local centralisé (FastAPI + Gateway)

Le développement local utilise un orchestrateur unique, sans Active Directory ni certificat de production. Les deux processus restent liés à loopback : FastAPI sur `127.0.0.1:8000`, Gateway sur `127.0.0.1:8443`. Le navigateur ouvre `http://127.0.0.1:8443`.

### Préparer le bundle autonome

Sur une machine de préparation Windows disposant de Python 3.14 x64, du SDK .NET 10 et des accès nécessaires aux packages, exécuter :

```powershell
.\\deployment\\scripts\\Prepare-PlanningGenieDev.ps1
```

Le script copie un runtime Python complet dans `deployment/artifacts/dev-bundle/python`, installe les dépendances épinglées de `requirements.txt` dans ce runtime, puis publie le Gateway en exécutable autonome dans `deployment/artifacts/dev-bundle/gateway`. Les artefacts sont locaux et ne doivent pas être commités. La préparation nécessite l'accès aux packages Python et NuGet (ou des caches préalablement remplis).

### Vérifier le bundle sur un environnement vierge

Copier le dépôt et le dossier `deployment/artifacts/dev-bundle` sur une VM Windows propre. La VM de recette ne doit pas avoir Python, .NET SDK/runtime, packages Python ou cache NuGet préinstallés. Exécuter :

```powershell
.\\deployment\\scripts\\Test-PlanningGenieDevBundle.ps1
.\\deployment\\scripts\\Start-PlanningGenieDev.ps1
.\\deployment\\scripts\\Stop-PlanningGenieDev.ps1
```

Le test du bundle neutralise les chemins Python utilisateur et les mécanismes de résolution .NET globale. Le Gateway étant publié en self-contained, il ne doit pas exiger de runtime .NET installé. Le démarrage utilise exclusivement le Python du bundle, initialise une base SQLite neuve si elle est absente, puis démarre FastAPI et le Gateway. Aucun compte fictif ni jeu de données de test n'est créé. La connexion applicative ne peut être testée que si des comptes de test autorisés sont fournis séparément.

Pour valider la persistance, démarrer, effectuer une écriture métier autorisée avec des données de recette, arrêter puis redémarrer et vérifier que les données sont toujours présentes. Ne pas utiliser une base de production.

### Sécurité du mode développement

Le mode d'authentification simulée du Gateway est explicitement activé pour le développement et limité aux connexions loopback et aux identités de test déjà autorisées. FastAPI utilise également son fournisseur de test local. Une clé HMAC éphémère est générée en mémoire ; elle n'est ni enregistrée dans le dépôt ni persistée.

**Sécurité :** ce mode HTTP et ces identités fictives sont réservés au poste de développement. Ne pas exposer le port 8443 sur le réseau et ne jamais utiliser ces scripts ou ce mode d'authentification en production. La production conserve son orchestrateur, son HTTPS et Windows Negotiate.
