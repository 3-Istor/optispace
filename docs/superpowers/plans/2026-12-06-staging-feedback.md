# Staging feedback of 2026-12-06: implementation plan

Spec: Hugo's validated proposals in artifact https://claude.ai/artifact/SWDYuT2yNjeU882BtJQweC, plus his
correction: personal busy blocks carry **no text** ("Mon agenda" only in the legend). No ticket (Hugo's call).

## Global constraints

- Read `AGENTS.md` first: layers, `DomainError`, `app.clock.now()`, UI rules (one frame level, concentric radii,
  three state colours green/orange/red + grey offline, motion tokens `--t1/--t2/--t3`, no animation library).
- UI copy in French, code comments in English, one or two lines, only the non-obvious fact.
- Ponytail: smallest diff that works, reuse what exists, no new dependency.
- Every changed backend behaviour gets a test in `backend/app/test_*.py`. Run `make check` (or the relevant half)
  and paste the result in your report.
- Commit your own work (English, concise, conventional prefix, end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`). Never `git stash`, never push. Touch only the files
  your task names (plus `frontend/src/styles/app.css` where stated).
- Personal busy slots must never use the green/orange/red state colours nor the offline grey.

## Task 1: weekly bookings chart with values

Files: `frontend/src/pages/staff/Clients.jsx` (panel « Réservations par semaine », around line 256),
`frontend/src/pages/staff/charts.jsx` (reuse helpers there, e.g. what `MrrLine` does for hover), `app.css`.

- Y axis with 3 round ticks (0, half, top; top = max rounded up to a nice number, at least 4) and thin gridlines.
- Tooltip on hover **and** keyboard focus (each bar focusable): « Semaine du 23 nov. : 14 réservations »
  (singular « 1 réservation »). Works on touch (tap shows it).
- The highest bar shows its value above it. Weeks at 0 are a 2 px baseline tick, not a min-height bar.
- Average drawn as a dashed line labelled « moyenne 1,2 » (one decimal, French comma), placed so it never covers
  a bar label; the footer sentence uses the same one-decimal average.
- Keep the existing `role="img"` aria-label summary.

## Task 2: « Préparer un boîtier NFC » explains the token

Files: `frontend/src/pages/admin/Installation.jsx` (enroll page, around lines 180-195), `app.css` if needed.
Backend contract unchanged (`POST /staff/device-installations` keeps taking the company alias).

- Intro: « Prépare le boîtier pour une entreprise et génère le jeton à flasher dans son firmware. Une nouvelle
  préparation annule l’ancien jeton et les commandes en cours. »
- Company: a `<select>` of companies (from the staff API already used by `pages/staff/Clients.jsx` /
  `Overview.jsx`, e.g. `/platform/overview`), option text « Nom (alias) », value = alias. Fallback to the current
  text input only if that list fails to load.
- Result shown as two blocks separated by a hairline, no nested frame:
  1. « Pour le firmware · équipe OptiSpace uniquement » / « À flasher dans CONTROL_TOKEN. Ne le transmettez pas à
     l’entreprise. Affiché une seule fois. » + masked field + « Copier » button (clipboard, toast on success) +
     the existing « Masquer et oublier le jeton ».
  2. « Pour l’étiquette NFC » / « Lien à écrire dans le tag, sans secret. » + the link (`origin + installation_path`)
     + « Copier ».

## Task 3: box block only when arriving from an NFC scan

File: `frontend/src/pages/admin/Spaces.jsx` (AddTab, « Boîtier de cette salle » select around line 322; the
`device` query param set by the NFC link `/admin/spaces?device=<id>`).

- Without a scanned device: no box block at all in « Ajouter un espace » (attaching later stays in the space's
  « Boîtier » sub-tab, already there). Save goes through the plain space creation.
- With `?device=<id>` that is one of the company's free prepared boxes: replace the select by a compact header
  « Boîtier <b>{id}</b> scanné » (plus its online/offline status if already available in the data) and show the
  existing `BoxPanel` (Wi-Fi + radar range) right away, then keep the existing « Nouvel espace / Espace existant »
  modes and the install save request. Unknown device keeps today's `DEVICE_NOT_FOUND` toast.
- Remove now-dead code (box select state, `boxOptions` if unused).

## Task 4: calendar backend: encrypted secret URL, cache, timings

Files: `backend/app/config.py`, `backend/app/services/calendar.py`, `backend/app/routers/calendar.py`,
`backend/app/test_calendar.py`, `README.md` (env/secrets section), `AGENTS.md` (Gotchas, one line).

- New setting `calendar_key: SecretStr` (env `CALENDAR_KEY`, Fernet key from Vault, distinct from
  `DEVICE_COMMAND_KEY`; same handling style as `device_command_key`).
- `app_user.calendar_url` stores the Fernet token of the URL, never the URL. No Alembic migration: on read, a value
  that starts with `https://` or `webcal://` is legacy plaintext: use it and re-encrypt it in place when a key is set.
  Without a key, linking a new calendar answers 503 `CALENDAR_UNAVAILABLE`; legacy plaintext still works.
- The URL never appears in a response, an error detail or a log line (test it with a URL containing a marker).
- Cache of expanded busy spans per user, in process, TTL 600 s: one Google download covers the window
  [start of today Europe/Paris, +9 days); requests inside it are served by filtering; outside it, fetch directly.
  Key includes a hash of the URL; link and unlink drop the user's entry. Mark it
  `# ponytail: per-pod memory cache, share it (DB/Redis) if replicas > 1 matter`.
- One `log.warning`-level line per real fetch, no URL: `calendar fetch user=<id> bytes=<n> download_ms=<n>
  parse_ms=<n>` (WARNING because root logging stays at WARNING; follow `services/ai.py`).
- Tests: stored value is not the URL and round-trips; legacy plaintext read + re-encrypted; 503 without key;
  two busy calls in the window → one download; relink invalidates; URL absent from responses and errors.

## Task 5: calendar frontend: visible busy slots, prefetch, tutorial

Files: `frontend/src/pages/Reserve.jsx` (`mine` effect line ~66, `Strip`, legend line ~360),
`frontend/src/ui/CalendarLink.jsx`, `frontend/src/styles/app.css` (`.cal-lg` and strip styles).
API unchanged: `GET /me/calendar/busy?from&to` accepts up to 8 days.

- Fetch the user's busy spans once for the week (chosen date's Paris midnight to +8 days, refetch only when the
  chosen date leaves that window); day changes filter locally.
- Busy blocks: diagonal hatching in ink (`#0E1726` at about 22 % / 8 % stripes), 1.5 px solid ink border, radius
  as the strip, **no text inside**. The block overlapping the chosen slot gets a 2 px blue (`#1E56D6`) outer ring.
- Legend replaces « Pointillés : vous êtes occupé (votre agenda) » by a hatched swatch + « Mon agenda : occupé ».
- When the chosen slot overlaps a busy span, the space card shows a small orange-text chip
  « Votre créneau chevauche votre agenda (18 h 00 – 19 h 55) ». It does not block booking.
- While busy spans load, the strip shows a shimmer (transform/background on `--t3`, off under
  `prefers-reduced-motion`) instead of appearing late.
- Tutorial (`CalendarLink.jsx`):
  - Google step: after « copiez l’Adresse secrète au format iCal », add « Elle donne accès à tout votre agenda :
    OptiSpace la garde chiffrée et n’en lit que vos heures occupées. Pour couper l’accès : Réinitialiser l’adresse
    secrète dans Google Agenda. »
  - Outlook publish step: ask to publish with permission « Peut afficher quand je suis occupé(e) » so the link only
    reveals busy times.

## Task 6 (controller): local demo account that switches views

- Makefile: profile `staff-fm` = `{"sub":"demo-staff-fm","email":"staff.fm@example.com","name":"Staff FM Demo",
  "groups":["project-members","facility-managers"],"organization":["demo-a"]}` (the sidebar switch of
  `acting_claims` already handles staff + one company). Document it next to the others in README.
- Seed local demo data, run backend + vite, check both views.
