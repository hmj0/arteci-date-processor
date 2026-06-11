# ARTECI Date Processor

API haute performance de standardisation des formats de date (DMY/MDY) — Challenge technique Artefact Côte d'Ivoire.

Construite avec **FastAPI**, **Polars** et **MinIO**, instrumentée avec **OpenTelemetry** (visualisation **SigNoz**), conteneurisée avec **Docker** et déployable sur **Kubernetes**.

---

## 1. Le problème

L'application interne ARTECI ingère des fichiers de revues provenant de sources hétérogènes. La validation des colonnes de dates est un goulot d'étranglement sur les fichiers volumineux : les dates arrivent en format anglais (MDY), français (DMY), voire **mélangés dans une même colonne**.

Cette API intervient à la fin de la phase de traitement : elle détecte, standardise et retourne les colonnes de dates au format unique **`JJ-MM-AAAA HH:mm:ss`**, en modifiant le fichier directement dans MinIO.

## 2. Résultats de performance

Mesures réalisées sur les fichiers de test fournis (machine : Linux, 4 CPU utilisés par le traitement) :

| Fichier | Taille | Lignes | Référence Artefact | **Cette API** | Gain |
|---|---|---|---|---|---|
| lst_of_users_anon_1.csv | 28 MB | 320 399 | ~20 s | **~0,5 s** | ~40× |
| lst_of_users_anon_2.csv | 182 MB | 2 119 517 | ~50 s | **~3 s** | ~17× |
| lst_of_users_anon_3.csv | 931 MB | 10 799 773 | ~2 min | **~19,5 s** | ~6× |

**Empreinte mémoire : ~131 MB en pic** sur le fichier de 931 MB (mesurée sur le processus de l'API), grâce au traitement en streaming. L'API tient donc très largement dans les 8 GB du système de test, et plusieurs traitements peuvent tourner en parallèle.

## 3. Choix techniques et justifications

### Python + FastAPI + Polars (plutôt que Go ou Rust)

Le besoin est dominé par du traitement de données columnar, pas par la couche HTTP. **Polars** est une bibliothèque DataFrame écrite en **Rust**, vectorisée et multi-threadée : on obtient des performances de niveau natif tout en gardant la productivité et la lisibilité de Python. Les benchmarks ci-dessus le confirment : le facteur limitant n'est pas le langage hôte mais la stratégie de traitement (streaming, vectorisation).

- **FastAPI** : framework async moderne, validation automatique des entrées (Pydantic), documentation OpenAPI générée (`/docs`).
- **Polars en mode lazy/streaming** (`scan_csv` → `sink_csv`) : le fichier est traité par morceaux, jamais chargé entièrement en mémoire. C'est ce qui explique les 131 MB de pic sur un fichier de 931 MB.
- **uv** : gestionnaire de dépendances rapide et reproductible (`uv.lock` gelé).

### Stratégie de normalisation des dates

Pour chaque colonne, l'API construit une chaîne de tentatives de parsing **vectorisées** (pas de boucle Python ligne par ligne) :

1. Les formats du type **déclaré** par l'utilisateur (DMY ou MDY) — c'est lui qui tranche les dates ambiguës comme `05/03/2020` ;
2. Les formats de **l'autre type** — c'est ce qui permet de gérer les **formats mixtes** dans une même colonne (`25/03/2020` et `07/17/2019` côte à côte) ;
3. Les formats **non ambigus** (ISO, timestamps avec heure).

`pl.coalesce` retient le premier parsing réussi ; une cellule qui ne correspond à aucun format est **retournée telle quelle** (règle métier : ne jamais bloquer le traitement).

### Image Docker : `python:3.12-slim` plutôt qu'Alpine

Le système de test d'Artefact tourne sous Alpine 3.22, mais un conteneur ne partage que le **noyau** de l'hôte : une image base Debian y fonctionne parfaitement. Le choix de `slim` plutôt que `python:3.12-alpine` est délibéré :

- Polars distribue des **wheels glibc** optimisés ; sous Alpine (musl), on risque des compilations longues ou des binaires moins performants ;
- L'allocateur mémoire de musl est moins adapté aux charges data intensives.

L'image est construite en **multi-stage** (le stage final ne contient ni uv ni caches de build), tourne avec un **utilisateur non-root**, et un `.dockerignore` exclut données et fichiers inutiles. Taille finale : ~437 MB.

### Écriture « en place » dans MinIO

Conformément aux clarifications obtenues auprès de l'équipe Artefact : l'API est **agnostique au bucket**. Quel que soit le bucket reçu en paramètre, elle lit le fichier, le traite, et **l'écrase au même emplacement** (même bucket, même nom). Dans le flux réel, le fichier lui parvient depuis `processeddata`, déposé par une première API de traitement.

## 4. Endpoints

### `GET /columns`

Retourne la liste des colonnes d'un fichier stocké dans MinIO.

| Paramètre (query) | Description |
|---|---|
| `bucket` | Nom du bucket MinIO |
| `file` | Chemin du fichier dans le bucket |

```bash
curl "http://localhost:8000/columns?bucket=processeddata&file=mon_fichier.csv"
# → {"columns": ["CODE_LOGIN", "LOGIN", ..., "DATE_CREATION", ...]}
```

### `POST /processDate`

Traite les colonnes de dates, met à jour le fichier **en place** dans MinIO et retourne les 100 premières lignes après traitement complet.

| Champ (JSON) | Description |
|---|---|
| `date_columns` | Liste des colonnes de dates à traiter |
| `date_formats` | Format de chaque colonne (`DMY` ou `MDY`), même ordre que `date_columns` |
| `bucket` | Bucket MinIO contenant le fichier |
| `file` | Chemin complet du fichier dans le bucket |

```bash
curl -X POST "http://localhost:8000/processDate" \
  -H "Content-Type: application/json" \
  -d '{
    "date_columns": ["DATE_CREATION", "DATE_DESACTIVATION"],
    "date_formats": ["MDY", "MDY"],
    "bucket": "processeddata",
    "file": "mon_fichier.csv"
  }'
# → {"preview": [ ...100 premières lignes normalisées... ]}
```

### Gestion d'erreurs (messages explicites et actionnables)

| Cas | Code | Message |
|---|---|---|
| Bucket inexistant | 404 | `Le bucket 'X' est introuvable sur MinIO.` |
| Fichier inexistant | 404 | `Le fichier 'X' est introuvable dans le bucket 'Y'.` |
| Colonne absente du fichier | 422 | `Colonnes inexistantes dans le fichier : [...]. Colonnes disponibles : [...]` |
| Format non supporté | 422 | `Format non supporté : 'X'. Formats acceptés : DMY, MDY.` |
| Fichier illisible comme CSV | 422 | `Impossible de lire le fichier 'X' comme CSV : ...` |

Un endpoint `GET /health` est exposé pour les probes Kubernetes.

## 5. Règles métier couvertes (et testées)

Chaque règle du cahier des charges a son test unitaire (`tests/test_date_processor.py`, 10 tests) :

- Formats **mixtes** DMY/MDY au sein d'une même colonne → les deux sont détectés et normalisés ;
- Date **ambiguë** → le format déclaré par l'utilisateur tranche ;
- Cellule **mal formatée** → retournée telle quelle, le traitement continue ;
- Cellule **vide** → conservée, sans erreur ;
- **Timestamps** ISO avec heure → l'heure est conservée dans la sortie ;
- Colonnes **hors `date_columns`** → jamais modifiées ;
- Le **preview** des 100 lignes reflète l'état du fichier après traitement complet ;
- La version streaming produit un résultat strictement identique à la version en mémoire.

```bash
uv run pytest tests/ -v
```

## 6. Observabilité (OpenTelemetry + SigNoz)

Tous les endpoints et fonctions principales sont instrumentés selon les standards **OpenTelemetry** :

- **Traces** couvrant le cycle de vie complet d'une requête, avec un span par étape :
  `POST /processDate` (auto) → `minio.download` → `csv.validate_columns` → `dates.process_streaming` → `minio.upload` → `csv.preview`.
  Chaque span porte des attributs métier (bucket, fichier, taille en octets, colonnes traitées) pour faciliter le debugging en production.
- **Logs structurés** (JSON) avec niveau de sévérité, timestamp et contexte, exportés vers SigNoz et corrélés aux traces.
- **Export configurable** : si `OTEL_EXPORTER_OTLP_ENDPOINT` est vide, les spans s'affichent en console (mode debug) ; sinon ils partent en OTLP/gRPC vers le collecteur (SigNoz).

Dans SigNoz : le service apparaît sous le nom `arteci-date-processor` (Services, Traces, Logs).

## 7. Démarrage

### Prérequis

- Docker + Docker Compose
- (Optionnel, local sans Docker) Python ≥ 3.12 et [uv](https://docs.astral.sh/uv/)
- (Optionnel, observabilité) SigNoz installé via son docker-compose officiel — le réseau `signoz-net` doit exister
- (Optionnel, K8s) minikube + kubectl

### Option A — Docker Compose (recommandé)

```bash
# 1. Cloner le repo
git clone https://github.com/hmj0/arteci-date-processor.git
cd arteci-date-processor

# 2. (Si SigNoz n'est pas installé) retirer la section networks/signoz-net
#    et la variable OTEL_EXPORTER_OTLP_ENDPOINT du docker-compose.yml

# 3. Démarrer
docker compose up -d

# 4. Vérifier
curl http://localhost:8000/health
```

- API : http://localhost:8000 (Swagger : http://localhost:8000/docs)
- Console MinIO : http://localhost:9006 (identifiants dans le docker-compose)
- SigNoz (si installé) : http://localhost:8080

Créer les buckets `raw` et `processeddata` via la console MinIO (ou un script), y déposer un fichier, puis appeler l'API.

### Option B — Développement local (sans conteneur)

```bash
uv sync                          # installe les dépendances
docker compose up -d minio       # seul MinIO en conteneur
uv run fastapi dev app/main.py   # API en mode rechargement auto
```

La configuration se fait par variables d'environnement (valeurs par défaut adaptées au dev local dans `app/config.py`) : `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `OTEL_EXPORTER_OTLP_ENDPOINT`, etc.

### Option C — Kubernetes

```bash
# 1. Démarrer un cluster local (exemple minikube)
minikube start --driver=docker --memory=3072 --cpus=2

# 2. Déployer l'ensemble des manifests
kubectl apply -f k8s/

# 3. Suivre le démarrage
kubectl get pods -n arteci
# arteci-api-xxx   1/1   Running   (× 2 replicas)
# minio-0          1/1   Running

# 4. Accéder à l'API depuis la machine
kubectl port-forward -n arteci svc/arteci-api 8000:8000
curl http://localhost:8000/health
```

Contenu des manifests (`k8s/`) :

| Fichier | Ressource | Rôle |
|---|---|---|
| `00-namespace.yaml` | Namespace `arteci` | Isolation des ressources |
| `configmap.yaml` | ConfigMap | Configuration non sensible (endpoint MinIO, OTel) |
| `secret.yaml` | Secret | Identifiants MinIO |
| `api-deployment.yaml` | Deployment (2 replicas) | API, probes liveness/readiness sur `/health`, resource requests/limits calibrés sur les mesures réelles (pic ~131 MB) |
| `api-service.yaml` | Service ClusterIP | Nom stable + répartition de charge entre replicas |
| `minio-statefulset.yaml` | StatefulSet + PVC 5Gi | MinIO avec stockage persistant |
| `minio-service.yaml` | Service ClusterIP | Accès interne `minio:9000` |

**Scalabilité** : l'API étant sans état (les fichiers temporaires sont locaux à chaque requête), il suffit d'augmenter `replicas` — ou d'ajouter un HorizontalPodAutoscaler — pour absorber plus de trafic. Le traitement streaming garantit une consommation mémoire stable quelle que soit la taille des fichiers.

## 8. CI/CD (GitHub Actions)

Pipeline : `.github/workflows/ci-cd.yml`, déclenché à chaque push/PR sur `main`.

| Étape | Justification |
|---|---|
| **Job `test`** (pytest) | Porte d'entrée : aucune image n'est publiée si une règle métier est cassée. |
| **Job `build-and-push`** avec `needs: test` | Le build ne démarre que si les tests passent. |
| Condition `push` sur `main` uniquement | Les pull requests sont testées mais ne publient pas d'image non validée. |
| Double tag `latest` + SHA du commit | `latest` pour la simplicité d'usage, le SHA pour tracer chaque image vers son commit exact (rollback possible). |
| Cache de build (`type=gha`) | Réutilisation des couches Docker entre les runs → builds rapides. |
| Identifiants via **GitHub Secrets** | Aucun secret en clair dans le dépôt (`DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`). |

Image publiée : **https://hub.docker.com/r/hmj01/arteci-date-processor**

## 9. Structure du projet

```
.
├── app/
│   ├── main.py                  # Point d'entrée FastAPI
│   ├── config.py                # Configuration par variables d'environnement
│   ├── telemetry.py             # Setup OpenTelemetry (traces + logs)
│   ├── routers/
│   │   └── files.py             # Endpoints /columns et /processDate
│   └── services/
│       ├── minio_client.py      # Client MinIO
│       └── date_processor.py    # Moteur de normalisation (eager + lazy/streaming)
├── tests/
│   └── test_date_processor.py   # 10 tests couvrant les règles métier
├── k8s/                         # Manifests Kubernetes
├── .github/workflows/ci-cd.yml  # Pipeline CI/CD
├── Dockerfile                   # Multi-stage, non-root
├── docker-compose.yml           # API + MinIO (+ raccordement SigNoz)
└── pyproject.toml / uv.lock     # Dépendances (uv)
```

## 10. Limites connues et améliorations possibles

- **Formats supportés** : la liste couvre les variantes courantes DMY/MDY (séparateurs `/` et `-`, années 2 ou 4 chiffres, avec ou sans heure) et l'ISO. Des formats exotiques (mois en toutes lettres, fuseaux horaires) nécessiteraient d'étendre la liste — l'architecture le permet en ajoutant des entrées dans `date_processor.py`.
- **CSV uniquement** : le cahier des charges mentionne aussi des sources Excel/logs en amont ; l'API traite le format CSV (séparateur `;`). Le support `.xlsx` serait un ajout naturel (Polars sait les lire).
- **Écriture non atomique dans MinIO** : si l'upload échoue à mi-chemin, le fichier distant pourrait être corrompu. En production, on écrirait vers une clé temporaire puis on ferait une copie serveur (`CopyObject`) avant suppression.
- **Secrets Kubernetes en clair dans le repo** : acceptable pour un challenge ; en production, on utiliserait Sealed Secrets, External Secrets ou Vault.
- **SigNoz hors du docker-compose du projet** : SigNoz est déployé via son compose officiel (recommandation de l'éditeur) ; le compose du projet s'y raccorde par le réseau externe `signoz-net`. Les manifests K8s de SigNoz peuvent être ajoutés via leur chart Helm officiel.
- **Authentification de l'API** : hors périmètre du challenge (API interne), mais un middleware d'auth (clé d'API, OAuth2) serait requis pour une exposition plus large.

---

*Projet réalisé dans le cadre du challenge stagiaire DevOps / Data Platform — Artefact Côte d'Ivoire.*