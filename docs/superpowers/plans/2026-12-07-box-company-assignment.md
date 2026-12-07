# Boxes: staff assign to companies, facility managers to spaces

Decided 2026-12-07 (mockup https://claude.ai/artifact/6gMMv7m4ML4e7HBsE1d5Yk). Replaces the 2026-12-06 rule "only staff detach, every staff reassignment revokes the token".

## Rules

- Staff assign a box to a **company** only (`POST /staff/device-installations`, unchanged). Staff never place a box in a space.
- A facility manager attaches, moves and detaches the boxes of **their** company. They see only those boxes, in a space or not.
- The control token is revoked only when the box changes company (enrollment for another organization). Detach and move keep it.
- An occupied space cannot receive a box: detach the current one first (409 `SPACE_HAS_DEVICE`).

## Backend (`backend/app`)

1. `services/devices.py`
   - `get(db, device_id, organization)`: for an FM, a device is in scope when its `DeviceInstallation.organization` is the FM's, or, with no installation row (legacy), when its space belongs to the FM's company. Else 404 `DEVICE_NOT_FOUND`.
   - `assign(db, device_id, space_id, organization)`: FM-scoped via `get`. A target space must exist and belong to the organization (404 `SPACE_NOT_FOUND`) and have no other device (409 `SPACE_HAS_DEVICE`, also on the unique-constraint race). No `invalidate`. Keeps resealing.
2. `routers/devices.py`
   - `PATCH /devices/{id}`: `require_fm` (staff get 403), passes `user.organization`.
   - `GET /devices`: FM list = devices in scope as above (unassigned company boxes included). Staff: all devices.
   - `DeviceOut` gains `organization: str | None` (installation's, else space's, else null).
3. `services/installation.py` `enroll`: a device placed in another company's space is detached (space cleared, resealed) instead of 409 `DEVICE_ALREADY_ASSIGNED`; the token is rotated as today. Fix the "staff detached it" comments in `create_space`/`attach`.
4. Tests (`test_devices.py`, `test_installation.py`): FM attach/move/detach keeps `control_ready`; FM cannot see or patch another company's box; FM list shows its unassigned box; staff PATCH is 403; enrollment for another company detaches and revokes; the old test "detached box is not attachable by the old company" is inverted.

## Frontend (`frontend/src/pages/admin`)

5. `Devices.jsx`: staff see the box's company (`organization`, "En stock" when null), no "Affecter" or "Changer d'espace". FMs get "Affecter à une salle" (unassigned), "Changer d'espace" and "Détacher" (confirmation), listing only their spaces; a space with a box is disabled with « Détachez d'abord le boîtier actuel ».
6. `Spaces.jsx` `AddTab`, scanned free box: a choice step first, two cards « Dans un espace existant » (subtitle: count of box-less spaces, disabled with « Aucun espace sans boîtier ») / « Créer un nouvel espace », then the branch with « Changer de choix » back; the form keeps what was typed. Existing list: box-less spaces first, occupied ones greyed with « Détachez d'abord le boîtier actuel ». A scanned box of the company that is not `control_ready`: « Ce boîtier doit être préparé par OptiSpace. » instead of the bare form.

## Settled during implementation

- A legacy box (placed before NFC, no installation row) gets a `DeviceInstallation` for the FM's company on its first FM assign, without a token, so detaching it does not orphan it.
- Enrollment for another company reseals the box inline, without a DEVICE_SEALED alert to the former company.
