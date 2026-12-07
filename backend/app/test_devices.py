from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import AbsenceEpisode, AppUser, Device, Notification, Reservation, Space, SpaceStatus
from app.models.enums import EpisodeKind, NotificationType, Presence, SealState, SpaceType
from app.models.device_installation import DeviceInstallation
from app.services import devices
from app.testkit import assert_no_space_name, make_space as make_space_with_device

NOW = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)
SEC = timedelta(seconds=1)
MIN = timedelta(minutes=1)
DEVICE = "esp32-24A1B2C3D4E5"


@pytest.fixture
def fm(claims):
    # The acting FM is the `fm1` of the `fms` fixture: routes create the user of the token.
    claims.update(sub="fm1", groups=["facility-managers"])


def as_staff(claims):
    claims.pop("organization", None)
    claims.update(sub="staff", groups=["project-members"])


def as_fm(claims):
    claims.update(sub="fm1", organization=["demo-a"], groups=["facility-managers"])


def make_space(db, name="Bulle 2"):
    space = Space(organization="demo-a", name=name, type=SpaceType.INDIVIDUAL_BOOTH, capacity=1)
    db.add(space)
    db.flush()
    return space


def make_device(db, device_id=DEVICE, space=None, seal=SealState.SEALED, last_seen_at=NOW):
    device = Device(
        id=device_id, space_id=space and space.id, seal=seal, firmware_version="0.3.0",
        first_seen_at=NOW - 60 * MIN, last_seen_at=last_seen_at,
    )
    db.add(device)
    db.flush()
    return device


def test_device_routes_require_fm(client):
    for response in (
        client.get("/api/v1/devices"),
        client.get(f"/api/v1/devices/{DEVICE}"),
        client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": None}),
        client.post(f"/api/v1/devices/{DEVICE}/seal"),
        client.post(f"/api/v1/devices/{DEVICE}/unseal", json={"confirm": True}),
    ):
        assert (response.status_code, response.json()) == (403, {"detail": "FORBIDDEN"})


def test_list_devices(client, db, claims):
    as_staff(claims)
    space = make_space(db)
    make_device(db, space=space, seal=SealState.UNSEALED, last_seen_at=NOW - 29 * SEC)
    make_device(db, "esp32-000000000001", last_seen_at=NOW - 30 * SEC)
    db.commit()

    response = client.get("/api/v1/devices")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": "esp32-000000000001", "space": None, "organization": None, "seal": "sealed", "online": False,
            "firmware_version": "0.3.0", "first_seen_at": "2026-11-02T08:00:00Z",
            "last_seen_at": "2026-11-02T08:59:30Z",
        },
        {
            "id": DEVICE, "space": {"id": str(space.id), "code": space.code, "name": None, "organization": "demo-a"},
            "organization": "demo-a", "seal": "unsealed", "online": True,
            "firmware_version": "0.3.0", "first_seen_at": "2026-11-02T08:00:00Z",
            "last_seen_at": "2026-11-02T08:59:31Z",
        },
    ]


def test_get_device_includes_state(client, db, fm):
    space = make_space(db)
    make_device(db, space=space, seal=SealState.UNSEALED)
    db.add(SpaceStatus(space_id=space.id, occupancy=Presence.PRESENT, occupancy_since=NOW, last_observation_at=NOW))
    db.commit()

    response = client.get(f"/api/v1/devices/{DEVICE}")

    assert response.status_code == 200
    assert response.json()["space"] == {"id": str(space.id), "code": space.code, "name": "Bulle 2", "organization": "demo-a"}
    assert response.json()["state"] == {
        "seal": "unsealed", "space_state": "occupied_unreserved", "space_name": "Bulle 2", "reservation": None,
        "release_at": None, "updated_at": "2026-11-02T09:00:00Z",
    }
    assert client.get("/api/v1/devices/esp32-000000000001").json() == {"detail": "DEVICE_NOT_FOUND"}


def test_state_payload_reservation_and_release_at(db):
    space = make_space(db)
    device = make_device(db, space=space, seal=SealState.UNSEALED)
    db.add(SpaceStatus(space_id=space.id, occupancy=Presence.ABSENT, occupancy_since=NOW, last_observation_at=NOW + 30 * SEC))
    user = AppUser(keycloak_sub="u1")
    db.add(user)
    db.flush()
    reservation = Reservation(space_id=space.id, user_id=user.id, start_at=NOW, end_at=NOW + 60 * MIN)
    db.add(reservation)
    db.flush()
    db.add(AbsenceEpisode(reservation_id=reservation.id, kind=EpisodeKind.NO_SHOW, opened_at=NOW, deadline_at=NOW + 10 * MIN))
    db.flush()

    assert devices.state_payload(db, device, NOW + 30 * SEC) == {
        "seal": SealState.UNSEALED, "space_state": "awaiting_presence", "space_name": "Bulle 2",
        "reservation": {"start_at": NOW, "end_at": NOW + 60 * MIN},
        "release_at": NOW + 10 * MIN, "updated_at": NOW + 30 * SEC,
    }


def test_assign_reseals(client, db, claims):
    first, second = make_space(db), make_space(db, "Salle Lovelace")
    make_device(db, space=first, seal=SealState.UNSEALED)
    db.commit()
    as_fm(claims)

    moved = client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": str(second.id)})
    assert moved.status_code == 200
    assert (moved.json()["space"], moved.json()["seal"]) == ({"id": str(second.id), "code": second.code, "name": "Salle Lovelace", "organization": "demo-a"}, "sealed")

    assert client.post(f"/api/v1/devices/{DEVICE}/unseal", json={"confirm": True}).status_code == 200
    removed = client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": None})
    assert (removed.json()["space"], removed.json()["seal"]) == (None, "sealed")
    db.expire_all()
    assert db.get(Device, DEVICE).space_id is None


def test_assign_errors(client, db, claims):
    as_fm(claims)
    space = make_space(db)
    foreign = Space(organization="demo-b", name="B", type=SpaceType.INDIVIDUAL_BOOTH, capacity=1)
    db.add(foreign)
    make_device(db)
    make_device(db, "esp32-000000000001", space=space)
    db.add(DeviceInstallation(device_id=DEVICE, organization="demo-a"))
    db.commit()

    for device_id, space_id, expected in (
        (DEVICE, str(uuid4()), (404, "SPACE_NOT_FOUND")),
        (DEVICE, str(foreign.id), (404, "SPACE_NOT_FOUND")),
        (DEVICE, str(space.id), (409, "SPACE_HAS_DEVICE")),
        ("esp32-FFFFFFFFFFFF", None, (404, "DEVICE_NOT_FOUND")),
    ):
        response = client.patch(f"/api/v1/devices/{device_id}", json={"space_id": space_id})
        assert (response.status_code, response.json()["detail"]) == expected
    # reassigning a device to its own space is allowed
    assert client.patch("/api/v1/devices/esp32-000000000001", json={"space_id": str(space.id)}).status_code == 200


def test_staff_cannot_patch_device(client, db, claims):
    make_device(db)
    db.commit()
    as_staff(claims)
    assert client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": None}).status_code == 403


def test_fm_scope_follows_installation(client, db, claims):
    """An FM lists, reads and moves its enrolled boxes, placed or not, and never another company's."""
    space = make_space(db)
    mine, theirs = "esp32-00000000000A", "esp32-00000000000B"
    make_device(db, mine)
    make_device(db, theirs, space=space)  # sits in demo-a's space but is enrolled to demo-b
    db.add_all([DeviceInstallation(device_id=mine, organization="demo-a", credential_hash="h"),
                DeviceInstallation(device_id=theirs, organization="demo-b", credential_hash="h")])
    db.commit()
    as_fm(claims)

    listing = client.get("/api/v1/devices").json()
    assert [(d["id"], d["organization"]) for d in listing] == [(mine, "demo-a")]
    assert client.get(f"/api/v1/devices/{theirs}").status_code == 404
    assert client.patch(f"/api/v1/devices/{theirs}", json={"space_id": None}).status_code == 404

    attached = client.patch(f"/api/v1/devices/{mine}", json={"space_id": str(space.id)})
    assert attached.status_code == 409  # the other company's box still occupies it
    assert client.patch(f"/api/v1/devices/{mine}", json={"space_id": None}).status_code == 200
    db.expire_all()
    assert db.get(DeviceInstallation, mine).credential_hash == "h"  # token kept


def test_detached_legacy_box_stays_with_the_company(client, db, claims):
    """A box placed before NFC enrollment has no installation row: detaching it must not orphan it."""
    make_device(db, space=make_space(db))
    db.commit()
    as_fm(claims)

    assert client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": None}).status_code == 200
    assert [d["id"] for d in client.get("/api/v1/devices").json()] == [DEVICE]


def test_unseal_requires_confirmation(client, db, fm):
    make_device(db, space=make_space(db))
    db.commit()

    for kwargs in ({}, {"json": {}}, {"json": {"confirm": False}}):
        response = client.post(f"/api/v1/devices/{DEVICE}/unseal", **kwargs)
        assert (response.status_code, response.json()) == (400, {"detail": "CONFIRMATION_REQUIRED"})
    db.expire_all()
    assert db.get(Device, DEVICE).seal == SealState.SEALED


def test_unseal_unassigned_is_not_found_for_fm(client, db, fm):
    make_device(db)
    db.commit()

    response = client.post(f"/api/v1/devices/{DEVICE}/unseal", json={"confirm": True})

    assert (response.status_code, response.json()) == (404, {"detail": "DEVICE_NOT_FOUND"})


def test_is_fm_follows_the_token(client, db, claims):
    claims["groups"] = ["facility-managers"]
    client.get("/api/v1/me")
    assert db.scalar(select(AppUser)).is_fm is True

    claims["groups"] = ["project-members"]
    client.get("/api/v1/me")
    db.expire_all()
    assert db.scalar(select(AppUser)).is_fm is False


@pytest.fixture
def fms(db):
    """Two facility managers, the second without device alerts, and an employee."""
    users = [
        AppUser(keycloak_sub="fm1", is_fm=True, organization="demo-a"),
        AppUser(keycloak_sub="fm2", is_fm=True, organization="demo-a", alert_device_sealed=False, alert_device_offline=False),
        AppUser(keycloak_sub="employee"),
    ]
    db.add_all(users)
    db.commit()
    return users


def alerts(db):
    return [(n.user_id, n.type, n.space_id, n.params)
            for n in db.scalars(select(Notification).order_by(Notification.created_at))]


def test_reseal_alerts_fms(client, db, claims, fms):
    as_fm(claims)
    space, other = make_space(db), make_space(db, "Salle Lovelace")
    make_device(db, space=space, seal=SealState.UNSEALED)
    db.commit()
    resealed = (fms[0].id, NotificationType.DEVICE_SEALED, space.id, {"space_name": "Bulle 2"})

    client.post(f"/api/v1/devices/{DEVICE}/seal")
    client.post(f"/api/v1/devices/{DEVICE}/seal")  # already sealed: no alert
    client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": str(other.id)})  # sealed: no alert
    assert alerts(db) == [resealed]

    client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": str(space.id)})
    as_fm(claims)
    client.post(f"/api/v1/devices/{DEVICE}/unseal", json={"confirm": True})
    client.patch(f"/api/v1/devices/{DEVICE}", json={"space_id": str(other.id)})  # moving an unsealed device

    assert alerts(db) == [resealed, resealed]


@pytest.mark.parametrize("route", ["/api/v1/devices", "/api/v1/spaces"])
def test_offline_alert_once(client, db, fm, fms, frozen_clock, route):
    space = make_space(db)
    make_device(db, space=space, seal=SealState.UNSEALED, last_seen_at=NOW - 29 * SEC)
    make_device(db, "esp32-000000000001", space=make_space(db, "Salle Lovelace"), last_seen_at=NOW - 60 * MIN)  # sealed
    make_device(db, "esp32-000000000002", seal=SealState.UNSEALED, last_seen_at=NOW - 60 * MIN)  # unassigned
    db.commit()
    assert client.get(route).status_code == 200
    assert alerts(db) == []

    frozen_clock.now = NOW + SEC
    client.get(route)
    client.get(route)

    offline = (fms[0].id, NotificationType.DEVICE_OFFLINE, space.id, {"space_name": "Bulle 2", "at": "2026-11-02T08:59:31Z"})
    assert alerts(db) == [offline]
    db.expire_all()
    assert db.get(Device, DEVICE).offline_notified_at == NOW + SEC

    # back online, then offline again: a new alert
    device = db.get(Device, DEVICE)
    device.last_seen_at = NOW + 10 * SEC
    db.commit()
    frozen_clock.now = NOW + 40 * SEC
    client.get(route)

    assert alerts(db)[1:] == [(*offline[:3], {"space_name": "Bulle 2", "at": "2026-11-02T09:00:10Z"})]


def test_unseal_then_seal(client, db, fm):
    make_device(db, space=make_space(db))
    db.commit()

    assert client.post(f"/api/v1/devices/{DEVICE}/unseal", json={"confirm": True}).json()["seal"] == "unsealed"
    assert client.post(f"/api/v1/devices/{DEVICE}/seal").json()["seal"] == "sealed"
    db.expire_all()
    assert db.get(Device, DEVICE).seal == SealState.SEALED


NAME = "Atlas Confidentiel"


def test_staff_never_gets_space_names(client, db, claims):
    space = make_space_with_device(db, name=NAME)
    spare = make_space_with_device(db, name=NAME, organization="demo-b", device=False)
    db.add(Device(id="esp32-AAAAAAAAAAAA", space_id=None))
    db.commit()
    claims.update(groups=["project-admins"], organization=[])

    listing = client.get("/api/v1/staff/spaces").json()
    devs = client.get("/api/v1/devices").json()

    for body in (listing, devs):
        assert_no_space_name(body, NAME)
    item = next(d for d in devs if d["space"] and d["space"]["id"] == str(space.id))
    assert item["space"]["code"] == "S-" + space.id.hex[:6].upper()
    assert item["space"]["name"] is None


def test_fm_still_gets_space_names(client, db, claims):
    space = make_space_with_device(db, name=NAME)
    claims["groups"] = ["facility-managers"]

    item = client.get("/api/v1/devices").json()[0]

    assert item["space"]["name"] == NAME
    assert item["space"]["code"] == "S-" + space.id.hex[:6].upper()
