# Platform console (IOT-105) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give OptiSpace staff a console (overview charts, company page, FM contact page) and stop sending them company room names.

**Architecture:** Two new tables (`company`, `subscription`) and `app_user.last_seen_at` (migration 0010). One service `app/services/platform.py` computes everything at read time; one router `app/routers/platform.py` under `/api/v1/platform`, all `require_staff`. Frontend: new pages under `frontend/src/pages/staff/`, charts in plain SVG/HTML, no dependency.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, pytest; React 19 + Vite, no chart library.

**Spec:** `docs/superpowers/specs/2026-12-06-platform-console-design.md` (read it; its "Décisions de détail" section is binding). Validated mockup: https://claude.ai/artifact/2Fa9jgWHAsd9gvvLhWvSBs (layout, copy, colours).

## Global Constraints

- Room code: `"S-" + space.id.hex[:6].upper()`, computed, never stored.
- No `Space.name` and no reservation booker name in any response a staff account can get (`/staff/*`, `/platform/*`, `/devices*` as staff).
- Migration `revision = "0010"`, `down_revision = "0009"`, file `backend/migrations/versions/20261206_0010_platform_console.py`; works with the previous release's code (new tables, nullable column).
- Defaults: plan `"Standard"`, `room_price_cents = 3900`, `one_off_cents = 0`, `price_locked_until = 2028-12-31`.
- Amounts in cents in the API; displayed `"1 234 €"` (fr-FR, HT).
- Risk thresholds (constants in `platform.py`): bookings window 28 days, drop ≥ 30 %, previous window ≥ 20 bookings; device silent > 24 h; FM unseen > 14 days, only for companies whose row is older than 14 days. Levels `ok` (0 signal), `watch` (1), `risk` (≥ 2).
- "Now" only from `app.clock.now()`; months and days in Europe/Paris (`app.services.notifications.PARIS`).
- Errors: services raise `DomainError(status, code)`; codes `COMPANY_NOT_FOUND` (404), `COMPANY_REQUIRED` (409), `OVERLAPPING_SUBSCRIPTION` (409), `NOT_LAST_SUBSCRIPTION` (409).
- UI rules of `AGENTS.md`: one frame level, concentric radii 14/6/8, `.card.rows` lists, grey for offline. Series colours in fixed order `#257de0 #f47230 #00b894 #f2a600 #ee7fac`, a sixth+ client folds into « Autres » `#8A94A3`; device states `#1E56D6` en service, `#8A94A3` hors ligne, `#D5DCE6` scellés. Every chart has a legend or direct labels, and a `title` tooltip per mark.
- Code comments in English, one or two lines, no ticket key.

## Review Focus

1. A staff account that also belongs to a company, in company view (`X-OptiSpace-View: company`): `/platform/*` must answer 403, company screens keep room names. → Task 4 test.
2. A company alias present only in `app_user` (no space, no fiche): listed « à compléter » with MRR 0, its page opens, contacts list works. → Task 4 test.
3. Adding a subscription that starts on or before the last line's `starts_on`: 409, nothing written. → Task 3 test.
4. A month where one line ends and the next starts: counted once (line active on the month's last day). → Task 3 test.
5. Deleting the only line: allowed, company back to MRR 0, no crash on empty history. → Task 3 test.

---

### Task 1: Room codes and staff masking

**Files:**
- Modify: `backend/app/models/space.py` (add property `code`)
- Modify: `backend/app/schemas/devices.py` (`SpaceRef`: `code: str`, `name: str | None`)
- Modify: `backend/app/schemas/spaces.py` (`StaffSpaceOut`: replace `name` by `code`; `SpaceOut`: add `code: str`)
- Modify: `backend/app/routers/devices.py` (`_out` gets `staff: bool`), `backend/app/routers/staff.py` (order by organization then id), `backend/app/routers/spaces.py` (fill `code` wherever `SpaceOut` is built; start from `services/booking.save_space`, not the removed `_save`)
- Modify: `frontend/src/pages/admin/Devices.jsx` (staff: label and sort by `code`), `frontend/src/pages/admin/Spaces.jsx` (FM: code shown muted next to the name)
- Test: `backend/app/test_devices.py`, `backend/app/test_spaces.py`

**Interfaces:**
- Produces: `Space.code -> str`; `SpaceRef{id, code, name|None, organization}`; `_out(db, device, now, staff: bool)`.
- Produces: `NAME = "Atlas Confidentiel"` style leak test helper `assert_no_space_name(response_json, name)` in `backend/app/testkit.py` (`json.dumps` then `name not in`), reused by Task 4.

- [ ] **Step 1: Write the failing tests**

`test_devices.py::test_staff_never_gets_space_names`: `make_space(db, name="Atlas Confidentiel")`, act as staff (`claims.update(groups=["project-admins"], organization=[])`), call `GET /api/v1/staff/spaces`, `GET /api/v1/devices`, `PATCH /api/v1/devices/{id}` (body `{"space_id": <same id>}`); each response passes `assert_no_space_name`, and `GET /devices` item has `space.code == "S-" + space.id.hex[:6].upper()` and `space.name is None`.
`test_devices.py::test_fm_still_gets_space_names`: as FM of `demo-a`, `GET /devices` item has `space.name == "Atlas Confidentiel"` and the same `code`.
`test_spaces.py::test_space_out_has_code`: FM `GET /api/v1/spaces` items carry `code`.

- [ ] **Step 2: Run** `cd backend && .venv/bin/python -m pytest app/test_devices.py app/test_spaces.py -q` → the three new tests FAIL.
- [ ] **Step 3: Implement** as listed in Files. `staff = user.organization is None` in device handlers.
- [ ] **Step 4: Frontend.** Staff `SpaceSelect` sorts by `code` and shows `code · type · étage`; every `space.name` read in `Devices.jsx` falls back to `space.code` (`space.name ?? space.code`). FM Spaces list shows the code after the name in `.muted`.
- [ ] **Step 5: Run** `make check` → all green.
- [ ] **Step 6: Commit** `feat: room codes for staff, no room names in staff responses`.

### Task 2: Migration 0010, models, last seen

**Files:**
- Create: `backend/app/models/company.py` (`Company`, `Subscription`), `backend/migrations/versions/20261206_0010_platform_console.py`
- Modify: `backend/app/models/__init__.py` (import and `__all__`), `backend/app/models/app_user.py` (`last_seen_at: Mapped[datetime | None]`), `backend/app/security.py` (`get_app_user`)
- Test: `backend/app/test_tenancy.py`, existing `backend/app/test_migrations.py`

**Interfaces:**
- Produces: `Company(organization: str PK, name: str, signed_on: date, renewal_on: date | None, price_locked_until: date = 2028-12-31, created_at: datetime = clock.now())`.
- Produces: `Subscription(id: UUID PK, organization: str FK company.organization, plan: str = "Standard", rooms: int, room_price_cents: int = 3900, one_off_cents: int = 0, starts_on: date, ends_on: date | None)`, index on `organization`.
- Produces: `AppUser.last_seen_at`, set by `get_app_user` when `None` or its Paris date differs from `clock.now()`'s Paris date (also in the `IntegrityError` branch); the early return happens only when the four synced fields match AND the date is today.

- [ ] **Step 1: Write the failing test** `test_tenancy.py::test_last_seen_written_once_a_day`: first `GET /me` sets `last_seen_at == frozen_clock.now`; move clock +1 h, `GET /me` leaves it unchanged; move clock +1 day, it equals the new now.
- [ ] **Step 2: Run** `pytest app/test_tenancy.py -q` → FAIL.
- [ ] **Step 3: Implement** models, migration (`op.create_table` x2, `op.add_column("app_user", sa.Column("last_seen_at", sa.DateTime(timezone=True)))`, downgrade drops them), `get_app_user` change.
- [ ] **Step 4: Run** `pytest app/test_tenancy.py app/test_migrations.py -q` → PASS (migrations match the models).
- [ ] **Step 5: Commit** `feat: company and subscription tables, user last seen`.

### Task 3: Contract logic (TDD)

**Files:**
- Create: `backend/app/services/platform.py`
- Test: `backend/app/test_platform.py`

**Interfaces:**
- Produces, in `platform.py`:
  - `months(today: date, n: int = 12) -> list[str]` — `"YYYY-MM"`, oldest first, ending with `today`'s month.
  - `mrr_cents(lines: list[Subscription], month: str, today: date) -> int` — sum of `rooms * room_price_cents` of lines active on the month's last day, or on `today` for `today`'s month.
  - `revenue_cents(lines, today) -> int` — Σ `mrr_cents` from the month of the earliest `starts_on` to `today`'s month inclusive, plus Σ `one_off_cents` of lines with `starts_on <= today`; 0 with no line.
  - `add_subscription(db, organization: str, body: SubscriptionIn) -> Subscription` — `COMPANY_REQUIRED` without a `Company` row; `OVERLAPPING_SUBSCRIPTION` when `body.starts_on <=` the latest line's `starts_on`; closes the open line at `starts_on - 1 day`. Does not commit.
  - `delete_subscription(db, organization: str, subscription_id: UUID) -> None` — `NOT_LAST_SUBSCRIPTION` unless it is the latest by `starts_on`; reopens the previous line (`ends_on = None`) when its `ends_on == deleted.starts_on - 1 day`. Does not commit.
- Consumes: `SubscriptionIn` from Task 4's schemas — define it here in `backend/app/schemas/platform.py`: `plan: str = "Standard"` (1–40 chars), `rooms: int = Field(ge=1)`, `room_price_cents: int = Field(3900, ge=0)`, `one_off_cents: int = Field(0, ge=0)`, `starts_on: date`, `extra="forbid"`.

- [ ] **Step 1: Write the failing tests** in `test_platform.py` (unit, using `db` and plain `Subscription` objects):
  - `test_months_ends_with_current`: `months(date(2026, 11, 2))[0] == "2025-12"`, `[-1] == "2026-11"`, length 12.
  - `test_mrr_counts_line_active_on_last_day`: line A 16 rooms from 2027-01-15 ending 2027-05-31, line B 24 rooms from 2027-06-01 open; `mrr_cents(lines, "2027-05", today=2027-12-10) == 16 * 3900`; `"2027-06" == 24 * 3900`; `"2026-12" == 0`.
  - `test_revenue_includes_current_month_and_one_offs`: same lines, `one_off_cents` 304000 and 152000, `today=2027-12-10` → `5 * 16 * 3900 + 7 * 24 * 3900 + 456000`.
  - `test_add_closes_open_line` (needs a `Company` row): after adding B, A's `ends_on == date(2027, 5, 31)`.
  - `test_add_overlapping_refused`: adding a line starting `2027-01-15` again raises `DomainError` with code `OVERLAPPING_SUBSCRIPTION`; table unchanged.
  - `test_add_without_company_refused`: code `COMPANY_REQUIRED`.
  - `test_delete_last_reopens_previous` and `test_delete_not_last_refused` (`NOT_LAST_SUBSCRIPTION`).
  - `test_delete_only_line`: company then has no line; `revenue_cents([], today) == 0`.
- [ ] **Step 2: Run** `pytest app/test_platform.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement** the five functions.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: subscription periods, MRR and revenue rules`.

### Task 4: Usage, risk and the platform API

**Files:**
- Modify: `backend/app/services/platform.py`, `backend/app/schemas/platform.py`
- Create: `backend/app/routers/platform.py`
- Modify: `backend/app/main.py` (register router)
- Test: `backend/app/test_platform.py`

**Interfaces:**
- Consumes: Task 3 functions, `Space.code`, `assert_no_space_name`, `occupancy.STALE_AFTER`, `Presence.PRESENT`.
- Produces (JSON shapes Tasks 5–6 rely on; `CompanyRow`):
  ```
  CompanyRow = {organization, name (alias when no fiche), complete: bool, plan: str|null, rooms: int,
    mrr_cents: int, mrr_by_month: int[12], revenue_cents: int, signed_on, renewal_on, price_locked_until (date|null),
    devices: {in_service, offline, sealed, occupied_now}, freed_min_30d: int,
    risk: {level: "ok"|"watch"|"risk", reasons: str[]}}
  GET  /api/v1/platform/overview -> {months: str[12], totals: {mrr_cents, clients, devices_in_service, devices_total,
        occupied_now, freed_min_30d}, companies: CompanyRow[] (revenue desc),
        deadlines: [{organization, name, kind: "renewal"|"price_lock"|"subscription_end", on: date}] (next 12 months, by date)}
  GET  /api/v1/platform/companies/{organization} -> CompanyRow + {subscriptions: [{id, plan, rooms, room_price_cents,
        one_off_cents, starts_on, ends_on}], bookings_by_week: [{week_start: date, count}] (12, oldest first, Monday Paris),
        spaces: [{code, type, floor, state: "in_service"|"offline"|"sealed"|"no_device", last_seen_at}] (by code)}
  PUT  /api/v1/platform/companies/{organization}  CompanyIn{name 1-100, signed_on, renewal_on?, price_locked_until=2028-12-31} -> detail
  POST /api/v1/platform/companies/{organization}/subscriptions  SubscriptionIn -> 201 detail
  DELETE /api/v1/platform/companies/{organization}/subscriptions/{id} -> detail
  GET  /api/v1/platform/companies/{organization}/contacts -> [{name, email, phone, last_seen_at}] (FMs of that alias)
  ```
- `organization` path param: `pattern=r"^[a-zA-Z0-9_-]+$"`, max 100. Unknown alias (no space, user or fiche) → 404 `COMPANY_NOT_FOUND`, except `PUT` which creates.
- Companies listed: union of `Space.organization`, non-null `AppUser.organization`, `Company.organization`.
- Device states: in_service = unsealed and `now - last_seen_at < STALE_AFTER`; offline = unsealed and stale; sealed = `SEALED`; occupied_now = `SpaceStatus.occupancy == PRESENT` and `now - last_observation_at < STALE_AFTER`.
- freed_min_30d = Σ minutes of `end_at - released_at` for reservations with `released_at` in `[now - 30 days, now)`.
- bookings: reservations with `cancelled_at is None`, counted by `start_at`.
- Risk reasons (French copy, exact): `f"Réservations −{pct} % sur 4 semaines"`, `f"{n} boîtier{'s' if n > 1 else ''} hors ligne depuis plus de 24 h"`, `"Aucun FM connecté depuis plus de 14 jours"`.

- [ ] **Step 1: Write the failing API tests** in `test_platform.py` (staff via `claims.update(groups=["project-admins"], organization=[])`):
  - `test_platform_is_staff_only`: employee and FM get 403 on `/platform/overview`; a staff account with `organization=["demo-a"]` sending `X-OptiSpace-View: company` gets 403.
  - `test_overview_lists_every_alias`: an `AppUser` of `ghost-co` only → row with `complete is False`, `mrr_cents == 0`, `name == "ghost-co"`; its page and contacts answer 200.
  - `test_put_then_subscriptions_flow`: `PUT` creates, `POST` adds two lines (201), overview row `mrr_cents == rooms * 3900` of the open line, `DELETE` of the first → 409 `NOT_LAST_SUBSCRIPTION`.
  - `test_device_states_and_occupied`: one unsealed fresh, one unsealed stale, one sealed → `{in_service: 1, offline: 1, sealed: 1}`; observe PRESENT on the fresh one → `occupied_now == 1`.
  - `test_risk_levels`: 20 bookings in days −56…−29, 10 in the last 28 days and one device silent for 25 h → level `"risk"` with both reasons; company row created 15 days ago with no FM seen adds the FM reason; a row created yesterday does not.
  - `test_freed_minutes`: a reservation 10:00–11:00 released at 10:15 → `freed_min_30d == 45`.
  - `test_contacts_are_fms_only`: an employee and an FM of `demo-a`; contacts has the FM only, with `email` and `phone`.
  - `test_platform_never_returns_space_names`: `make_space(name="Atlas Confidentiel")`; overview, detail and contacts pass `assert_no_space_name`.
- [ ] **Step 2: Run** `pytest app/test_platform.py -q` → new tests FAIL.
- [ ] **Step 3: Implement** `overview(db, now) -> dict`, `company_detail(db, organization, now) -> dict`, `upsert_company(db, organization, body) -> Company`, `contacts(db, organization) -> list[dict]` in the service; thin handlers in the router that commit after writes. Query per table once and group in Python (`ponytail: in-memory grouping, move to SQL aggregates if client count grows past a few hundred`).
- [ ] **Step 4: Run** `make check` → all green.
- [ ] **Step 5: Commit** `feat: platform overview, company and contacts API`.

### Task 5: Overview screen and charts

**Files:**
- Create: `frontend/src/pages/staff/series.js` (pure helpers), `frontend/src/pages/staff/series.test.js`, `frontend/src/pages/staff/charts.jsx`, `frontend/src/pages/staff/Overview.jsx`, `frontend/src/pages/staff/staff.css`
- Modify: `frontend/src/App.jsx` (`STAFF_ROUTES`), `frontend/src/ui/Shell.jsx` (`STAFF_NAV`), `frontend/package.json` (`"test": "node src/time.test.js && node src/pages/staff/series.test.js"`), `Makefile` (`check` also runs `cd frontend && npm test`)

**Interfaces:**
- Consumes: `GET /platform/overview` shape (Task 4).
- Produces in `series.js`: `eur(cents) -> string` (`"1 234 €"`, `Intl.NumberFormat('fr-FR', {maximumFractionDigits: 0})`), `hours(min) -> string` (`"148 h"`), `colorOf(companies) -> Map<organization, {color, label}>` (aliases sorted ascending get the five colours in order; the rest map to `{color: '#8A94A3', label: 'Autres'}`), `foldMonthly(companies, colorMap) -> [{key, label, color, values: int[12]}]` (Autres summed).
- Produces in `charts.jsx`: `StackedColumns({labels, series, format})`, `HBars({items: [{key, label, value, color, href?}], format})`, `StackedBar({segments: [{value, color, label}], total})`, `Legend({items})`, `Timeline({rows, todayIndex})` — SVG or flex divs, each mark with `title`.
- Routes: `STAFF_ROUTES = { '/': Overview, '/clients': Clients, '/clients/contact': Contact, '/devices': Devices, '/install': EnrollDevice }` (Clients and Contact from Task 6; add them in Task 6). `STAFF_NAV = [['Pilotage', [['/', "Vue d'ensemble", ICONS.dashboard], ['/clients', 'Clients', ICONS.spaces]]], ['Installation', [['/devices', 'Boîtiers', ICONS.device], ['/install', 'Préparer un boîtier NFC', ICONS.nfc]]]]`. Any staff link or `navigate('/')` meant for Boîtiers moves to `/devices`.

- [ ] **Step 1: Write the failing test** `series.test.js` (node `assert`): `eur(241800) === '2 418 €'` (narrow no-break space as produced by `Intl`, compare after `.replace(/\s/g, ' ')`); `colorOf` on 7 aliases gives the five colours to the first five sorted aliases and « Autres » to the last two; `foldMonthly` sums the two « Autres » series.
- [ ] **Step 2: Run** `cd frontend && npm test` → FAIL.
- [ ] **Step 3: Implement** `series.js`, then `charts.jsx`, then `Overview.jsx` laid out as the mockup's « Vue d'ensemble »: four tiles (MRR with change vs previous month, clients with watch/risk counts, devices in service / total with occupied now, freed hours 30 d), MRR stacked columns + revenue ranking, devices per client + freed hours per client, clients to watch + timeline (signed_on → today solid, dashed to renewal, diamond at renewal, red line at `price_locked_until`), all-clients table (rows link to `/clients?org=<encodeURIComponent(alias)>`). Status « Installation en cours » when `in_service == 0 && sealed > 0`; « À compléter » when `!complete`.
- [ ] **Step 4: Run** `cd frontend && npm test && npm run build` → PASS.
- [ ] **Step 5: Commit** `feat: staff overview with charts`.

### Task 6: Clients list, company page, contact page

**Files:**
- Create: `frontend/src/pages/staff/Clients.jsx` (list when no `org` query, company page when `org` is set), `frontend/src/pages/staff/Contact.jsx`
- Modify: `frontend/src/App.jsx` (add both routes), `frontend/src/messages.js` (French messages for the four new error codes)

**Interfaces:**
- Consumes: Task 4 endpoints, Task 5 `series.js` and `charts.jsx`.
- Company page, as the mockup's « Fiche entreprise »: header (name, risk badge with icon + label, `Formule · N salles · X € HT par salle et par mois`), « Contact FM » link to `/clients/contact?org=…`, « Modifier la fiche » opens an inline form (`PUT`); contract strip (client depuis, renouvellement with days left, tarif garanti jusqu'au, identifiant); four tiles; client MRR line (12 months); bookings per week columns; Parc list (`.card.rows`, code in monospace, type · étage, state dot: blue en service, grey hors ligne, light grey scellé, « Sans boîtier »); subscription periods table with « Supprimer » on the last row only and the add form (start date, rooms, price €, one-off €; converted to cents). A company without fiche shows the fiche form first.
- Contact page, as the mockup's « Contact »: one `.card.rows` row per FM (initials, name, e-mail · phone or « Téléphone non renseigné », « Vu aujourd'hui » / « Vu il y a N jours » / « Jamais connecté »), buttons `mailto:` and `tel:` (the latter only with a phone). Empty state: « Aucun FM n'est encore connecté pour cette entreprise. »

- [ ] **Step 1: Implement** `Clients.jsx` and `Contact.jsx`, wire the routes.
- [ ] **Step 2: Run** `cd frontend && npm test && npm run build` → PASS.
- [ ] **Step 3: Check in the browser** with `make dev-as who=staff` (seed one company through the API docs): overview, a company page, add and delete a period, contact page. Note what was seen.
- [ ] **Step 4: Commit** `feat: staff company and contact pages`.

### Task 7: Docs

**Files:**
- Modify: `AGENTS.md` (first line: staff now have a console; Conventions: `require_staff` also guards `/platform/*`, staff never get room names, use `Space.code`), `README.md` only if it lists routes.
- Other repo: `3-Istor/iot-doc` `software/specification_application.md`, a short « Console plateforme » section (roles, screens, rules on room codes and risk), in its own PR linked to the optispace PR.

- [ ] **Step 1: Edit** AGENTS.md (dense, two or three lines).
- [ ] **Step 2: Run** `make check` → green, show output.
- [ ] **Step 3: Commit** `docs: platform console in AGENTS.md`.
