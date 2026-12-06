# Salles et bulles: one page to create, install and tune spaces

Validated mockup (v4, 21 choices checked by Hugo): https://claude.ai/artifact/VLDfVwP1oKnXcE26xGnfRt

## Why

PR #66 (IOT-104) added a second FM page, « Installer une salle », that duplicates
space creation already in « Salles et bulles ». A facility manager now crosses
three pages (Installer une salle, Salles et bulles, Boîtiers) to bring one room
online. Hugo wants one place: create a space, or tune an existing one, as two
tabs of the same page, with the box (Wi-Fi, radar range, unseal) handled in it.

## Goals

- « Salles et bulles » has two tabs: **Ajouter un espace** and **Modifier et régler**.
- « Installer une salle » leaves the FM menu and `/admin/install` disappears.
- A box's NFC link opens the right tab by itself.
- An FM can attach a box prepared for their company to a **new** space or to an
  **existing space that has no box**.
- Wi-Fi and radar range can be set while adding a space, before saving.

## Non-goals

- Direct replacement. A space that still has a box cannot receive another one;
  staff detach the old box first (Boîtiers, staff, as today). The FM cannot detach.
- Staff console pages, `STAFF_NAV`, space codes: IOT-105 (other session) owns them.
- Firmware, the device-control protocol and the commands API of #66: unchanged.

## Anti-goals

- Two "online" signals shown side by side that contradict each other (seen in
  the demo: Atlas « Hors ligne » in Salles et bulles, « Connecté » on the
  installation page).
- Breaking NFC tags already written with `/admin/install?device=…`.
- Showing a space name to staff (IOT-105 rule: code `S-XXXXXX`, type, floor).

## Constraints

- Builds on IOT-105 (PR #69: space `code`, FM sees name + grey code, staff menu). Start from
  `main` after #69 merges; no migration here (#69 owns 0010). Tell the IOT-105 session before touching
  `App.jsx` / `Shell.jsx` if its menu change is not merged yet.
- UI rules of `AGENTS.md`: one frame level per block, concentric corners,
  38 px touch targets, three state colours + grey for offline or sealed.
- Access control in the backend; every new endpoint gets a test.

## Approaches

1. **Restructure the existing Spaces page and reuse #66 components** (picked).
   `Spaces.jsx` gets the two tabs; `Connection` and `Radar` from
   `Installation.jsx` move into a shared module used by both tabs. One backend
   route added (attach). Smallest change, one page to maintain.
2. Keep `Installation.jsx` as the "Ajouter" tab body and the old page as
   "Modifier". Less code moved, but two forms and two lists stay duplicated:
   the problem Hugo raised.
3. A wizard (step pages per action). Matches the phone screens best, but
   rebuilds what the tabs already do and splits desktop from phone.

## Design

### Routing and default tab

- `/admin/spaces` (FM). Query: `?tab=add|edit`, `?id=<space>` (existing),
  `?device=<id>`.
- `/admin/install?device=X` redirects to `/admin/spaces?device=X`.
- Default tab: **Modifier et régler**. **Ajouter un espace** when `?device=` names
  a box with no space, or when the company has no space yet.
- `?device=` of a box already in a space: Modifier et régler, that space
  selected, sub-tab Boîtier.
- Employee opening `/admin/spaces?device=…` or `/admin/install?device=…`: a
  message page instead of the 403 page: « Cette étiquette sert à l'installation.
  Pour réserver cette salle, ouvrez Réserver. » with a link to `/`.
- Backend `enroll` returns `installation_path = /admin/spaces?device=<id>`.

### Tab « Ajouter un espace »

Two columns on desktop (form left, box right); stacked on phone, box under the form.

- **Box picker** (right column head): « Boîtier de cette salle », select of the
  company's prepared boxes with no space (`GET /installations`, `space_id` null)
  plus « Aucun pour l'instant ». Preselected from `?device=`.
- **Mode switch** shown when a box is selected: « Nouvel espace » / « Espace existant ».
- **Nouvel espace**: the existing `SpaceForm`, embedded, with:
  - photo card: room illustration, « Moins de saisie », « Commencez par une
    photo. », « Capacité, équipements et description proposés à partir de la
    salle. », button « Prendre une photo », and the Anthropic notice under it.
    No « Essayer un exemple ».
  - Type as two full-width buttons with one explanatory line each:
    Salle de réunion (« Plusieurs personnes, durée par défaut … »),
    Bulle individuelle (« Une personne, appels et travail au calme »).
  - `is_active` labelled « Ouvert à la réservation », hint « Décochez pour fermer
    la salle sans la supprimer. »
  - Save: `POST /installations/{id}/space` with a box, `POST /spaces` without.
    Button « Enregistrer l'espace ».
- **Espace existant**: list of the company's spaces. Spaces with no box are
  selectable; spaces with a box are shown greyed, not selectable, « Boîtier encore
  associé : à détacher par OptiSpace ». Button « Associer le boîtier » calls the
  new attach route.
- **Box column** (when a box is selected): steps Wi-Fi → Portée → Desceller
  (« après enregistrement »), the Wi-Fi section and the radar section, usable
  before saving (the #66 commands API only needs the installation).
- After save or attach: switch to Modifier et régler, that space selected,
  sub-tab Boîtier.

### Tab « Modifier et régler »

- The current list, with the Salles de réunion / Bulles individuelles filter and
  search moved inside the tab. Name + grey code (IOT-105).
- Detail panel sub-tabs: **Détails** (current), **Boîtier** (new), **Historique** (current).
  « Modifier » still opens the existing drawer.
- **Boîtier** sub-tab:
  - with a box: steps (Wi-Fi, Portée, Desceller or Actif), « Desceller » (existing
    `POST /devices/{id}/unseal`) while sealed, Wi-Fi section, radar section.
  - without a box: « Pas de boîtier », select of free prepared boxes +
    « Associer » (same attach route), or « Scannez l'étiquette du boîtier ».
- The list's « Associer un boîtier » dialog (points to Boîtiers today) opens this
  sub-tab instead.

### One connection status

The status shown for a box is the Boîtiers state (telemetry `last_seen_at`), as
everywhere else. Remote control availability (`InstallationOut.online`) only
enables or disables the Wi-Fi and radar actions; when it is down they show
« Contrôle à distance indisponible » instead of a second status.

### Radar range control

Sector drawing above two sliders (Mouvement, Immobile) on one grid: label
column, track, right-aligned value. Tick labels under the track at gates 2, 4,
6, 8, converted with the snapshot's `gate_cm`, positioned on the thumb travel.
Same component in both tabs. Read/apply flow, confirmation and errors as in #66.

### Backend

- `POST /api/v1/installations/{device_id}/attach` body `{space_id}`, `require_fm`.
  In `services/installation.py`: lock the device (`scoped`, same company),
  409 `DEVICE_ALREADY_ASSIGNED` if it has a space, 404 `SPACE_NOT_FOUND` if the
  space is not in the FM's company, 409 `SPACE_HAS_DEVICE` if the space has a
  box. Sets `device.space_id`, keeps the device sealed, does **not** call
  `invalidate` (the new box keeps its token), commits. Returns `SpaceOut` like
  `create_space`.
- `enroll`: new `installation_path`.
- Tests: tenant isolation (other company 404), employee 403, staff 403,
  assigned device 409, space with box 409, success keeps token (poll still 200)
  and seal.

### Removed

`Installation` page and FM nav entry « Installer une salle »; its `EnrollDevice`
staff form stays (staff `/install`, IOT-105 menu). `installation.css` rules
reused by the moved components stay, the rest goes.

### Docs

README section IOT-104 (FM flow, link path, attach rule), `AGENTS.md` gotcha
link path, and `3-Istor/iot-doc` `software/specification_application.md`
(FM installation flow, attach rule, no direct replacement).

## Calls made after the builder check (not asked to Hugo)

- The doc is authoritative; the mockup is the visual reference.
- Data for the Boîtier sub-tab: status and seal from `GET /devices` (FM sees the
  boxes of its spaces), control from `GET /installations/{id}`.
- A box in a space with no installation row or no `credential_hash` (attached by
  staff, never prepared): status and Desceller only, plus « Contrôle à distance
  non activé : à préparer par OptiSpace ».
- `SPACE_HAS_DEVICE` counts any `Device.space_id`, prepared or not: « la salle
  n'a plus de boîtier » means no box at all.
- Attach does not call `alerts.on_space_available`: the box stays sealed, so the
  space's availability does not change.
- `InstallationOut` gains `telemetry_online` (same rule as `DeviceOut.online`) so the picker and the box
  column show the single status without joining `GET /devices`, which an FM
  cannot use for a box with no space.
- No guard on commands sent to a prepared box left unattached: they expire
  after 120 s and the box stays in the company's picker.
- Staff opening an NFC link (`/admin/spaces?device=` or `/admin/install?device=`):
  client redirect to `/devices?id=<device>` (IOT-105 staff route).
- Redirects are client-side (router), keeping `?device=`.
- Start after IOT-105 task 1 is merged on `main`; rebase on its menu change if
  it lands meanwhile.
- No new frontend tests (CI checks the build); backend tests as listed.

## Left to the builder

- File split of the shared box components and of the tabs.
- Phone layout details beyond stacking (sticky primary action is welcome).
- Copy of empty and error states, in the tone of `messages.js`.
- The photo card illustration (inline SVG, app palette).
