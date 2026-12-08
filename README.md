# template-app-webapp-python-fastapi-react

## Rôle

Modèle de dépôt applicatif fullstack : backend FastAPI et frontend React/Vite, configurations locales, conteneurs et valeurs de déploiement distinctes pour les deux composants.

## Technologies

Python, FastAPI, Uvicorn, SQLAlchemy et Pydantic Settings ; JavaScript/JSX, React 19, Vite, Docker/Compose, YAML Helm et GitHub Actions. Les Dockerfiles utilisent Python 3.14 et Node.js 26.

## Entrées

| Origine / destinataire | Contenu et transmission |
| --- | --- |
| CMP / app-templates | Sélection comme template GitHub ; lors du provisioning, `k3s-gitops-app` écrit les valeurs du projet dans la copie créée. |
| Développeurs / environnement applicatif | Code métier, variables d’environnement et base SQLite/PostgreSQL facultative. |

## Sorties et consommateurs

| Origine / destinataire | Contenu et transmission |
| --- | --- |
| Dépôts applicatifs / développeurs | Sources backend/frontend, Dockerfiles, CI et configurations copiés par GitHub lors de la création du dépôt. |
| GHCR / cluster cible | Deux images, `<owner>/<repo>/frontend` et `<owner>/<repo>/backend`, construites par la CI du dépôt. |
| K3s / Argo CD / infra-templates | `deploy/values-frontend.yaml` et `deploy/values-backend.yaml` de la copie applicative, utilisés pour rendre le chart générique. |

## Documentation CNP

[Fiche `template-app-webapp-python-fastapi-react` et workflows inter-repo](https://github.com/3-Istor/cnp-docs/blob/main/docs/04-templates/00-github-repositories-landscape.md#template-app-webapp-python-fastapi-react).

## Installation & Démarrage

### Prérequis

- Python 3.11 ou supérieur
- Node.js compatible avec la version de Vite du `frontend/package.json` (le Dockerfile utilise Node.js 26)
- pip et virtualenv/venv

### Backend en local

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Frontend en local

```bash
cd frontend
npm install
npm run dev
```

### Démarrage avec Docker

```bash
docker compose up --build
```

Le backend est exposé sur http://localhost:8081 et le frontend sur http://localhost:3001.

### Comptes de démo

- **Local** : `make dev-as who=fm-a|employe-a|fm-b|employe-b|staff|staff-fm` lance le backend sur :8081 avec ce profil (sans Keycloak, SQLite dans `/tmp`), puis `npm run dev` dans `frontend/`. `staff-fm` est staff et FM de `demo-a` : le sélecteur de vue de la barre latérale bascule entre la console OptiSpace et la vue entreprise.
- **Staging** : `scripts/demo-accounts-staging.sh` crée les entreprises `demo-a`, `demo-b` et leurs comptes `fm.*` / `employe.*` dans `iot-staging` (refuse tout autre realm). Il faut `vault login` sur le Vault CNP et le projet en « Client companies ». Mots de passe régénérés à chaque lancement : `vault kv get -mount=project-iot optispace/staging/demo-accounts`.

### Base de données

La configuration est pilotée par variables d’environnement. Le backend accepte trois modes :

- `DB_ENABLED=true` et `DB_TYPE=sqlite` pour un mode local sans dépendance externe
- `DB_ENABLED=true` et `DB_TYPE=postgres` pour PostgreSQL
- `DB_ENABLED=false` pour désactiver toute connexion à la base

Exemple minimal pour SQLite :

```env
DB_ENABLED=true
DB_TYPE=sqlite
SQLITE_PATH=./app.db
```

Pour PostgreSQL avec Docker, activez le profil dédié :

```bash
docker compose --profile postgres up --build
```

### Migrations de base de données

Le schéma est géré par [Alembic](https://alembic.sqlalchemy.org/), selon le standard de migration CNP v1. `docker compose up` applique les migrations avant de démarrer le backend, comme la plateforme le fait avant chaque release.

| Règle | Concrètement |
|---|---|
| M-1 | Les migrations sont des fichiers versionnés dans `backend/migrations/versions/`. |
| M-2 | Aucune modification de schéma au démarrage : pas de `Base.metadata.create_all()`. |
| M-3 | Un seul point d'entrée, `backend/migrate`, idempotent : relancé sans rien à faire, il sort en 0. |
| M-4 | En prod, seule la plateforme lance les migrations, dans un Job exécuté après une sauvegarde de la base. |
| M-5 | **Toute migration de la release N fonctionne avec le code de la release N-1**, qui tourne encore pendant le déploiement. |
| M-6 | Pas de migration descendante en prod : on corrige avec une nouvelle migration. |
| M-7 | Pas de traitement de données lourd dans une migration (le Job est arrêté après `migrations.timeout`, 5 min par défaut). Les backfills se font dans le code, par lots. |

Ce qui passe en une release et ce qui se découpe :

| Opération | Releases | Comment |
|---|---|---|
| Ajouter une table, une colonne nullable ou avec défaut | 1 | Direct. |
| Ajouter un index | 1 | `postgresql_concurrently=True` dans `op.get_context().autocommit_block()`. |
| Rendre une colonne obligatoire | 2 | N : le code écrit toujours la valeur, backfill. N+1 : `nullable=False`. |
| Supprimer une colonne ou une table | 2 | N : le code ne la lit plus. N+1 : `drop_column`. |
| Renommer ou changer le type d'une colonne | 3 | N : nouvelle colonne, écriture dans les deux, backfill. N+1 : lecture de la nouvelle. N+2 : suppression de l'ancienne. |

Au quotidien :

1. Modifier les modèles dans `backend/app/models/` (un module par table).
2. `make migration name="add email_verified"` génère la révision avec `alembic revision --autogenerate`.
3. Relire le fichier généré. L'autogenerate prend un renommage pour une suppression suivie d'un ajout.
4. `docker compose up` applique la migration en local.
5. Ouvrir la PR. La CI vérifie la règle M-5 avec [squawk](https://squawkhq.com/) sur le SQL PostgreSQL de chaque nouvelle révision.

La révision qui termine un découpage, par exemple le `drop_column` de la release N+1, le déclare dans son fichier : `squawk_ignore = ["ban-drop-column"]`. Une migration qui casse vraiment la version en cours demande le label de PR `migration:breaking`, puis la validation d'un admin du projet au moment de la release.

Pour lancer une release, poser un tag `vX.Y.Z` sur main. La CI publie les images avec le tag `X.Y.Z`.

## Structure du projet

Structure actuelle du dépôt :

```text
template-app-webapp-python-fastapi-react/
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── migrate                   # point d'entrée des migrations
│   ├── .squawk.toml              # règles du lint de migration
│   ├── migrations/
│   │   ├── env.py
│   │   └── versions/
│   ├── scripts/
│   │   └── lint_migrations.py
│   └── app/
│       ├── __init__.py
│       ├── config.py
│       ├── database.py
│       ├── models/
│       ├── main.py
│       ├── test_main.py
│       └── test_migrations.py
├── deploy/
│   ├── values-backend.yaml
│   └── values-frontend.yaml
├── frontend/
│   ├── Dockerfile
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   └── src/
│       ├── App.jsx
│       ├── main.jsx
│       └── style.css
├── docker-compose.yml
├── Makefile
└── README.md
```

Structure cible recommandée pour faire évoluer le backend sans casser l’architecture :

```text
backend/app/
├── core/
│   └── config.py
├── database/
│   ├── base.py
│   └── session.py
├── models/
├── schemas/
├── routers/
├── services/
└── main.py
```

Règle pratique : les routes restent fines, les validations vivent dans les schémas Pydantic, et la logique métier doit sortir du router dès qu’elle devient non triviale.

## Installation d’une salle par NFC (IOT-104)

Sur la fiche d’un boîtier qui annonce `X-Device-Audio: 1`, le facility manager peut le faire sonner (quatre motifs) ou lancer un test de détection de 30 secondes avec le radar sélectionné. Le bip part localement à la détection. Le boîtier confirme la commande quand elle se termine.


Le staff ouvre **Préparer un boîtier NFC** (`/install`), renseigne l’identifiant
`esp32-` suivi de la MAC en majuscules et l’alias Keycloak de l’entreprise.
Le jeton de contrôle est affiché une seule fois : le provisionner dans
`CONTROL_TOKEN` du firmware par canal privé. Une nouvelle préparation révoque
le jeton précédent. L’étiquette NFC contient seulement le domaine de l’app
suivi de `/admin/spaces?device=<identifiant>` (les anciennes étiquettes
`/admin/install?device=` redirigent), jamais un mot de passe ni un jeton.

Après SSO, seul un FM de l’entreprise préparée voit et règle ce boîtier, depuis **Salles et
bulles**. Onglet « Ajouter un espace » : le scan demande d’abord « Dans un espace
existant » (sans boîtier ; un espace équipé n’en reçoit pas un second, le FM
détache d’abord l’ancien) ou « Créer un nouvel espace ». Wi-Fi et portée radar se règlent avant
l’enregistrement. Onglet « Modifier et régler », sous-onglet « Boîtier » : Wi-Fi,
portée, desceller. `POST /api/v1/installations/{id}/attach` garde le jeton de
contrôle du boîtier, qui reste scellé jusqu’au descellement explicite. Un employé
qui scanne l’étiquette voit un message vers Réserver ; le staff est renvoyé vers
Boîtiers. Le staff affecte un boîtier à une entreprise, jamais à une salle ; le FM
l’affecte, le déplace ou le détache depuis **Boîtiers** (`PATCH /api/v1/devices/{id}`)
sans toucher au jeton. Seule une préparation pour une autre entreprise le révoque
et retire le boîtier de la salle de l’ancienne.

Le premier Wi-Fi se configure à proximité sans bouton : après 30 s consécutives
sans connexion, le firmware ouvre pendant 5 min le réseau temporaire
`OptiSpace-<six derniers caractères de la MAC>`, code privé propre à la carte,
page locale `http://192.168.4.1`, puis retour au réseau normal et à OptiSpace.
L’application HTTPS ne contacte pas directement cette page HTTP locale.
Le téléphone rejoint explicitement le réseau ; le NFC ouvre seulement la page
du boîtier. L'AP WPA2 privé se ferme dès confirmation du backend ; aucune
authentification SSO dans le portail local, aucun jeton cloud à y saisir.
Une seule ouverture automatique par démarrage : après expiration, débrancher
et rebrancher l'alimentation permet de réessayer. BOOT 3 s reste facultatif.

Pour le changement distant de Wi-Fi, provisionner `DEVICE_COMMAND_KEY` dans
Vault (clé Fernet aléatoire : 32 octets encodés en base64 URL-safe). Conserver
la même clé sur tous les pods et à chaque redémarrage ; ne pas la remplacer
tant que des commandes Wi-Fi attendent. Sans clé, les réglages radar restent
utilisables. Aucun secret n’a été ajouté à Vault ni à un `.env` par l’agent.

L’objet interroge `POST /api/v1/device-control/poll` toutes les 5 s avec son
jeton `X-Device-Token`. Cette seule route supplémentaire contourne le SSO.
Le contrat de télémétrie reste inchangé. Les commandes expirent après 120 s,
une seule est active par objet, et un reboot invalide la commande en cours.
Le facility manager choisit une seule portée, appliquée aux deux limites du
radar après confirmation. Si les limites enregistrées diffèrent, le curseur
propose la plus grande et la fiche affiche les deux distances existantes.
Une portée n’est confirmée qu’après ACK et relecture exacte, sensibilités et
délai conservés ; après une erreur, une nouvelle lecture est obligatoire.
Les secrets Wi-Fi sont supprimés de la commande quand elle se termine ; une
expiration est constatée à la lecture suivante (FM ou boîtier), le secret chiffré
reste en base jusque-là.

La liste Wi-Fi provient d’une commande `scan_wifi` exécutée par l’ESP32 :
recherche asynchrone, au plus 12 SSID distincts classés par signal. Le FM choisit
un réseau puis saisit son mot de passe ; « Réseau masqué » permet une saisie
manuelle. Les réseaux ouverts et Enterprise apparaissent indisponibles dans ce
parcours WPA2 personnel. Le portail local propose aussi les réseaux détectés.
Le navigateur ne scanne pas le Wi-Fi et n’invente aucun réseau en cas d’erreur.

Le firmware correspondant est dans `Firmware_IOT`, branche locale
`IOT-104-wifi-sans-bouton`, avec `CONTROLE_DISTANT=1`, `CONTROL_TOKEN` individuel,
`SETUP_PASSWORD` privé de 12 à 63 caractères, certificat `ROOT_CA`
valide et URL HTTPS. Aucun flash ni déploiement automatique. Pour une recette
logicielle, `simulator/control.py` simule le protocole sur localhost seulement
(jeton de test dans `DEVICE_CONTROL_TOKEN`) ; aucun essai physique n’est prouvé.

## Agenda personnel : clé `CALENDAR_KEY`

L’adresse iCal secrète d’un utilisateur donne accès en lecture à tout son agenda :
`app_user.calendar_url` n’en garde que le jeton Fernet. Provisionner
`CALENDAR_KEY` dans Vault (clé Fernet, distincte de `DEVICE_COMMAND_KEY`), la
même sur tous les pods ; la changer rend illisibles les agendas déjà liés
(503 `CALENDAR_UNAVAILABLE`, l’utilisateur relie son agenda). Sans clé, lier un
agenda répond 503 ; une adresse en clair enregistrée avant la clé reste lue, puis
est chiffrée sur place à la première lecture une fois la clé posée. Les créneaux
occupés sont gardés 10 min en mémoire par pod (fenêtre : aujourd’hui à Paris
+ 9 jours). Chaque téléchargement écrit une ligne WARNING
`calendar fetch user=… bytes=… download_ms=… parse_ms=…`, jamais l’adresse. Pendant un canary ou après un rollback, un ancien pod lit
l’adresse chiffrée comme invalide (422) : les créneaux personnels restent vides
jusqu’au déploiement suivant.

## Documentation interactive

Une fois le backend démarré, ouvrez :

- http://localhost:8000/api/docs pour Swagger UI (schéma : `/api/openapi.json`)

Si vous passez par Docker Compose : http://localhost:8081/api/docs. En staging et en prod, `/api/docs` s'ouvre sans connexion ; les appels « Try it out » demandent une session.

## Tests

```bash
cd backend
pytest
```

## 🤖 Tu travailles avec une IA ?

Le dépôt contient un harnais d'agent : l'agent trouve seul les commandes, les conventions et l'usage des services de la plateforme, sans qu'on ait à les lui rappeler.

| Fichier | Rôle |
|---|---|
| [AGENTS.md](AGENTS.md) | Lu par tous les agents (Claude Code, Codex, Cursor, Copilot) à chaque session : commandes, contrat avec la plateforme, conventions, pièges. À compléter avec ce que fait l'app. |
| [CLAUDE.md](CLAUDE.md) | Importe `AGENTS.md` et ajoute les consignes propres à Claude Code. |
| `.claude/skills/using-cnp-services/` | Base de données, sauvegardes, secrets, SSO et utilisateur connecté, releases, logs, mise en veille. Chargée quand la tâche les concerne. |
| `.claude/rules/migrations.md` | Règles de migration, chargées quand l'agent touche les modèles ou les migrations. |
| `.claude/settings.json` | Ce qui doit tenir à chaque fois : lecture des `.env` interdite, confirmation avant d'éditer les fichiers gérés par la plateforme, plugin `cnp` (MCP de la CMP et guides de la plateforme). |

Vérification : `make install` une fois, puis `make check`. Une erreur qu'un agent fait deux fois s'ajoute dans la section « Gotchas » d'`AGENTS.md`, ou devient une règle de `.claude/settings.json` si elle ne souffre aucune exception.
