# PlanningGenie — bancs de test et benchmarks

Ce dossier contient un banc de charge HTTP isolé. Il ne teste pas directement l'application métier et ne doit jamais utiliser sa base SQLite.

Deux scénarios SQLite distincts sont documentés ici :

| Outil | Objectif | Emplacement de la base |
|---|---|---|
| `bench/server.py` + `bench/http_load.py` | Mesurer le débit et les latences d'un service HTTP de référence qui écrit/lit dans SQLite | Disque local du serveur de benchmark uniquement |
| `stress_share.py` (à la racine du dépôt) | Qualifier les verrous, écritures concurrentes, intégrité et récupération après arrêt brutal sur un partage Windows/SMB | Répertoire de test dédié sur le partage SMB |

Ces deux outils ne sont pas interchangeables : le benchmark HTTP ne qualifie pas SMB ; le test SMB ne mesure pas les performances de l'application FastAPI métier.

## 1. Précautions obligatoires

- Ne jamais pointer `BENCH_DB_PATH` vers la base PlanningGenie.
- Ne jamais lancer un test de stress sur le fichier SQLite métier.
- Utiliser un dossier et une base temporaires dédiés, avec un identifiant de campagne unique.
- Préserver les rapports JSON et noter le matériel, le réseau, le serveur SMB/NAS, les versions Python/SQLite et les paramètres de test.
- Un résultat réussi ne qualifie que la configuration testée. Il ne garantit pas le comportement d'un autre serveur, partage, réseau ou niveau de charge.
- Ne pas utiliser WAL sur le partage SMB. Le script de stress refuse explicitement une base déjà en WAL et initialise le test en mode DELETE.

## 2. Benchmark HTTP isolé

### Installation

Depuis la racine du dépôt, dans un environnement virtuel réservé aux benchmarks :

```powershell
python -m venv .venv-bench
.\.venv-bench\Scripts\python.exe -m pip install -r bench\requirements.txt
```

Dépendances du banc HTTP : FastAPI, Uvicorn et HTTPX. Elles sont isolées du fichier `requirements.txt` de l'application.

### Démarrer le serveur

Le serveur écoute sur loopback par défaut. Pour un test depuis le réseau, utiliser l'adresse réseau du serveur ou `0.0.0.0` seulement après validation du pare-feu et dans un réseau de test maîtrisé.

```powershell
$env:BENCH_HOST = "0.0.0.0"
$env:BENCH_PORT = "8000"
$env:BENCH_DB_PATH = "D:\PlanningGenieBenchmark\http-poc.sqlite"
.\.venv-bench\Scripts\python.exe -m uvicorn bench.server:app --host $env:BENCH_HOST --port $env:BENCH_PORT --workers 1
```

Le chemin de base ci-dessus est un exemple de chemin **local au serveur de benchmark**. Le serveur de POC utilise WAL sur ce disque local et un seul worker Uvicorn. Ne pas réutiliser cette configuration pour la base métier sans décision et tests dédiés.

### Vérifier le serveur

Depuis le serveur :

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

### Lancer la charge depuis chaque poste client

Utiliser le même `--run-id` sur les deux postes d'une même campagne, et un `--host-label` distinct par poste.

```powershell
.\.venv-bench\Scripts\python.exe bench\http_load.py --url http://SERVER-IP:8000 --host-label CLIENT-A --run-id campagne-001 --workers 2 --warmup 60 --duration 300 --write-percent 20
```

Sur le second poste, remplacer `CLIENT-A` par `CLIENT-B`, en conservant le même `--run-id`.

Paramètres disponibles :

- `--workers` : nombre de threads clients lancés sur ce poste ;
- `--warmup` : durée de chauffe en secondes, exclue des latences mesurées ;
- `--duration` : durée de mesure en secondes ;
- `--write-percent` : proportion cible d'écritures (0 à 100) ;
- `--output` : dossier de sortie, par défaut `bench-results`.

Chaque worker écrit un JSON et chaque poste un `host-summary.json` dans `bench-results/<host-label>/<run-id>/`. Les rapports contiennent les volumes de lectures/écritures, erreurs, débit et latences p50/p95/p99/max/moyenne.

Réaliser au moins trois répétitions comparables, sans mélanger les dossiers de résultats. Pour comparer deux configurations, conserver les mêmes paramètres, la même durée et les mêmes postes clients.

### Endpoints du serveur de benchmark

- `GET /health` : contrôle de disponibilité ;
- `POST /bench/write` : insertion idempotente d'une opération identifiée ;
- `GET /bench/read` : lecture d'une opération ou du nombre total d'opérations.

Le serveur est volontairement minimal : il sert de référence technique et ne reproduit ni les règles métier, ni l'authentification, ni les routes de PlanningGenie.

## 3. Test SQLite sur partage SMB

Le script `stress_share.py`, à la racine du dépôt, teste une base dédiée dans un répertoire partagé. Il utilise notamment :

- `journal_mode=DELETE`, `synchronous=FULL` et un délai d'attente SQLite de 15 secondes ;
- plusieurs processus concurrents qui incrémentent un compteur dans une transaction et insèrent une ligne ;
- un comptage des événements BUSY/LOCKED et des latences d'écriture/lecture ;
- une vérification des écritures perdues, des lignes réellement insérées et de `PRAGMA integrity_check` ;
- un test de terminaison brutale d'un processus au milieu d'une transaction, puis vérification du rollback et de l'intégrité.

### Préparer et lancer

Choisir un dossier de test dédié sur le partage SMB, accessible en écriture depuis le poste qui exécute le test. Ne pas donner au script le chemin du fichier SQLite métier.

```powershell
python .\stress_share.py --share-dir "\\SERVEUR\PARTAGE\PlanningGenieStress" --processes 4 --duration-seconds 300 --keep-db
```

Le script crée une base au nom unique et un rapport JSON dans le répertoire indiqué. Avec `--keep-db`, la base de test est conservée pour analyse. Sans cette option, une base n'est supprimée qu'en cas de succès ; en cas d'échec, elle est conservée pour diagnostic.

Pour ajouter un seuil p95 d'écriture, utiliser `--max-write-p95-ms <valeur>` après avoir défini le seuil d'acceptation attendu. Aucun seuil arbitraire n'est imposé par défaut.

Le code de sortie est 0 si les critères techniques codés sont satisfaits et 2 sinon. Le succès exige notamment que tous les processus aient rendu leur résultat, qu'il n'y ait pas d'erreur worker ni d'écriture perdue, que l'intégrité soit correcte, que le mode DELETE soit actif et que le test de crash soit réussi.

### Limites du test SMB actuel

Le script `stress_share.py` lance plusieurs processus depuis une même machine cliente. Il constitue un premier test de concurrence multi-processus, mais ne suffit pas à démontrer le comportement multi-postes sur l'infrastructure de production.

La branche `feature/distributed-sqlite-stress` contient un banc complémentaire conçu pour coordonner plusieurs postes Windows. Il est conservé séparément et n'est pas supposé être présent sur `main`. Sa PR doit être évaluée et le test exécuté sur deux clients réels avant de conclure à la qualification SMB.

## 4. Interprétation et décision d'architecture

- Le banc HTTP mesure un chemin HTTP/SQLite local simplifié ; il n'est pas un benchmark complet de PlanningGenie.
- Le script SMB mesure la compatibilité du couple SQLite/SMB dans les conditions testées ; un succès ne garantit pas une disponibilité ou une durabilité absolue.
- Les tests doivent être réalisés sur le serveur Windows / NAS et le partage NTFS effectivement destinés à l'exploitation, depuis les postes représentatifs.
- Tant que les essais multi-postes, les coupures réseau et la restauration n'ont pas été validés, privilégier une base active sur disque local du serveur applicatif et des sauvegardes vers SMB.
- Ne jamais activer WAL sur un partage réseau.

## 5. Conservation des résultats

Les sorties de benchmark sont des artefacts de mesure, pas des données applicatives. Les conserver hors des répertoires de code si elles sont volumineuses ou spécifiques à une machine. Ne pas commiter automatiquement `bench-results/`, bases SQLite de test ou journaux de campagne.
