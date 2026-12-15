# Plan de refactoring – maintenabilité

Branche de travail : `refactor/architecture-maintainability`  
Branche de référence : `main`  
Périmètre : refactoring interne sans évolution fonctionnelle.

## Règles non négociables

- Conserver les routes HTTP, méthodes, statuts, schémas JSON et comportements métier.
- Ne pas modifier les règles de validation, d'autorisation, de session, CSRF ou de transaction pendant une extraction.
- Ne pas remplacer l'architecture d'injection `create_app()` par des objets globaux.
- Garder les accès SQL paramétrés et les connexions sous gestion du `DatabaseConnectionManager`.
- Travailler par petits lots ; chaque lot doit être relisible et testable indépendamment.
- Ne fusionner dans `main` qu'après validation complète.

## Inventaire initial (main au 15 décembre 2026)

| Fichier | Taille | Constat |
|---|---:|---|
| `app.py` | 960 lignes | Composition de l'application, sécurité HTTP, authentification, pages et API Agent mélangées |
| `routers/manager.py` | 629 lignes | Routes, modèles HTTP, SQL et calcul métier du rationnaire |
| `routers/admin.py` | 401 lignes | Routes Admin et traitement d'import CSV dans le même module |
| `routers/manager_delegations.py` | 212 lignes | Taille raisonnable ; règles d'accès à surveiller |
| `html/admin/js/admin-app.js` | 1 125 lignes | Principal candidat de découpage frontend |
| `html/agent/js/agent-app.js` | 410 lignes | À examiner après cartographie des modules Agent |
| `html/manager/js/manager-app.js` | 340 lignes | Déjà accompagné de modules views/utils ; découpage à évaluer sans duplication |

## Lots proposés

### Lot 0 – Cartographie et garde-fous
- [x] Relever les fichiers volumineux et leurs responsabilités.
- [x] Créer cette branche depuis `main`.
- [ ] Confirmer localement l'état de référence des tests avant les extractions.
- [ ] Cartographier les imports, dépendances et tests qui importent des symboles internes.

### Lot 1 – Services métier Manager
- [x] Extraire le calcul de l'effectif rationnaire de `routers/manager.py` vers `services/manager_rationnaire.py`.
- [x] Le routeur délègue désormais le calcul au service.
- [ ] Exécuter les tests rationnaire et la suite complète.
- [ ] Ajouter des tests unitaires directs du service si la couverture HTTP ne suffit pas.

### Lot 2 – Découpage de app.py
Ordre envisagé :
1. Déplacer les constantes, fonctions de sécurité d'origine et helpers CSRF dans un module dédié sans changer leur logique.
2. Isoler l'authentification et les dépendances de session.
3. Déplacer les routes de pages.
4. Extraire les routes Agent dans un routeur construit avec les dépendances injectées.
5. Garder `create_app()` comme composition root : configuration, lifespan, middleware et inclusion des routeurs.

### Lot 3 – Manager
- Séparer les modèles HTTP.
- Séparer les opérations de lecture du dashboard et les mutations planning.
- Garder les contrôles d'accès centralisés dans `services/manager_access.py`.
- Ne pas dupliquer les règles de scope ou les écritures d'audit.

### Lot 4 – Admin
- Isoler le parsing, la validation et l'import CSV.
- Séparer les opérations Admin par domaine si cela réduit réellement le couplage.
- Préserver les limites de taille, les validations strictes et le comportement transactionnel.

### Lot 5 – Frontend
- Cartographier les fonctions et dépendances de `admin-app.js`.
- Extraire par domaine fonctionnel avec des modules explicites.
- Vérifier les imports HTML, le cache-busting et les appels API.
- Ne pas réécrire l'interface ni changer les interactions.

### Lot 6 – Consolidation
- Vérifier l'absence d'import circulaire.
- Mettre à jour la documentation d'architecture.
- Exécuter la suite complète, les tests HTTP et la recette manuelle ciblée.
- Comparer les contrats API et les routes avant/après.
- Préparer une PR vers `main`, sans merge automatique.

## Validation

Le dernier résultat de référence communiqué avant ce chantier était de **103 tests réussis**. Ce chiffre est un point de départ historique, pas une validation des commits de cette branche. Les tests doivent être exécutés localement après chaque lot et le résultat exact consigné ici.

Aucun test n'est déclaré réussi par le seul fait que les fichiers aient été déplacés.
