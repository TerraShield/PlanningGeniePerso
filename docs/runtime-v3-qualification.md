# Qualification du runtime portable V3

Dernière mise à jour : 17 décembre 2026  
Branche : `feature/session-aware-user-orchestrator-design`  
Environnement : recette locale fictive, hors production.

## Résultat des tests applicatifs

**189 tests réussis, 0 échec, 2 subtests réussis**, en 22,47 secondes lors de la dernière exécution rapportée le 17 décembre 2026.

Commande exécutée :

```powershell
& "C:\Python314\python.exe" -m pytest ".\tests" -q -W default
```

Les 218 avertissements observés sont des avertissements de dépréciation (notamment `datetime.utcnow()`, compatibilité AnyIO/Pytest et Starlette/httpx). Ils ne constituent pas des échecs et ne sont pas bloquants pour cette campagne de qualification.

La collecte avait auparavant détecté 189 tests sans erreur.

## Couverture confirmée par la suite

- Authentification applicative, contrat d'identité Windows, assertions HMAC et anti-rejeu.
- Sessions, expiration, révocation, cookies et CSRF.
- Rôles et autorisations Agent, Manager et Admin.
- Transactions, concurrence et règles métier de planning.
- Imports/exports CSV et XLSX.
- Notifications et préparation des exports.
- Initialisation automatique SQLite, migrations, idempotence, sauvegarde préalable et rejet d'une base étrangère/incomplète.

## Runtime V3 — contrôles déjà rapportés

- Python portable V3 présent dans `install\runtime\python`, version 3.14.11.
- Imports de l'application FastAPI réalisés avec le Python portable, sans démarrer le serveur.
- Application chargée et routes inspectées lors du contrôle précédent.
- Bundle applicatif copié et vérifié par empreintes.
- Gateway .NET compilé et copié dans le package, fichiers contrôlés par empreintes.
- Script de readiness synchronisé avec le dépôt et contrôle syntaxique PowerShell confirmé.
- Initialiseur SQLite testé séparément sur bases temporaires : création/migrations, intégrité, idempotence et rejet d'une base non conforme.

Pytest est installé uniquement dans le Python de développement `C:\Python314`. Il n'est pas requis dans le runtime de production V3 et n'a pas été ajouté au bundle portable.

## Ce que ces résultats ne prouvent pas encore

La suite Pytest a été exécutée avec le Python de développement, pas avec le Python portable V3. Les imports du runtime portable ont été vérifiés séparément, mais la campagne complète n'a pas encore été exécutée avec lui.

Les contrôles suivants restent à réaliser dans un environnement de recette isolé :

- démarrage réel du bundle V3 et vérification de l'état prêt ;
- communication Gateway HTTPS vers FastAPI sur `127.0.0.1:8000` ;
- arrêt et redémarrage propres ;
- vérification des chemins effectifs de configuration et du certificat ;
- vérification des droits d'écriture du compte d'exécution sur données, sauvegardes et journaux ;
- test complet d'initialisation et d'utilisation avec la base de recette du bundle ;
- vérification de l'absence de dépendance à Internet ou à un Python système.

Aucun serveur de production n'a été démarré. Aucune tâche de production, ACL, identité de service, clé/secrets DPAPI ou certificat cible n'a été modifié dans cette campagne.

## Conclusion

**Qualification applicative : réussie sur l'environnement de développement.**  
**Bundle V3 : candidat crédible, qualification d'exécution complète encore nécessaire.**  
**Infrastructure AD/Windows Server : INFRA_PENDING**, selon la liste de `infrastructure-prerequisites.md`.

Ne pas interpréter les 189 tests réussis comme une certification de production ou comme une validation de Kerberos, du certificat cible, des ACL et du compte d'exécution.
