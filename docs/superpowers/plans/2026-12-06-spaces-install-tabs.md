# IOT-108 Salles et bulles tabs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One FM page « Salles et bulles » with tabs « Ajouter un espace » / « Modifier et régler », where an FM creates a space or attaches a prepared box to a box-less space, and sets the box's Wi-Fi and radar range.

**Architecture:** One new backend route (`attach`) next to `create_space` in `services/installation.py`; `InstallationOut` gains the telemetry status. Frontend: `Installation.jsx` loses its page and becomes the home of the box controls (`Connection`, `Radar`, new `BoxPanel`) and the staff `EnrollDevice`; `Spaces.jsx` gets the two tabs and a « Boîtier » sub-tab; `App.jsx` turns `/admin/install` into a redirect.

**Tech Stack:** FastAPI, SQLAlchemy, pytest + TestClient; React 19 + Vite, in-house router (`router.jsx`), `usePolling`.

**Spec:** `docs/superpowers/specs/2026-12-06-spaces-install-tabs-design.md` (mockup v4: https://claude.ai/artifact/VLDfVwP1oKnXcE26xGnfRt)

## Global Constraints

- Branch `IOT-108-spaces-install-tabs`, PR title starts with `IOT-108`. Commits and code comments in English, no ticket key in comments.
- No migration (none needed; `device.space_id` is already `unique`).
- Errors: services raise `DomainError(status, code)`; body `{"detail": "<CODE>"}`. Reuse codes `DEVICE_NOT_FOUND`, `DEVICE_ALREADY_ASSIGNED`, `SPACE_NOT_FOUND`, `SPACE_HAS_DEVICE` (already in `messages.js`).
- UI (`AGENTS.md`): one frame level per block, concentric radii 14/6/8, 38 px touch targets on phones, a list is one `.card.rows` with `.hl` rows; states: green free, orange awaiting presence, red occupied, grey offline/sealed. Motion only `--t1/--t2/--t3`, `--e-out/--e-trace`.
- Staff never see a space name (they get `code`). FM sees name + grey `code`.
- Copy (exact): tabs « Ajouter un espace », « Modifier et régler »; sub-tabs « Détails », « Boîtier », « Historique »; « Boîtier de cette salle », « Aucun pour l’instant », « Nouvel espace », « Espace existant », « Associer le boîtier », « Boîtier encore associé : à détacher par OptiSpace », « Ouvert à la réservation », « Décochez pour fermer la salle sans la supprimer. », « Enregistrer l’espace », « Contrôle à distance indisponible », « Contrôle à distance non activé : à préparer par OptiSpace », « Pas de boîtier », « Scannez l’étiquette du boîtier ». Photo card: « Moins de saisie », « Commencez par une photo. », « Capacité, équipements et description proposés à partir de la salle. », « Prendre une photo », then the existing Anthropic notice unchanged.
- Employee on an install link: « Cette étiquette sert à l’installation. Pour réserver cette salle, ouvrez Réserver. » + link to `/`.
- Run `make check` before calling the branch done.

## Review Focus

1. `?device=` naming a box of another company or an unknown id: `GET /installations/{id}` answers 404; the page must open « Modifier et régler » with a toast `errorText`, not a blank page or a crash (Task 4 step).
2. Two FMs attaching two boxes to the same space at once: the unique `device.space_id` raises `IntegrityError`; must become 409 `SPACE_HAS_DEVICE`, not 500 (Task 1 test).
3. A space whose box was attached by staff without enrollment: « Boîtier » sub-tab must not call `/installations/{id}` controls blindly; a 404 there shows « Contrôle à distance non activé » (Task 4 step).
4. Phone width (390 px): the Ajouter tab stacks form then box; range sliders keep labels, track and value on one grid row without overflow (Task 2/4 screenshot step).
5. After attach or create, polling data still holds the old lists for up to one tick: the page must select the new space from the response, not from stale `data` (Task 4 step).

---

### Task 1: Backend attach route and telemetry status

**Files:**
- Modify: `backend/app/services/installation.py` (`enroll`, `view`, new `attach`)
- Modify: `backend/app/routers/installation.py` (new route)
- Modify: `backend/app/schemas/installation.py` (`InstallationOut`, new `AttachIn`)
- Test: `backend/app/test_installation.py`

**Interfaces:**
- Produces: `POST /api/v1/installations/{device_id}/attach` body `{"space_id": "<uuid>"}` → 200 `SpaceOut` (FM view). `InstallationOut.telemetry_online: bool` (same rule as `DeviceOut.online`: `now - device.last_seen_at < occupancy.STALE_AFTER`). Enroll returns `installation_path = "/admin/spaces?device=<id>"`.

- [ ] **Step 1: Write the failing tests** (reuse fixture `rig`, constants `ID`, `BASE`)

```python
def test_attach_to_existing_space_keeps_token_and_seal(client, db, rig):
    poll, _ = rig
    space = client.post('/api/v1/spaces', json={'name': 'Atlas', 'type': 'meeting_room', 'capacity': 6}).json()
    r = client.post(BASE + '/attach', json={'space_id': space['id']})
    assert r.status_code == 200 and r.json()['id'] == space['id']
    assert client.get(BASE).json()['space_id'] == space['id']
    assert client.get(BASE).json()['seal'] == 'sealed'
    assert poll().status_code == 200  # token not revoked
    assert client.post(BASE + '/attach', json={'space_id': space['id']}).json()['detail'] == 'DEVICE_ALREADY_ASSIGNED'

def test_attach_refuses_space_with_box_other_company_and_roles(client, db, claims, rig):
    # space already holding another device -> 409 SPACE_HAS_DEVICE
    # space of demo-b (create it with organization demo-b claims) -> 404 SPACE_NOT_FOUND
    # FM of demo-b on this device -> 404 DEVICE_NOT_FOUND
    # employee (groups []) -> 403; staff (project-members) -> 403
    ...

def test_attach_race_on_unique_space_is_409(client, db, rig, monkeypatch):
    # make the pre-check miss (monkeypatch the SPACE_HAS_DEVICE lookup to return None) with a second device
    # already on the space; expect 409 SPACE_HAS_DEVICE, not 500
    ...

def test_installation_reports_telemetry_status_and_new_link(client, claims, rig, frozen_clock):
    assert client.get(BASE).json()['telemetry_online'] is False  # enroll backdates last_seen_at by 30 s
    claims['groups'] = ['project-members']
    r = client.post('/api/v1/staff/device-installations', json={'device_id': ID, 'organization': 'demo-a'})
    assert r.json()['installation_path'] == f'/admin/spaces?device={ID}'
```

Fill the `...` with the listed assertions; a second device is a `Device(id='esp32-00000000000B', space_id=...)` added via `db`.

- [ ] **Step 2: Run them, expect FAIL** (404 on `/attach`, KeyError `telemetry_online`)

Run: `cd backend && .venv/bin/python -m pytest app/test_installation.py -q -k "attach or telemetry"`

- [ ] **Step 3: Implement**
  - `AttachIn(BaseModel): space_id: UUID`.
  - `attach(db, device_id: str, organization: str, space_id: UUID) -> Space`: `device, _ = scoped(...)`; 409 `DEVICE_ALREADY_ASSIGNED` if `device.space_id`; `space = db.get(Space, space_id)`, 404 `SPACE_NOT_FOUND` unless `space.organization == organization`; 409 `SPACE_HAS_DEVICE` if a `Device` has that `space_id`; set `device.space_id`; `db.commit()` inside `try`, `IntegrityError` → `db.rollback()` + 409 `SPACE_HAS_DEVICE`. No `invalidate`, no seal change, no `alerts` call.
  - Route `@router.post("/installations/{device_id}/attach", response_model=SpaceOut)` with `require_fm`, returns `space_out(db, space, clock.now(), fm=True)`.
  - `view`: add `"telemetry_online": clock.now() - device.last_seen_at < occupancy.STALE_AFTER`; schema field `telemetry_online: bool`.
  - `enroll`: new `installation_path`.

- [ ] **Step 4: Run the file, expect PASS**

Run: `cd backend && .venv/bin/python -m pytest app/test_installation.py -q`

- [ ] **Step 5: Commit** `feat: attach a prepared box to an existing space`

### Task 2: Box controls as shared components

**Files:**
- Modify: `frontend/src/pages/admin/Installation.jsx` (remove `Installation` page; export `BoxPanel`; keep `EnrollDevice`)
- Modify: `frontend/src/pages/admin/installation.css`
- Modify: `frontend/src/App.jsx`, `frontend/src/ui/Shell.jsx`

**Interfaces:**
- Consumes: `InstallationOut` with `telemetry_online` (Task 1).
- Produces: `export function BoxPanel({ deviceId, onChanged, pending = false })`: loads `GET /installations/{id}` with `usePolling(…, 3000)`; renders the status line, steps « Wi-Fi → Portée → Desceller », `Connection`, `Radar`, and « Desceller » (`POST /devices/{id}/unseal`, only when `space_id` and `seal === 'sealed'`, label « après enregistrement » when `pending`). 404 → « Contrôle à distance non activé : à préparer par OptiSpace ». `onChanged()` after unseal.

- [ ] **Step 1: Single status.** The status chip uses `deviceState({ online: d.telemetry_online, seal: d.seal, space: d.space_id })` and `DEVICE_STATES` from `messages.js`. Remove « Connecté / À connecter » from `Connection`'s header; when `!d.online || !d.control_ready` the Wi-Fi and radar actions are disabled and show « Contrôle à distance indisponible » (keep the BOOT / `192.168.4.1` first-Wi-Fi instructions under it).
- [ ] **Step 2: Radar sliders.** Replace the two `.field` sliders with one grid: `grid-template-columns: 9rem 1fr 4.5rem` (label, track, right-aligned value); tick row under each track with labels at gates 2, 4, 6, 8 via `distance(gate, gate_cm)`, positioned at `(gate - 2) / 6` of the thumb travel (`calc(var(--thumb)/2 + (100% - var(--thumb)) * p)`, `--thumb: 18px`). Labels « Mouvement », « Immobile ». Hide the 4 and 6 ticks under 480 px.
- [ ] **Step 3: Delete** the `Installation` export, its summary aside and the CSS rules only it used (`installation-layout`, `installation-summary`).
- [ ] **Step 4: Routing** (so the build compiles without the page). `FM_ROUTES['/admin/install']` → a 3-line `InstallRedirect` that `navigate('/admin/spaces' + location.search, { replace: true })`. In `App`, before choosing the page: path `/admin/install` or `/admin/spaces` with `?device=` → staff: `navigate('/devices?id=' + device, { replace: true })`; employee: render the install message (Global Constraints copy) inside `Shell`. Remove `['/admin/install', 'Installer une salle', ICONS.nfc]` from `FM_NAV` in `ui/Shell.jsx`.
- [ ] **Step 5: Build** `cd frontend && npm run build` — expect success. Commit `refactor: box controls as a reusable panel with one status`

### Task 3: SpaceForm copy and layout

**Files:**
- Modify: `frontend/src/pages/admin/Spaces.jsx` (`SpaceForm`)
- Modify: `frontend/src/styles/app.css` (photo card, type buttons) if inline styles get long

**Interfaces:**
- Produces: `SpaceForm` keeps its props; new optional `submitLabel` (default « Enregistrer »).

- [ ] **Step 1: Photo card** replaces the « Remplir depuis une photo » button block: inline SVG room illustration (app palette `#1E56D6`, `#C2D5FA`, `#0E1726`, ≤ 64 px tall), the copy of Global Constraints, button « Prendre une photo » triggering the existing `fileRef`, Anthropic notice unchanged under it. One frame: the card is a tinted block inside the form (no border).
- [ ] **Step 2: Type** becomes two full-width `aria-pressed` buttons with title + one line: « Salle de réunion » / « Plusieurs personnes, durée par défaut {fmtDuration(dMin)} à {fmtDuration(dMax)} » (meeting keys), « Bulle individuelle » / « Une personne, appels et travail au calme ».
- [ ] **Step 3: Status** label « Statut » → « Ouvert à la réservation », switch `aria-label` same text, hint « Décochez pour fermer la salle sans la supprimer. » always shown; keep the existing out-of-service note when unchecked.
- [ ] **Step 4:** remove empty vertical gap the embedded form leaves (no fixed `min-height`); no « Essayer un exemple ».
- [ ] **Step 5: Build** `cd frontend && npm run build`, then commit `feat: clearer space form (photo card, type, booking switch)`.

### Task 4: Spaces page tabs, attach flow, routing

**Files:**
- Modify: `frontend/src/pages/admin/Spaces.jsx` (`Spaces`)

**Interfaces:**
- Consumes: `BoxPanel` (Task 2), `SpaceForm` `submitLabel` (Task 3), `/attach` and `GET /installations` (Task 1).

- [ ] **Step 1: Load** adds `api.get('/installations')` to `load`. `free = installations.filter(i => !i.space_id)`.
- [ ] **Step 2: Tab state from the URL.** `tab = query.get('tab') ?? (deviceIsFree || !spaces.length ? 'add' : 'edit')`, where `?device=` is looked up in `installations`; unknown id → toast `errorText({code: 'DEVICE_NOT_FOUND'})` once, tab `edit`. `?device=` of a box in a space → `edit`, `selId = space_id`, sub-tab `box`. Tab buttons `navigate('/admin/spaces?tab=…', { replace: true })`. Header button « Ajouter un espace » opens the tab (drawer only for « Modifier »).
- [ ] **Step 3: Ajouter tab** two columns (`.cols`, stacked under 960 px): left = mode switch (`Seg`, shown when a box is picked) + `SpaceForm embedded submitLabel="Enregistrer l’espace" saveRequest={box ? b => api.post(`/installations/${box}/space`, b) : undefined}` or the existing-space list (`.card.rows`, `.hl` per space, box-less ones are radio rows, others `aria-disabled` grey with « Boîtier encore associé : à détacher par OptiSpace ») + « Associer le boîtier ». Right = « Boîtier de cette salle » `<select>` (free boxes + « Aucun pour l’instant », preselected from `?device=`) and `<BoxPanel deviceId={box} pending />` when a box is picked.
- [ ] **Step 4: After save/attach** use the response body: `setSelId(saved.id)`, `setType(saved.type)`, sub-tab `box`, `navigate('/admin/spaces?tab=edit&id=' + saved.id, { replace: true })`, `refresh()`.
- [ ] **Step 5: Modifier tab** = the current list + detail; sub-tabs « Détails », « Boîtier », « Historique ». Boîtier: `deviceOf[cur.id] ? <BoxPanel deviceId=… onChanged={refresh} /> : ` « Pas de boîtier » + free-box `<select>` + « Associer » (same attach call) + muted « Scannez l’étiquette du boîtier ». Remove the « Voir les boîtiers » `ConfirmDialog`; `pairButton` opens sub-tab `box` of that space.
- [ ] **Step 6: Manual check** on the demo stack (backend :8091 persona fm-a, Vite :3011): scan link of the free box → Ajouter tab with box preselected; create → lands on Modifier/Boîtier; attach to a box-less space; greyed space with box; phone 390 px screenshots of both tabs. Personas employee and staff on `/admin/install?device=…`.
- [ ] **Step 7: Build and commit** `feat: create and tune spaces in one page`.

### Task 5: Docs and check

**Files:**
- Modify: `README.md` (section IOT-104: FM flow, link `/admin/spaces?device=<id>`, attach rule, no direct replacement)
- Modify: `AGENTS.md` (gotcha « NFC installation flow » link path if mentioned)
- Other repo: `3-Istor/iot-doc` `software/specification_application.md` — PR branch `IOT-108-spaces-install-tabs`, linked from the optispace PR.

- [ ] **Step 1:** edit the docs (dense, no reasoning, short).
- [ ] **Step 2:** `make check` — expect backend tests pass and frontend build OK; paste output in the PR.
- [ ] **Step 3: Commit** `docs: single spaces page and box attach rule`, push, open PR `IOT-108: Salles et bulles, création et réglage dans une seule page`, comment IOT-108 with the PR link.
