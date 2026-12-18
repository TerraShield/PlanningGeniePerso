# État des validations et recette

Dernière mise à jour : 18 décembre 2026

Ce document distingue les tests automatisés, les essais du bundle de développement et les vérifications d'infrastructure de production. Un succès dans une catégorie ne valide pas automatiquement les autres.

## 1. Suite automatisée

La suite est située dans \`tests/\`. Elle utilise \`unittest\`, des tests HTTP sur l'application construite avec \`create_app()\` et des bases SQLite temporaires.

Commande depuis la racine du dépôt :

\`\`\`powershell
python -m unittest discover -s tests -v
\`\`\`

Résultats historiques à interpréter avec leur périmètre :
- 189 tests réussis lors de deux exécutions antérieures à l'intégration de certaines évolutions récentes ;
- 190 tests réussis sur une branche de travail comprenant des évolutions Exchange, avant la fusion correspondante ;
- ces résultats ne constituent pas une exécution de la suite complète sur le commit courant de \`main\`.

Les avertissements observés lors des campagnes antérieures étaient principalement des avertissements de dépréciation. Ils ne doivent pas être présentés comme une validation des fonctionnalités ajoutées ensuite.

## 2. Validation du bundle de développement 1.0.1

**Statut : validé sur une VM Windows pour le périmètre décrit ci-dessous.**

La Release \`dev-bundle-1.0.1\` a été construite par GitHub Actions et le workflow de publication s'est terminé avec succès.

Sur une VM Windows dans un répertoire d'installation propre, les vérifications rapportées sont :
- 5 218 fichiers source du projet détectés ;
- Python portable 3.14.11 exécuté depuis le bundle ;
- FastAPI et Uvicorn importés depuis les dépendances embarquées ;
- absence de dépendance à un Python global ou à un runtime .NET installé ;
- Gateway .NET autonome démarré temporairement par le test ;
- endpoint \`/gateway/health\` répondant HTTP 200 ;
- démarrage complet FastAPI + Gateway sur loopback ;
- création d'une base SQLite locale vierge et application des migrations 0001 à 0006 ;
- interface PlanningGénie affichée correctement dans le navigateur, confirmation de l'utilisateur.

Cette recette valide le bundle de développement et le parcours local sur la VM. Elle ne constitue pas un test de l'authentification Windows réelle ni de l'infrastructure de production.

## 3. Authentification et sécurité

Le code comprend :
- le contrat \`IdentityProvider\` ;
- le fournisseur HMAC de production côté FastAPI ;
- la Gateway .NET avec Negotiate par défaut et YARP ;
- la suppression des en-têtes d'identité fournis par le navigateur ;
- l'assertion HMAC-SHA256 avec horodatage, audience et nonce à usage unique ;
- la persistance SQLite des nonces consommés ;
- les sessions applicatives, cookies, expiration, révocation, contrôles Origin et CSRF ;
- le mode d'identité simulée, explicitement limité au développement local.

Les tests automatisés couvrent les contrats d'identité, HMAC, sessions et protections HTTP. La VM de développement a validé le lancement local, mais **aucune authentification réelle Kerberos/NTLM depuis des postes membres du domaine n'est déclarée validée**.

## 4. Import CSV des agents

Le code Admin prend en charge l'import multi-fichiers des agents :
- jusqu'à 20 fichiers ;
- 5 Mio maximum par fichier et 50 Mio au total ;
- validation UTF-8, en-têtes, logins et références métier ;
- validation de toutes les lignes avant écriture ;
- transaction atomique et entrée d'audit ;
- création ou mise à jour des fiches agents.

Le CSV enregistre le login Windows de l'agent, mais ne crée pas le compte Active Directory. La correspondance avec le principal renvoyé par Negotiate doit être vérifiée sur le domaine cible. Voir [Identité des agents et import CSV](agent-identity-and-csv.md).

## 5. Fonctionnalités et recette navigateur

Les campagnes précédentes ont couvert des parcours Agent, Manager et Admin, notamment planning, demandes, positions, opérations groupées, rationnaire et écrans d'administration. Les imports/exports SPA et rationnaire ont également fait l'objet d'une recette navigateur rapportée.

Ces validations fonctionnelles sont historiques et ne signifient pas que chaque parcours a été rejoué sur le bundle 1.0.1. La recette de la VM a confirmé l'affichage de l'application, pas l'intégralité des scénarios métier. Les suppléances, les imports agents sur un vrai jeu de données et les parcours métier complets doivent être vérifiés dans une recette dédiée.

## 6. Notifications e-mail

La configuration SMTP/Exchange est intégrée à l'espace Admin. Les paramètres sont stockés en base ; le mot de passe est protégé par DPAPI et n'est pas renvoyé à l'interface. L'envoi de test et la génération des pièces jointes sont implémentés.

Les tests antérieurs utilisent un transport SMTP simulé. Aucun relais Exchange réel, aucune livraison réseau et aucun cycle planifié complet sur l'infrastructure cible ne sont déclarés validés.

## 7. Vérifications de production restantes

- Authentification Windows réelle depuis plusieurs postes du domaine.
- SPN HTTP, Kerberos, politique NTLM et configuration des navigateurs.
- HTTPS, certificat, SAN et chaîne de confiance.
- Compte d'exploitation, DPAPI, ACL et démarrage non interactif.
- Pare-feu et vérification que FastAPI reste inaccessible depuis le réseau.
- Migration sur une copie récente de la base réelle, avec sauvegarde préalable.
- Sauvegarde planifiée puis restauration sur une autre cible.
- Test de charge représentatif et contention SQLite.
- Arrêt, redémarrage, reprise après échec et journalisation.
- Relais Exchange réel et notifications planifiées.
- Installation et exploitation sur la version Windows Server effectivement retenue.

Le détail des blocages figure dans [REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md](REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md).

## 8. Interprétation

Un test automatisé réussi prouve uniquement le comportement couvert par ses assertions dans l'environnement du test. Le test du bundle valide le contenu portable et le démarrage local des composants. Ni l'un ni l'autre ne prouve la sécurité réseau, l'authentification du domaine, la durabilité du stockage, la disponibilité ou la capacité en production.
