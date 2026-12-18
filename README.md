# PlanningGénie

PlanningGénie est une application web de gestion du personnel et des positions administratives. Elle centralise les informations des agents, leurs plannings et leurs demandes, les validations hiérarchiques ainsi que les vues de suivi destinées au secrétariat et à l'administration.

Les utilisateurs accèdent à l'application depuis leur navigateur. En production, l'identité repose sur le compte Windows professionnel ; aucun mot de passe PlanningGénie distinct n'est demandé.

## 1. À quoi sert l'application ?

PlanningGénie permet de faire circuler les informations et les demandes de gestion du personnel dans un même outil :

- un agent consulte sa situation et son planning, puis saisit ses demandes ;
- son responsable consulte les demandes de son périmètre et prend les décisions qui lui sont attribuées ;
- le secrétariat dispose d'une vue de suivi plus globale ;
- l'administrateur maintient les fiches agents, les rôles, l'organisation et les paramètres de l'application.

L'application s'appuie sur une base de données centrale : les modifications validées sont partagées entre les espaces concernés.

## 2. Les profils utilisateurs

| Profil | Rôle dans le processus |
|---|---|
| **Agent** | Consulte ses informations, sa situation administrative et son planning ; saisit et suit ses demandes. |
| **Responsable / Manager N+1** | Suit son équipe, visualise le planning collectif et traite les demandes relevant de son périmètre et de ses permissions. |
| **Secrétariat** | Consulte une vue consolidée des positions et des effectifs afin d'assurer le suivi administratif. |
| **Administrateur** | Gère les utilisateurs et leurs rôles, l'organisation, les référentiels, les paramètres et l'audit. |

Les droits ne sont pas déterminés par le simple affichage d'un écran : ils sont contrôlés par le serveur à chaque opération. Un responsable ne peut agir que dans le périmètre hiérarchique et fonctionnel qui lui est accordé.

## 3. Le parcours général, de l'arrivée d'un agent à son utilisation

\`\`\`text
1. Préparation de l'agent
   Compte Windows créé par l'informatique
                +
   Fiche agent ajoutée / mise à jour par import CSV Admin
                |
                v
2. Connexion
   L'agent ouvre l'URL dans son navigateur
   -> authentification Windows en production
   -> recherche de son login dans la fiche agent
   -> vérification que la fiche est active
                |
                v
3. Accès à l'espace correspondant à ses droits
   Agent | Manager | Secrétariat | Administration
                |
                v
4. Utilisation et circulation des informations
   Consultation -> demande / modification
                |
                v
5. Traitement selon le type de position et les droits
   Validation hiérarchique si elle est requise
                |
                v
6. Données mises à jour
   Planning individuel et vues de suivi partagés
\`\`\`

### Étape 1 — Création et rattachement d'un agent

L'arrivée d'un agent nécessite deux opérations distinctes :

1. L'équipe informatique crée ou active son compte Windows dans l'environnement de l'organisation.
2. Un administrateur PlanningGénie importe ou met à jour sa fiche depuis un fichier CSV. Le champ \`login_windows\` doit correspondre au compte Windows de l'agent. Le CSV contient aussi les informations métier utiles : identité, matricule, rôle, service, grade, responsable N+1 et état actif.

L'import CSV ne crée pas le compte Windows. Il établit le lien entre une identité Windows qui existe déjà et la fiche métier de l'application.

### Étape 2 — Connexion sécurisée

En production, l'agent ouvre l'adresse HTTPS de PlanningGénie depuis son poste professionnel. La Gateway .NET authentifie son compte Windows. Elle transmet ensuite à FastAPI une assertion d'identité signée ; FastAPI la vérifie et recherche une fiche agent active correspondant au login.

- Si le compte Windows n'est pas authentifié, la connexion échoue.
- Si le login n'existe pas dans PlanningGénie ou si la fiche est inactive, l'accès est refusé.
- Si la correspondance est valide, PlanningGénie crée une session applicative et charge les droits associés à la fiche.

L'agent n'a donc pas de compte ou de mot de passe PlanningGénie indépendant à mémoriser.

## 4. Le parcours de l'agent

L'espace Agent est organisé autour de plusieurs rubriques :

1. **Tableau de bord** : aperçu de ses informations et de sa situation.
2. **Informations personnelles** : consultation des informations de sa fiche.
3. **Situation administrative** : consultation des éléments administratifs qui le concernent.
4. **Mon planning** : visualisation de ses positions et des périodes enregistrées.
5. **Mes demandes d'absences** : saisie et suivi des demandes relevant de ce parcours.
6. **Restauration / Repas** : accès aux informations et fonctionnalités de restauration prévues dans l'application.
7. **Paramètres** : préférences personnelles disponibles, notamment la personnalisation des couleurs des types de position.

Selon le type de position et les règles configurées, une demande peut nécessiter une validation hiérarchique. L'agent peut ensuite consulter son état dans l'application.

## 5. Le parcours du responsable / Manager

Le responsable dispose d'une vue de son équipe, limitée à son périmètre d'accès.

Il peut notamment :

- consulter le tableau de bord et les indicateurs de son équipe ;
- visualiser les positions de ses agents sur une période ;
- examiner les demandes en attente qui relèvent de son périmètre ;
- valider ou refuser une demande lorsqu'il possède la permission correspondante ;
- modifier ou organiser le planning de l'équipe dans les limites de ses droits ;
- utiliser les fonctions de planification groupée et les outils de suivi disponibles ;
- consulter les éléments de prévision et de suivi du rationnaire.

Une décision de validation est enregistrée côté serveur avec son statut et les informations d'audit prévues. Le système vérifie que la demande appartient bien au périmètre du responsable et qu'elle est toujours en attente avant d'appliquer la décision.

## 6. Le parcours du secrétariat

L'espace Secrétariat fournit une vue de suivi consolidée. Il permet de consulter les positions et les informations de suivi en filtrant notamment par mois, service ou recherche d'un agent.

Cet espace est principalement orienté consultation et suivi administratif. Les accès sont réservés au rôle Secrétariat, à l'administration ou aux profils auxquels une vision globale a été explicitement accordée.

## 7. Le parcours de l'administrateur

L'administrateur assure le paramétrage et la cohérence des données de référence. L'espace Administration regroupe notamment :

- **Utilisateurs et rôles** : gestion des fiches agents et de leurs profils ;
- **Import CSV** : création ou mise à jour en lot des fiches agents ;
- **Organigramme et workflows** : rattachements hiérarchiques et règles de circulation ;
- **Positions et contraintes** : types de positions et paramètres associés ;
- **Villes et lieux autorisés** : référentiels géographiques utilisés par l'application ;
- **Historique et logs** : consultation des traces disponibles ;
- **Paramètres d'affichage** : réglages de présentation ;
- **Notifications e-mail planifiées** : configuration des envois et de leurs destinataires.

L'import CSV est contrôlé et transactionnel : les données sont vérifiées avant écriture. Si le fichier contient une erreur bloquante, l'opération est annulée plutôt que d'importer un résultat partiel.

## 8. Le circuit simplifié d'une demande

Le fonctionnement général d'une demande est le suivant :

\`\`\`text
Agent
  |
  | Saisit une demande / une position
  v
PlanningGénie vérifie les données et les règles
  |
  +---- Validation non requise ----------------------+
  |                                                   |
  +---- Validation requise                             |
          |                                            |
          v                                            |
     Responsable compétent                             |
          |                                            |
       Valider / Refuser                               |
          |                                            |
          +----------------------+---------------------+
                                 |
                                 v
                    Statut et historique mis à jour
                                 |
                                 v
                   Planning et vues de suivi actualisés
\`\`\`

Ce schéma est volontairement générique : le circuit exact dépend du type de position, des paramètres de validation et des droits du responsable. Il ne faut pas supposer que toutes les positions suivent systématiquement une validation N+1.

## 9. Notifications et échanges

Les notifications planifiées peuvent transmettre des informations liées au rationnaire et aux exports SPA aux destinataires configurés par l'administration. Les destinataires sont sélectionnés parmi les agents actifs et leurs adresses e-mail sont reprises depuis leurs fiches.

L'envoi passe par un relais SMTP / Exchange configuré côté serveur. Les paramètres sensibles ne sont pas exposés à l'interface ; le mot de passe SMTP est protégé avant stockage. La disponibilité réelle de l'envoi dépend du relais et de la configuration de l'infrastructure.

## 10. Comment l'application protège les données ?

Le parcours utilisateur repose sur plusieurs contrôles complémentaires :

- authentification Windows en production ;
- vérification du lien entre le login Windows et une fiche agent active ;
- assertion HMAC entre la Gateway et le backend pour protéger la transmission de l'identité ;
- session applicative sécurisée après connexion ;
- contrôle des rôles, permissions et périmètres côté serveur ;
- protections CSRF et contrôle d'origine pour les opérations de modification ;
- journalisation des opérations sensibles prévues par l'application.

L'interface ne constitue pas à elle seule une barrière de sécurité : même si une action n'est pas affichée, le serveur vérifie les droits avant de l'exécuter.

## 11. Architecture technique en une phrase

Le navigateur communique avec une Gateway .NET, qui authentifie l'utilisateur Windows en production et relaie les requêtes vers le backend FastAPI ; FastAPI applique les règles métier et les autorisations, puis lit ou met à jour la base SQLite centralisée sur le serveur.

## 12. Documentation complémentaire

- [Architecture technique](docs/architecture.md)
- [Identité des agents et import CSV](docs/agent-identity-and-csv.md)
- [Décisions d'architecture](docs/decisions.md)
- [Guide de développement](docs/development.md)
- [Déploiement portable Windows Server](docs/deployment-portable.md)
- [Notifications planifiées](docs/notifications.md)
- [État des validations](docs/validation.md)
- [Points restants avant la production](docs/REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md)

> **Note sur le statut :** ce README décrit le fonctionnement applicatif prévu et les parcours présents dans le code. Le bundle de développement 1.0.1 a été validé sur une VM Windows, mais l'authentification Active Directory réelle, Kerberos/NTLM, le certificat de production, le relais Exchange et l'exploitation sur le Windows Server cible restent à qualifier.
