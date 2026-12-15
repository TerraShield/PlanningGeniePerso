# Décisions d'architecture — PlanningGenie

Document de suivi des décisions encore ouvertes pour l'architecture à serveur unique.

Statut : propositions initiales, à confirmer par Lohan. Aucune proposition ci-dessous n'est considérée comme une décision validée.

## 1. Machine hôte du serveur en production

**Question :** où le processus FastAPI et le fichier SQLite local seront-ils hébergés ?

**Proposition par défaut :** une machine Windows dédiée ou une VM Windows administrée par l'établissement, disponible pendant les heures d'utilisation. Le fichier SQLite doit être stocké sur un disque local de cette machine, jamais sur un chemin UNC ni sur un lecteur réseau.

**Pour le développement :** le poste `LOHAN_2025` peut servir d'hôte.

**Configuration à prévoir :** chemin local de la base, adresse d'écoute, port HTTP(S), chemins de sauvegarde et journaux. Les sauvegardes peuvent être envoyées vers un partage SMB.

**Décision bloquante pour la production :** identifier la machine réellement disponible, ses conditions de disponibilité, son système Windows et les droits permettant d'y installer et d'exécuter le serveur.

## 2. Authentification Windows (SSPI)

**Question :** quel composant réalisera la négociation Windows (Kerberos/NTLM) entre le navigateur et le serveur ?

**Proposition par défaut à étudier en premier :** IIS en frontal avec l'authentification Windows activée, qui transmet à FastAPI une identité authentifiée via un canal local de confiance correctement verrouillé. Cette option dépend de la disponibilité et de l'administration d'IIS sur la machine hôte.

**Alternative applicative :** implémenter une interface `IdentityProvider` et étudier `pyspnego` avec le mécanisme SSPI sous Windows. Évaluer également `pywin32` et son module `sspi`. Aucune bibliothèque ne sera retenue avant vérification de sa compatibilité réelle avec Python 3.14.2, de son installation et d'un test depuis un second poste.

**Contrainte navigateur :** l'authentification intégrée Windows nécessite généralement un nom d'hôte qualifié et une configuration de zone Intranet ; ne pas utiliser une adresse IP comme URL de production pour ce mécanisme.

**Sécurité obligatoire :** l'identité de développement sera fournie par une implémentation distincte, désactivée par défaut et impossible à activer en production. L'application ne doit jamais faire confiance à un nom d'utilisateur envoyé librement par le navigateur ou à un en-tête falsifiable depuis le réseau.

**Décision bloquante pour le déploiement :** disponibilité d'IIS / possibilité d'installer un frontal, ou autorisation d'utiliser SSPI directement dans le processus Python.

## 3. Envoi des notifications

**Question :** quel service sera disponible sur la machine hôte pour envoyer les notifications ?

**Proposition par défaut :** définir une interface `MailSender` indépendante du métier et de l'outbox. Prévoir deux adaptateurs :
- Outlook COM, uniquement si Outlook de bureau est installé, configuré et utilisable sous le compte Windows qui exécute le serveur ;
- SMTP, si l'établissement fournit un relais SMTP et les paramètres / mécanismes d'authentification nécessaires.

EWS ou Microsoft Graph pourront être étudiés si l'organisation les autorise ; ils nécessitent une configuration et des autorisations propres à l'établissement.

**Décision bloquante pour l'envoi réel :** disponibilité d'Outlook sur l'hôte ou existence d'un relais SMTP / d'une application Entra autorisée pour Graph.

## 4. Dépendances et Python 3.14.2

**Règle :** aucune dépendance ne sera adoptée sur la seule base d'une compatibilité supposée. Vérifier la version Python déclarée, l'existence de wheels Windows x64 compatibles CPython 3.14, les dépendances natives, et exécuter un test d'installation et d'import sur la machine cible.

**Bibliothèques à vérifier avant adoption :**
- Waitress ou serveur ASGI de production équivalent ;
- pywin32 ;
- pyspnego ;
- PyInstaller ;
- éventuelles dépendances de journalisation et de sauvegarde.

**Proposition par défaut :** conserver Python 3.14.2 pour les expérimentations tant que les dépendances critiques le supportent. Si une dépendance indispensable ne supporte pas Python 3.14 de manière fiable, présenter les options et leurs conséquences avant de changer de version Python.

## 5. Règles invariantes déjà retenues

- Un seul processus serveur est propriétaire de la base SQLite.
- La base est sur un disque local de la machine hôte.
- Aucun client ni autre processus ne doit ouvrir le fichier SQLite.
- Les accès utilisateurs passent uniquement par HTTP(S).
- WAL est autorisé sur le disque local de l'hôte ; `synchronous=FULL` reste la valeur par défaut.
- Les sauvegardes peuvent être écrites sur un partage SMB, à condition de ne pas y ouvrir la base active.
- Aucun secret ou identifiant SMB ne doit être commité.
- Les décisions ci-dessus restent ouvertes tant que Lohan ne les a pas explicitement confirmées.

## 6. Décisions à confirmer

| Sujet | Proposition par défaut | Bloque |
|---|---|---|
| Machine hôte | VM ou machine Windows dédiée ; `LOHAN_2025` pour le développement | Déploiement production |
| Authentification | IIS Windows Auth en frontal si disponible ; sinon SSPI applicatif après POC | Authentification réelle multi-poste |
| Messagerie | SMTP si relais autorisé ; sinon Outlook COM si Outlook est installé sur l'hôte | Envoi réel des notifications |
| Python / dépendances | Python 3.14.2 tant que tous les composants critiques sont compatibles | Choix final du packaging |



## 7. État des lieux et baseline — étape 0

Date de la baseline : 13 décembre 2026.
Branche de travail : `feature/server-architecture`.

### Environnement vérifié

- Poste de développement : Windows 11, Python 3.14.2, SQLite 3.50.4.
- Compilation syntaxique : `python -m compileall -q app.py auth db repositories services SQL` terminée avec le code retour 0 après les corrections syntaxiques ciblées.
- Aucun manifeste de dépendances (`requirements.txt`, `pyproject.toml`, etc.) ni suite de tests automatisés pytest n'a été identifié lors de l'état des lieux.
- `pytest` n'est pas installé dans l'environnement vérifié.
- FastAPI, Pydantic, Uvicorn et Starlette ne sont pas installés dans l'environnement vérifié. Le démarrage de l'application n'a donc pas été validé.

### Baseline SQLite

Une base temporaire isolée a été créée via `SQL/init_test_db.py` en utilisant `APP_DB_PATH`.

Résultats de la première initialisation et des contrôles :

- création de la base : réussie ;
- `PRAGMA integrity_check` : `ok` ;
- 13 tables ;
- 4 agents ;
- 9 positions administratives ;
- `PRAGMA foreign_key_check` : aucune anomalie.

### Anomalie détectée et correction

La deuxième exécution de `SQL/init_test_db.py` sur la même base échouait avec `sqlite3.OperationalError: table roles already exists`, car le schéma recréait les tables et index sans clause conditionnelle.

Correction appliquée dans `SQL/BDD.sql` : utilisation de `CREATE TABLE IF NOT EXISTS` et `CREATE INDEX IF NOT EXISTS`.

Après récupération de la correction, la deuxième initialisation a été exécutée avec succès et les contrôles de cohérence ont été confirmés par l'utilisateur. Les données de référence et les données de test sont restées présentes sans duplication observée.

Cette correction rend la création des objets du schéma réexécutable ; elle ne remplace pas un mécanisme de migrations et ne met pas à jour la structure des tables déjà existantes.

### Limites de la baseline

- La compilation syntaxique ne prouve pas que l'application démarre ni que ses routes fonctionnent.
- Les tests métier automatisés restent à mettre en place.
- Les dépendances de l'application doivent être inventoriées et déclarées avant installation ou lancement.
- Les performances et la concurrence de l'architecture HTTP à serveur unique n'ont pas encore été mesurées.
- Les propositions des sections précédentes concernant l'hôte de production, l'authentification, la messagerie et le packaging restent des décisions ouvertes.

### Conclusion de l'étape 0

L'état des lieux initial et la baseline SQLite sont documentés. Les contrôles réalisés sont concluants dans leur périmètre, avec les limites explicitées ci-dessus. L'étape 0 est considérée comme terminée ; les décisions de déploiement encore ouvertes ne sont pas réputées validées.
