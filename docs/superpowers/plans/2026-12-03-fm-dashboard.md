# Tableau de bord FM (algorithme) — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** le FM voit, pour toute son entreprise et sur ses heures ouvrées, les quatre durées de chaque salle et bulle, leur écart à la période précédente, une synthèse et des recommandations calculées sans IA.

**Architecture:** `insights.compute` ne compte plus que les minutes ouvrées de l'entreprise (masque calculé depuis `org_settings`) et ajoute `reserved_empty_min`. Un nouveau service `services/company.py` appelle `insights.compute` pour chaque espace actif, sur la période et la précédente, agrège, écrit la synthèse et applique les règles. `GET /api/v1/insights/company` l'expose ; `Dashboard.jsx` est refait d'après la maquette.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, pytest + TestClient ; React (Vite), `app.css`.

**Spec:** `docs/superpowers/specs/2026-12-03-fm-dashboard-assistant-design.md` (livraison 1). Maquette : https://claude.ai/artifact/BhGcA35d5BmCD1kB7UKjv9 (v3).

## Global Constraints

- Règles d'`AGENTS.md` : routers minces, `services/`, `schemas/`, `DomainError(status, code)` → `{"detail": "<CODE>"}`, `app.clock.now()`, `Depends(get_db)`, `require_fm`, aucun timer serveur.
- Migration `0007`, `down_revision = "0006"`, additive avec défauts serveur (l'ancienne release doit tourner sur la base migrée).
- Heures ouvrées par défaut : 9 h–18 h, lundi–vendredi, Europe/Paris.
- Quatre durées : occupé avec réservation (`occupied_reserved_min`), occupé sans réservation (`occupied_unreserved_min`), réservé sans personne (`reserved_empty_min`), libéré (`released_min`). Les minutes sans mesure ne sont dans aucune.
- Salles de réunion et bulles, type affiché ; les règles ne comparent que des espaces de même type.
- Bornes : période ≤ 31 jours (`INVALID_PERIOD`), ≤ 50 espaces.
- Couleurs de la part « occupé avec réservation / réservé » : ≥ 60 % vert, 45–59 % orange, < 45 % rouge.
- UI : un niveau de cadre, liste = `.card.rows` + `.hl`, rayons 14/6/8, 3 couleurs d'état + gris, mouvement `--t1..3`.
- Aucun appel IA dans ce plan.
- Commits en anglais, concis, trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Période qui traverse un changement d'heure (29 mars, 25 octobre) : minutes ouvrées toujours 9 h–18 h heure de Paris → test tâche 2.
2. « Aujourd'hui » un samedi, ou avant l'ouverture : `period_min = 0`, statut `closed`, pas de division par zéro, l'écran affiche « Jour non ouvré » → tests tâches 2 et 3.
3. Espace d'une autre entreprise ou désactivé : jamais dans la réponse → test tâche 3.
4. Réglages incohérents (fermeture ≤ ouverture, aucun jour) : refusés en 422 → test tâche 1.
5. Entreprise sans aucun espace : 200 avec listes vides, pas d'erreur → test tâche 3.

---

### Task 1: Heures ouvrées dans les réglages de l'entreprise

**Files:**
- Create: `backend/migrations/versions/20261203_0007_opening_hours.py`
- Modify: `backend/app/models/org_settings.py`, `backend/app/services/settings.py` (`DEFAULTS`), `backend/app/schemas/settings.py`, `frontend/src/pages/admin/Settings.jsx`
- Create (test): `backend/app/test_settings.py`

**Interfaces:**
- Produces: colonnes `open_hour: int` (défaut 9), `close_hour: int` (défaut 18), `open_days: str` (défaut `"12345"`, chiffres ISO 1 = lundi … 7 = dimanche) sur `OrgSettings` ; mêmes clés dans `SettingsOut` / `SettingsPatch` ; `settings.get(db, org)` les renvoie.

- [ ] **Step 1: tests** — `test_opening_hours_defaults` (GET `/api/v1/settings` → `open_hour == 9`, `close_hour == 18`, `open_days == "12345"`) ; `test_opening_hours_patch` (PATCH `{"open_hour": 8, "close_hour": 20, "open_days": "123456"}` → relu identique) ; `test_opening_hours_invalid` (PATCH `{"open_hour": 18, "close_hour": 9}` → 422 ; `{"open_days": ""}` → 422 ; `{"open_days": "18"}` → 422 ; `{"close_hour": 25}` → 422).
- [ ] **Step 2:** `cd backend && .venv/bin/python -m pytest app/test_settings.py -q` → FAIL.
- [ ] **Step 3:** colonnes + migration (`server_default` "9", "18", "12345") + `DEFAULTS` + schémas. Validation Pydantic : heures 0–24, `open_days` motif `^[1-7]{1,7}$` sans doublon ; la cohérence ouverture < fermeture se vérifie après fusion avec la ligne existante, dans `routers/settings.py`, qui lève déjà `DomainError(422, "INVALID_SETTINGS")` pour les durées.
- [ ] **Step 4:** Settings.jsx : bloc « Heures ouvrées » (deux `<input type="time" step="3600">` ou sélecteurs d'heure, sept cases à cocher des jours), même style que les réglages existants.
- [ ] **Step 5:** tests PASS, `make check` vert ; `make migration` non requis (migration écrite à la main), vérifier `alembic upgrade head` sur SQLite via la suite.
- [ ] **Step 6: Commit** `feat: company opening hours in settings`

### Task 2: `insights.compute` sur les heures ouvrées, et `reserved_empty_min`

**Files:**
- Modify: `backend/app/services/insights.py`
- Test: `backend/app/test_insights.py`

**Interfaces:**
- Consumes: `settings.get(db, org).open_hour/close_hour/open_days` (tâche 1).
- Produces: `compute(db, space_id, frm, to, now) -> dict` (signature inchangée). Nouveautés : `kpis["reserved_empty_min"]` ; `kpis["period_min"]` = minutes ouvrées de la période ; `status == "closed"` quand `period_min == 0` ; tous les ensembles (occupé, observé, réservé, libéré) restreints aux minutes ouvrées ; `hourly` inchangé dans sa forme (les heures fermées valent 0).

- [ ] **Step 1: tests**
  - `test_night_minutes_ignored` : présence 20 h–21 h Paris un mardi → `occupied_min == 0`, `occupied_unreserved_min == 0`.
  - `test_reserved_empty` : réservation 10 h–11 h, observations `absent` de 10 h à 10 h 10, libérée à 10 h 10 → `reserved_empty_min == 10`, `released_min == 50`.
  - `test_weekend_closed` : période samedi 00 h–dimanche 00 h → `kpis["period_min"] == 0`, `status == "closed"`, aucun taux ne lève.
  - `test_custom_hours` : `open_hour=8, close_hour=20, open_days="123456"` → un samedi entier vaut 720 minutes.
  - `test_dst_day` : dimanche 29 mars 2026 avec `open_days="1234567"` → 540 minutes.
  - Les tests existants qui supposaient 24 h/24 sont ajustés : documenter chaque ajustement dans le commit.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** calculer une fois `open: set[int]` = index des minutes de [frm, to[ dont l'heure locale Paris est dans [open_hour, close_hour[ et le jour ISO dans `open_days` (itérer par jour local, pas par minute) ; `total = len(open)` ; intersecter `occupied`, `observed`, `booked`, `effective`, `released` avec `open` ; `reserved_empty_min = len((observed - occupied) & effective)`. Taux et phrases de `_summary` inchangés (ils lisent `kpis`).
- [ ] **Step 4:** PASS, suite complète verte.
- [ ] **Step 5: Commit** `feat: insights count company opening hours only`

### Task 3: `services/company.py` et `GET /api/v1/insights/company`

**Files:**
- Create: `backend/app/services/company.py`, `backend/app/test_company.py`
- Modify: `backend/app/routers/insights.py`

**Interfaces:**
- Consumes: `insights.compute` (tâche 2).
- Produces (utilisé par le plan assistant) :
  - `company.compute(db, organization: str, frm: datetime, to: datetime, now: datetime, *, max_days: int = 31) -> dict` ;
  - réponse : `{"period": {from,to}, "previous_period": {from,to}, "status": "ok"|"partial"|"no_data"|"closed", "totals": K, "previous_totals": K, "spaces": [{"id","name","type","capacity","floor","equipment","kpis": K, "previous": K, "reliable": bool}], "summary": [str], "recommendations": [{"space_id","kind","level","text"}]}` ;
  - `K` = les compteurs de `insights.compute` (`period_min`, `observed_min`, `unknown_min`, `occupied_reserved_min`, `occupied_unreserved_min`, `reserved_empty_min`, `released_min`, `reserved_initial_min`, `no_show_count`, `evaluated_count`) sommés, plus `coverage_pct` et `used_pct` (= `occupied_reserved_min / reserved_initial_min`, `None` si 0).
- Repris de Raphaël (`origin/codex/room-decision-analysis:backend/app/services/reports.py`) : période précédente par décalage de jours calendaires à Paris (DST), `reliable()` (couverture ≥ 80 % et ≥ 300 min observées), seuils `RULES`. Non repris : Groq, `_report_metrics`, `ARRIVAL`, `EQUIPMENT`, PDF.

- [ ] **Step 1: tests** (fixtures `conftest.py`, deux entreprises)
  - `test_company_isolation` : un espace de l'entreprise B n'apparaît jamais ; un espace inactif non plus.
  - `test_company_types` : une bulle et une salle → deux lignes, `type` renseigné.
  - `test_company_totals` : `totals[k] == sum(space["kpis"][k])` pour chaque compteur.
  - `test_company_previous_period` : 7 jours → `previous_period` = les 7 jours précédents, mêmes heures Paris.
  - `test_company_empty` : entreprise sans espace → 200, `spaces == []`, `summary` non vide (« Aucun espace suivi. »).
  - `test_company_closed_day` : samedi → `status == "closed"`.
  - `test_company_period_limit` : 32 jours → 400 `INVALID_PERIOD`.
  - `test_company_rules` : salle fiable avec `reserved_empty_min / reserved_initial_min ≥ 20 %` et ≥ 120 min réservées → recommandation `kind == "RESERVED_EMPTY"`, `level == "bad"` ; salle peu couverte → `COVERAGE`, `level == "warn"` ; la meilleure `used_pct` fiable → `BEST`, `level == "good"`.
  - `test_company_requires_fm` : employé → 403.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** `compute` : bornes (minute ronde, `frm < to`, ≤ `max_days` jours Paris) sinon `DomainError(400, "INVALID_PERIOD")` ; espaces actifs de l'organisation triés par nom, > 50 → `DomainError(400, "TOO_MANY_SPACES")`. Synthèse : phrases françaises à trous (heures réservées, occupé avec réservation et sa part, écart en points, réservations sans personne et l'espace qui en a le plus, occupé sans réservation et l'espace qui en a le plus, temps libéré), une phrase par fait, durées `X h YY`. Règles : `COVERAGE` (non fiable, warn), `UNRESERVED` (≥ 10 % du temps occupé et ≥ 30 min, warn), `RESERVED_EMPTY` (≥ 20 % et ≥ 120 min réservées, bad), `UNDERUSE` (`occupied_*` / `observed_min` < 20 % sur ≥ 10 jours ouvrés, bad, comparé seulement aux espaces de même type), `BEST` (good) ; tri bad, warn, good puis volume.
- [ ] **Step 4:** route `GET /insights/company?from=&to=` dans `routers/insights.py`, `require_fm`, `company.compute(db, user.organization, frm, to, clock.now())`.
- [ ] **Step 5:** mesure : un test `test_company_timing` crée 50 espaces × 31 jours d'observations à la minute pendant les heures ouvrées et affiche la durée (`print`, pas d'assertion bloquante) ; noter le chiffre dans le rapport de tâche. Au-delà de 2 s : le signaler, ne pas optimiser dans ce plan.
- [ ] **Step 6:** PASS, suite verte. **Commit** `feat: company-wide insights endpoint`

### Task 4: Tableau de bord refait

**Files:**
- Modify: `frontend/src/pages/admin/Dashboard.jsx`, `frontend/src/styles/app.css`, `frontend/src/messages.js` (codes `INVALID_PERIOD`, `TOO_MANY_SPACES`)

**Interfaces:**
- Consumes: `GET /api/v1/insights/company` (tâche 3), `GET /api/v1/spaces/{id}/insights` (fiche, `hourly`), appels existants de « En ce moment » et « À traiter ».

- [ ] **Step 1:** reproduire la maquette v3 avec les classes existantes : ligne d'heures ouvrées + fiabilité sous l'en-tête ; onglets « Vue d'ensemble » / « Conversations » (le second masqué tant que le plan assistant n'est pas livré) ; 4 indicateurs (`.kpis`) avec pastille d'écart verte/rouge selon le sens favorable (occupé avec réservation ↑ = vert ; occupé sans réservation ↑ = rouge ; réservé sans personne ↑ = rouge ; libéré ↑ = vert) ; synthèse + recommandations (puce ▼ rouge / ● orange / ▲ vert) ; comparaison `.card.rows`, barre empilée des quatre durées (`role="img"` + `aria-label`), part colorée, ligne dépliable (`aria-expanded`) qui charge la fiche à la demande ; colonne droite « En ce moment » et « À traiter » inchangés ; « Jour non ouvré » si `status == "closed"`. Sélecteur de période : Aujourd'hui, 7 derniers jours (défaut), 30 derniers jours. Le calcul entreprise n'est plus rechargé toutes les 60 s (seul « En ce moment » l'est).
- [ ] **Step 2:** `make check` vert ; `docker compose up --build`, vérifier la page à 1440 px et 390 px (captures dans le rapport de tâche).
- [ ] **Step 3: Commit** `feat: FM dashboard by space with four durations`

### Task 5: Fin de la livraison 1

- [ ] `make check` (sortie complète dans le rapport), PR `IOT-<n>: FM dashboard by space and opening hours` vers `main`, CI verte. La doc iot-doc est mise à jour à la fin de la session (plan assistant, tâche 7).
