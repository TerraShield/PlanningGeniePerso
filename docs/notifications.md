# Notifications planifiées et relais Exchange

Dernière mise à jour : 18 décembre 2026

## Fonctionnement

PlanningGénie prépare deux familles de notifications :
- **Rationnaire** : export CSV de l'effectif selon le calendrier configuré dans l'espace Admin.
- **SPA** : exports CSV et XLSX selon le calendrier configuré dans l'espace Admin.

Les horaires, l'activation et les destinataires sont enregistrés dans la base. Les destinataires sont des agents actifs sélectionnés dans l'interface Admin ; leur adresse e-mail est relue depuis leur fiche au moment de l'envoi. Les exports sont générés depuis la base au moment de l'envoi.

Le Planificateur de tâches Windows doit appeler le contrôle du planificateur chaque minute. Le code consulte les horaires enregistrés et empêche l'envoi multiple d'une même notification pour une même date locale. Le fuseau horaire effectif est celui du serveur Windows ; il doit être configuré conformément à l'heure locale de l'organisation.

## Configuration du relais

La configuration du relais se fait dans **Admin → Notifications e-mail planifiées**. Les champs gérés comprennent :
- hôte et port SMTP ;
- sécurité de transport (\`none\`, \`starttls\` ou \`ssl\`) ;
- adresse d'expédition ;
- activation facultative de l'authentification SMTP ;
- nom d'utilisateur et mot de passe lorsque le relais l'exige.

Si le relais Exchange autorise l'envoi depuis l'adresse IP du serveur, l'authentification SMTP peut rester désactivée. Cette décision dépend de la configuration et de la politique de l'équipe informatique.

La configuration est stockée dans la table \`system_mail_config\`. Le mot de passe est chiffré avec DPAPI avant stockage ; il n'est pas renvoyé à l'interface. Le déchiffrement dépend du contexte machine / de la configuration DPAPI retenue : il doit être testé sur la machine cible et après restauration ou migration. Ne jamais copier aveuglément une base contenant un secret chiffré vers un autre serveur en supposant qu'il sera déchiffrable.

Ne pas commiter de mot de passe, de clé, de secret, de certificat ou de configuration machine. Ne pas transmettre de secret dans une conversation.

## Test de configuration

Un administrateur PlanningGénie peut saisir une adresse de test et déclencher un e-mail de vérification depuis l'interface Admin. L'endpoint utilise la configuration enregistrée, tente une vraie connexion SMTP et journalise l'action dans l'historique d'audit.

Ce test valide le relais uniquement si l'infrastructure réelle est configurée et accessible. Un transport simulé dans les tests automatisés ne prouve pas la livraison d'un e-mail.

## Exécution planifiée

Le point d'entrée du planificateur est :

\`\`\`powershell
python -m jobs.send_scheduled_notification scheduler
\`\`\`

En exploitation, il doit être exécuté avec le Python et le répertoire de travail de l'installation serveur, sous le compte Windows prévu. La tâche Windows et son compte d'exécution doivent avoir accès à la base, aux journaux, au secret DPAPI et au relais.

L'enregistrement et l'exécution non interactifs de la tâche restent à qualifier sur le Windows Server cible. Ne pas créer ou modifier une tâche de production sans autorisation explicite et plan de retour arrière.

## Sécurité et limites

- Les routes de configuration et d'envoi de test sont réservées aux administrateurs PlanningGénie.
- Le mot de passe n'est jamais renvoyé dans les réponses API.
- Les identifiants sont chiffrés avant stockage.
- Les tests automatisés utilisent un transport simulé et n'ouvrent pas de connexion SMTP réelle.
- Le relais Exchange, la livraison effective, le déclenchement planifié complet et le déchiffrement DPAPI sur le serveur cible ne sont pas encore déclarés qualifiés.

Voir également [État des validations](validation.md) et [Points restants de production](REMAINING_WORK_PRODUCTION_ORCHESTRATOR.md).
