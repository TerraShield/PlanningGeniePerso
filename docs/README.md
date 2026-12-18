# Documentation PlanningGénie

Documentation de référence de la branche \`main\`.

- [Architecture technique](architecture.md) — composants, flux, authentification, sessions et SQLite.
- [Identité des agents et import CSV](agent-identity-and-csv.md) — correspondance entre compte Windows et fiche agent.
- [Décisions d'architecture](decisions.md) — choix retenus, état d'implémentation et points ouverts.
- [État des validations et recette](validation.md) — tests, validation du bundle et prérequis de production.
- [Guide de développement](development.md) — organisation du code, vérifications et distribution locale.
- [Déploiement portable Windows Server](deployment-portable.md) — architecture cible et conditions d'exploitation.
- [Notifications planifiées](notifications.md) — configuration SMTP/Exchange, destinataires et planification.
- [Points restants de production](REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md) — blocages d'infrastructure et qualification.
- [Plan de refactoring](refactoring-plan.md) — historique des lots de refactoring ; ce document n'est pas le statut courant de validation.
- [Bancs de test et benchmarks](../bench/README.md) — banc HTTP et tests SQLite isolés.

Les validations sont datées et limitées à leur environnement. Un bundle de développement fonctionnel ne constitue pas une qualification de production.
