# Notifications planifiées

## Fonctionnement

- Chaque semaine, le jour et l'heure choisis dans l'Admin (mercredi à 9 h par défaut) : un e-mail avec le CSV rationnaire de la semaine à venir, pour tous les agents actifs.
- Tous les jours à l'heure choisie dans l'Admin (9 h par défaut) : un e-mail avec les exports SPA CSV et XLSX selon le périmètre Admin (tous les agents actifs).
- Si le rationnaire est programmé le même jour que le SPA, les deux notifications partent à leurs heures configurées.
- Les fichiers sont générés au moment de l'envoi depuis la base applicative. Aucun fichier temporaire n'est conservé.
- Les destinataires sont des agents actifs choisis dans l'interface Admin. L'adresse e-mail actuelle de chaque agent est utilisée au moment de l'envoi ; un compte désactivé ou sans adresse n'est pas accepté comme destinataire.
- Les envois planifiés incluent tous les agents actifs dans les exports, conformément au périmètre actuel des exports Admin. Le choix des agents destinataires ne change que la liste d'envoi.
- Le Planificateur Windows lance un contrôle chaque minute. L'application consulte les heures sauvegardées dans la configuration Admin et ne lance chaque notification qu'une fois par date locale.
- Le fuseau horaire utilisé est celui du serveur Windows ; il doit être `Europe/Paris`.

## Configuration du serveur

Configurer ces variables dans l'environnement du compte Windows qui exécutera les tâches. Ne pas les enregistrer dans Git ni dans un fichier de configuration versionné.

| Variable | Rôle |
| --- | --- |
| `APP_DB_PATH` | Chemin absolu de la base utilisée par l'application |
| `SMTP_HOST` | Hôte du relais SMTP fourni par l'équipe informatique |
| `SMTP_PORT` | Port du relais, souvent 587 avec STARTTLS |
| `SMTP_SECURITY` | `starttls`, `ssl` ou `none` selon les consignes IT |
| `SMTP_FROM` | Adresse d'expédition autorisée |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | Identifiants si le relais les exige ; les deux doivent être fournis ensemble |
Le mot de passe ne doit pas être transmis dans le dépôt ou dans une conversation ; le configurer comme secret sur le serveur. Les listes de destinataires et heures se règlent directement dans **Admin → Paramètres d'affichage → Notifications e-mail planifiées**. Les adresses de relais et d'expédition restent à fournir par l'équipe informatique.

## Vérification et installation

Depuis la racine du dépôt, après avoir configuré les destinataires et l'expéditeur :

```powershell
$env:SMTP_FROM = "planning-test@example.test"
python -m jobs.send_scheduled_notification spa --dry-run --to "test@example.test"
python -m jobs.send_scheduled_notification rationnaire --dry-run --to "test@example.test"
```

Le mode `--dry-run` construit les pièces jointes et décrit le message, mais n'ouvre aucune connexion SMTP. Il ne valide donc ni le réseau ni la livraison réelle. Depuis l'Admin, le champ d'adresse de test et les boutons dédiés transmettent réellement les pièces jointes après configuration du relais.

Une fois l'accès SMTP approuvé, exécuter depuis PowerShell élevé :

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Register-PlanningGenieNotifications.ps1 `
  -ProjectPath "D:\Project\PlanningGeniePerso" `
  -PythonExecutable "D:\Project\PlanningGeniePerso\.venv\Scripts\python.exe" `
  -RunAsUser "DOMAINE\svc_planninggenie"
```

Le script demande le mot de passe du compte et crée une tâche qui lance le contrôle chaque minute. L'action de la tâche définit explicitement le répertoire de travail sur la racine du projet afin que le module `jobs.send_scheduled_notification` soit importable, même si le Planificateur démarre depuis un autre dossier. Le compte doit pouvoir lire la base et le modèle XLSX ainsi qu'accéder au relais SMTP. L'Admin peut ensuite modifier les heures sans réenregistrer la tâche. Vérifier les journaux de l'historique du Planificateur de tâches et le statut du dernier envoi dans l'Admin.
