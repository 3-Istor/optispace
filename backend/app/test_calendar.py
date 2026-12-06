import asyncio
import functools
import hashlib
import logging
import socket
import time
from datetime import datetime, timedelta, timezone

import httpx
import icalendar
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.errors import DomainError
from app.models import AppUser
from app.models.enums import ReservationStatus
from app.services import calendar
from app.testkit import at, book, make_space, make_user

START = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
END = START + timedelta(days=7)
PUBLIC = "93.184.216.34"


def utc(day, hour):
    return datetime(2026, 11, day, hour, tzinfo=timezone.utc)


def ics(*events: str) -> str:
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\n" + "".join(events) + "END:VCALENDAR\r\n"


def vevent(uid, dtstart, dtend, extra="") -> str:
    """dtstart/dtend are full property tails, e.g. ":20261103T100000Z" or ";TZID=Europe/Paris:20261103T100000"."""
    return (f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261101T000000Z\r\nDTSTART{dtstart}\r\nDTEND{dtend}\r\n"
            f"{extra}END:VEVENT\r\n")


def resolve_to(monkeypatch, *ips):
    def fake(host, port, *a, **k):
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(socket, "getaddrinfo", fake)


class Chunks(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        for i in range(0, len(self.data), 65536):
            yield self.data[i:i + 65536]


def streamed(body, headers=None):
    """A response whose body is really streamed, so iter_raw works as on a live connection."""
    return httpx.Response(200, headers=headers, stream=Chunks(body if isinstance(body, bytes) else body.encode()))


def ok(body, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        return streamed(body)

    return httpx.MockTransport(handler)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    resolve_to(monkeypatch, PUBLIC)


@pytest.fixture(autouse=True)
def calendar_key(settings_env):
    settings_env(CALENDAR_KEY=Fernet.generate_key().decode())
    calendar._cache.clear()
    yield
    calendar._cache.clear()


def busy(url="https://cal.example.com/a.ics", transport=None, end=END):
    return calendar.fetch_busy(url, START, end, transport=transport)


def code_of(call):
    with pytest.raises(DomainError) as e:
        call()
    return e.value.status, e.value.code


# --- URL safety

@pytest.mark.parametrize("ips", [
    ["10.0.0.5"], ["127.0.0.1"], ["169.254.169.254"], ["::1"], [PUBLIC, "10.0.0.5"], ["::ffff:10.0.0.5"],
])
def test_non_public_addresses_refused(monkeypatch, ips):
    resolve_to(monkeypatch, *ips)
    assert code_of(lambda: busy(transport=ok(ics()))) == (422, "CALENDAR_URL_INVALID")


def test_other_schemes_refused():
    assert code_of(lambda: busy("ftp://cal.example.com/a.ics", ok(ics()))) == (422, "CALENDAR_URL_INVALID")


def test_webcal_is_read_as_https_on_the_verified_address():
    seen = []
    busy("webcal://cal.example.com/a.ics?x=1", ok(ics(), seen))
    req = seen[0]
    assert (req.url.scheme, req.url.host, req.url.path) == ("https", PUBLIC, "/a.ics")
    assert req.headers["host"] == "cal.example.com"
    assert req.extensions["sni_hostname"] == "cal.example.com"


def test_redirect_to_private_address_refused(monkeypatch):
    def fake(host, port, *a, **k):
        ip = "10.0.0.5" if host == "internal.example.com" else PUBLIC
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    t = httpx.MockTransport(lambda r: httpx.Response(302, headers={"Location": "https://internal.example.com/x"}))
    assert code_of(lambda: busy(transport=t)) == (422, "CALENDAR_URL_INVALID")


def test_redirect_to_other_scheme_refused():
    t = httpx.MockTransport(lambda r: httpx.Response(302, headers={"Location": "http://cal.example.com/x"}))
    assert code_of(lambda: busy(transport=t)) == (422, "CALENDAR_URL_INVALID")


def test_three_redirects_followed_four_refused():
    hops = []

    def handler(request):
        hops.append(request.url.path)
        if len(hops) <= 3:
            return httpx.Response(302, headers={"Location": f"/r{len(hops)}"})
        return streamed(ics())

    assert busy(transport=httpx.MockTransport(handler)) == []
    assert len(hops) == 4

    t = httpx.MockTransport(lambda r: httpx.Response(302, headers={"Location": "/again"}))
    assert code_of(lambda: busy(transport=t)) == (502, "CALENDAR_UNREACHABLE")


def test_body_over_2mb_refused():
    assert code_of(lambda: busy(transport=ok(b"x" * (2 * 1024 * 1024 + 1)))) == (502, "CALENDAR_UNREADABLE")


def test_not_icalendar_refused():
    assert code_of(lambda: busy(transport=ok("<html>hello</html>"))) == (502, "CALENDAR_UNREADABLE")


def test_http_error_and_network_error_unreachable():
    t = httpx.MockTransport(lambda r: httpx.Response(404))
    assert code_of(lambda: busy(transport=t)) == (502, "CALENDAR_UNREACHABLE")

    def boom(request):
        raise httpx.ConnectTimeout("slow")

    assert code_of(lambda: busy(transport=httpx.MockTransport(boom))) == (502, "CALENDAR_UNREACHABLE")


def test_unresolvable_host_unreachable(monkeypatch):
    def fail(*a, **k):
        raise socket.gaierror("nope")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    assert code_of(lambda: busy(transport=ok(ics()))) == (502, "CALENDAR_UNREACHABLE")


# --- Parsing

def test_weekly_meeting_expanded():
    body = ics(vevent("w", ":20261026T080000Z", ":20261026T090000Z", "RRULE:FREQ=WEEKLY;BYDAY=MO\r\n"))
    assert busy(transport=ok(body), end=START + timedelta(days=8)) == [(utc(2, 8), utc(2, 9)), (utc(9, 8), utc(9, 9))]


def test_transparent_cancelled_and_all_day_skipped():
    body = ics(
        vevent("t", ":20261103T100000Z", ":20261103T110000Z", "TRANSP:TRANSPARENT\r\n"),
        vevent("c", ":20261103T100000Z", ":20261103T110000Z", "STATUS:CANCELLED\r\n"),
        vevent("d", ";VALUE=DATE:20261104", ";VALUE=DATE:20261105"),
        vevent("k", ":20261105T100000Z", ":20261105T110000Z"),
    )
    assert busy(transport=ok(body)) == [(utc(5, 10), utc(5, 11))]


def test_paris_tzid_and_floating_converted_to_utc():
    body = ics(
        vevent("p", ";TZID=Europe/Paris:20261103T100000", ";TZID=Europe/Paris:20261103T110000"),
        vevent("f", ":20261104T100000", ":20261104T110000"),
    )
    assert busy(transport=ok(body)) == [(utc(3, 9), utc(3, 10)), (utc(4, 9), utc(4, 10))]


# --- Routes

@pytest.fixture
def fake_fetch(monkeypatch):
    def fetch(url, start, end, **k):
        return [(START, START + timedelta(hours=1)), (START + timedelta(days=1), START + timedelta(days=1, hours=1))]

    monkeypatch.setattr(calendar, "fetch_busy", fetch)


def user_row(db):
    db.expire_all()
    return db.scalar(select(AppUser).where(AppUser.keycloak_sub == "u1"))


def test_put_source_stores_and_counts(client, db, fake_fetch):
    r = client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "google"})
    assert r.status_code == 200 and r.json() == {"busy_next_7_days": 2}
    stored = user_row(db).calendar_url
    assert "x.example" not in stored and calendar.stored_url(user_row(db)) == "https://x.example/a.ics"
    assert user_row(db).calendar_provider == "google"


def test_put_source_failure_stores_nothing(client, db, monkeypatch):
    def fail(*a, **k):
        raise DomainError(502, "CALENDAR_UNREACHABLE")

    monkeypatch.setattr(calendar, "fetch_busy", fail)
    r = client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "other"})
    assert (r.status_code, r.json()) == (502, {"detail": "CALENDAR_UNREACHABLE"})
    assert user_row(db).calendar_url is None and user_row(db).calendar_provider is None


def test_put_source_validates_body(client, fake_fetch):
    assert client.put("/api/v1/me/calendar/source", json={"url": "https://x/", "provider": "icq"}).status_code == 422
    assert client.put("/api/v1/me/calendar/source", json={"url": "h" * 2001, "provider": "other"}).status_code == 422


def test_me_flags_never_url(client, fake_fetch):
    assert client.get("/api/v1/me").json()["calendar"] == {
        "source_provider": None, "source_linked": False, "feed_linked": False}
    client.put("/api/v1/me/calendar/source", json={"url": "https://secret.example/tok.ics", "provider": "apple"})
    client.post("/api/v1/me/calendar/feed")
    r = client.get("/api/v1/me")
    assert r.json()["calendar"] == {"source_provider": "apple", "source_linked": True, "feed_linked": True}
    assert "secret.example" not in r.text


def test_delete_source(client, db, fake_fetch):
    client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "apple"})
    assert client.delete("/api/v1/me/calendar/source").status_code == 204
    assert user_row(db).calendar_url is None and user_row(db).calendar_provider is None


def test_busy_route(client, fake_fetch):
    q = {"from": "2026-11-02T00:00:00Z", "to": "2026-11-05T00:00:00Z"}
    assert client.get("/api/v1/me/calendar/busy", params=q).json() == []
    client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "other"})
    assert client.get("/api/v1/me/calendar/busy", params=q).json()[0] == {
        "start": "2026-11-02T00:00:00Z", "end": "2026-11-02T01:00:00Z"}


def test_busy_range_limits(client, fake_fetch):
    def status(a, b):
        return client.get("/api/v1/me/calendar/busy", params={"from": a, "to": b}).status_code

    assert status("2026-11-02T00:00:00Z", "2026-11-10T00:00:01Z") == 422
    assert status("2026-11-02T00:00:00Z", "2026-11-02T00:00:00Z") == 422
    assert status("2026-11-02T00:00:00Z", "2026-11-10T00:00:00Z") == 200


def test_staff_refused(client, claims):
    claims.update(groups=["project-members"], organization=[])
    assert client.put("/api/v1/me/calendar/source", json={"url": "https://x/", "provider": "other"}).status_code == 403
    q = {"from": "2026-11-02T00:00:00Z", "to": "2026-11-03T00:00:00Z"}
    assert client.get("/api/v1/me/calendar/busy", params=q).status_code == 403
    assert client.delete("/api/v1/me/calendar/source").status_code == 403
    assert client.post("/api/v1/me/calendar/feed").status_code == 403
    assert client.delete("/api/v1/me/calendar/feed").status_code == 403


# --- Public feed

def feed(client, token):
    return client.get("/api/v1/calendar.ics", params={} if token is None else {"token": token})


def test_feed_unknown_token_404(client):
    client.post("/api/v1/me/calendar/feed")
    for token in (None, "", "nope"):
        r = feed(client, token)
        assert (r.status_code, r.json()) == (404, {"detail": "NOT_FOUND"})


def test_feed_token_stored_hashed_and_replaced(client, db):
    old = client.post("/api/v1/me/calendar/feed").json()["token"]
    assert user_row(db).feed_token_hash == hashlib.sha256(old.encode()).hexdigest()
    assert feed(client, old).status_code == 200
    new = client.post("/api/v1/me/calendar/feed").json()["token"]
    assert new != old and feed(client, old).status_code == 404 and feed(client, new).status_code == 200
    assert client.delete("/api/v1/me/calendar/feed").status_code == 204
    assert feed(client, new).status_code == 404


def test_feed_content(client, db):
    token = client.post("/api/v1/me/calendar/feed").json()["token"]  # creates the user row
    me = user_row(db)
    kept = book(db, make_space(db, "Salle Alpha", floor=2), at("10:00"), at("11:00"), user=me)
    released = book(db, make_space(db, "Bulle 9"), at("12:00"), at("13:00"), user=me,
                    status=ReservationStatus.RELEASED, released_at=at("12:20"))
    book(db, make_space(db, "Bulle 8"), at("14:00"), at("15:00"), user=me,
         status=ReservationStatus.CANCELLED, cancelled_at=at("13:00"))
    book(db, make_space(db, "Bulle 7"), at("16:00"), at("17:00"), user=make_user(db, "other"))
    book(db, make_space(db, "Bulle 6"), at("10:00").replace(year=2027), at("11:00").replace(year=2027), user=me)

    r = feed(client, token)
    assert r.headers["content-type"] == "text/calendar; charset=utf-8"
    cal = icalendar.Calendar.from_ical(r.content)
    assert cal["X-WR-CALNAME"] == "OptiSpace" and cal["PRODID"] == "-//OptiSpace//FR"
    events = {str(e["UID"]): e for e in cal.walk("VEVENT")}
    assert set(events) == {f"{kept.id}@optispace", f"{released.id}@optispace"}
    e = events[f"{kept.id}@optispace"]
    assert str(e["SUMMARY"]) == "OptiSpace · Salle Alpha" and str(e["LOCATION"]) == "Étage 2"
    assert e["DTSTART"].dt == at("10:00") and e["DTEND"].dt == at("11:00")
    assert events[f"{released.id}@optispace"]["DTEND"].dt == at("12:20")


# --- Hardening

class Forever(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b" "
        await asyncio.sleep(3600)


@pytest.fixture
def short_deadline(monkeypatch):
    monkeypatch.setattr(calendar, "TIMEOUT_S", 0.2)


def test_deadline_covers_a_stalled_body(short_deadline):
    t = httpx.MockTransport(lambda r: httpx.Response(200, stream=Forever()))
    assert code_of(lambda: busy(transport=t)) == (502, "CALENDAR_UNREACHABLE")


def test_deadline_covers_response_headers(short_deadline):
    async def handler(request):
        await asyncio.sleep(3600)

    assert code_of(lambda: busy(transport=httpx.MockTransport(handler))) == (502, "CALENDAR_UNREACHABLE")


def test_deadline_covers_dns(short_deadline, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: time.sleep(2))
    began = time.monotonic()
    assert code_of(lambda: busy(transport=ok(ics()))) == (502, "CALENDAR_UNREACHABLE")
    assert time.monotonic() - began < 1  # the stuck lookup must not hold the return


def test_deadline_spans_all_hops(short_deadline):
    hops = []

    async def handler(request):
        hops.append(1)
        await asyncio.sleep(0.09)
        if len(hops) <= 2:
            return httpx.Response(302, headers={"Location": "/next"})
        return streamed(ics())

    assert code_of(lambda: busy(transport=httpx.MockTransport(handler))) == (502, "CALENDAR_UNREACHABLE")
    assert len(hops) == 3  # the third answer arrived, only the total deadline refused it


def test_recurrence_bombs_dropped():
    bomb = vevent("b", ":20261103T100000Z", ":20261103T100001Z", "RRULE:FREQ=SECONDLY\r\n")
    hourly = vevent("h", ":20261103T100000Z", ":20261103T100001Z", "RRULE:FREQ=HOURLY\r\n")
    good = vevent("g", ":20261105T100000Z", ":20261105T110000Z")
    assert busy(transport=ok(ics(bomb, hourly, good))) == [(utc(5, 10), utc(5, 11))]


def test_nested_vevent_is_guarded_too():
    bomb = vevent("b", ":20261103T100000Z", ":20261103T100001Z", "RRULE:FREQ=SECONDLY\r\n")
    assert busy(transport=ok(ics("BEGIN:X-WRAP\r\n" + bomb + "END:X-WRAP\r\n"))) == []


@pytest.mark.parametrize("rule", ["FREQ=DAILY;BYHOUR=1,2,3", "FREQ=DAILY;BYMINUTE=0,1", "FREQ=DAILY;BYSECOND=0,1"])
def test_by_time_rules_dropped(rule):
    assert busy(transport=ok(ics(vevent("x", ":20261103T100000Z", ":20261103T110000Z", f"RRULE:{rule}\r\n")))) == []


def test_old_recurring_events_ignored_past_five_years():
    old = vevent("o", ":20201001T100000Z", ":20201001T110000Z", "RRULE:FREQ=DAILY\r\n")
    recent = vevent("r", ":20221102T100000Z", ":20221102T110000Z", "RRULE:FREQ=WEEKLY\r\n")
    assert busy(transport=ok(ics(old, recent))) == [(utc(4, 10), utc(4, 11))]


def test_recurring_events_capped_at_200():
    events = [vevent(f"r{i}", ":20261103T100000Z", ":20261103T110000Z", "RRULE:FREQ=WEEKLY\r\n") for i in range(201)]
    assert len(busy(transport=ok(ics(*events)))) == 200


def test_gzip_is_not_requested_nor_expanded():
    import gzip

    seen = []
    padded = ics(vevent("p", ":20261103T100000Z", ":20261103T110000Z", "DESCRIPTION:" + "a" * 1_500_000 + "\r\n"))

    def handler(request):
        seen.append(request)
        return streamed(gzip.compress(padded.encode()), {"Content-Encoding": "gzip"})

    # Decoded, this is a valid 1.5 MB calendar (under the cap): only counting raw bytes refuses it.
    assert code_of(lambda: busy(transport=httpx.MockTransport(handler))) == (502, "CALENDAR_UNREADABLE")
    assert seen[0].headers["accept-encoding"] == "identity"


# --- Child process

@pytest.fixture
def fast_worker(monkeypatch):
    monkeypatch.setattr(calendar, "WORKER_TIMEOUT_S", 1)


def test_plain_event_flood_is_stopped_by_the_worker_limits(fast_worker):
    flood = ics(*[vevent(f"e{i}", ":20261103T100000Z", ":20261103T110000Z") for i in range(25000)])
    began = time.monotonic()
    assert code_of(lambda: busy(transport=ok(flood))) == (502, "CALENDAR_UNREADABLE")
    assert time.monotonic() - began < 3


def test_timezone_and_never_matching_rule_bombs_do_not_hang(fast_worker):
    zone = ("BEGIN:VTIMEZONE\r\nTZID:Bomb\r\nBEGIN:STANDARD\r\nDTSTART:19700101T000000\r\nTZOFFSETFROM:+0000\r\n"
            "TZOFFSETTO:+0100\r\nRRULE:FREQ=SECONDLY\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n")
    bombs = [
        ics(zone, vevent("t", ";TZID=Bomb:20261103T100000", ";TZID=Bomb:20261103T110000")),
        ics(*[vevent(f"f{i}", ":20261103T100000Z", ":20261103T110000Z", "RRULE:FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30\r\n")
              for i in range(50)]),
    ]
    for bomb in bombs:
        began = time.monotonic()
        try:
            busy(transport=ok(bomb))
        except DomainError as e:
            assert (e.status, e.code) == (502, "CALENDAR_UNREADABLE")
        assert time.monotonic() - began < 3


def test_worker_memory_limit_applies(monkeypatch):
    monkeypatch.setattr(calendar, "WORKER_MEMORY", 16 * 1024 * 1024)
    assert code_of(lambda: busy(transport=ok(ics()))) == (502, "CALENDAR_UNREADABLE")


def test_worker_slots_are_bounded(monkeypatch):
    monkeypatch.setattr(calendar, "WORKER_TIMEOUT_S", 0.2)
    assert calendar._workers.acquire(timeout=1)
    try:
        assert code_of(lambda: busy(transport=ok(ics()))) == (502, "CALENDAR_UNREACHABLE")
    finally:
        calendar._workers.release()


def test_malformed_event_is_skipped():
    bad = vevent("bad", ":notadate", ":20261104T110000Z")
    good = vevent("g", ":20261105T100000Z", ":20261105T110000Z")
    assert busy(transport=ok(ics(bad, good))) == [(utc(5, 10), utc(5, 11))]


@pytest.mark.parametrize("url", ["https://cal.example.com:8443/a.ics", "webcal://cal.example.com:80/a.ics"])
def test_non_443_port_refused(url):
    assert code_of(lambda: busy(url, ok(ics()))) == (422, "CALENDAR_URL_INVALID")


@pytest.mark.parametrize("ip", ["ff02::1", "224.0.0.1", "64:ff9b::a00:5", "::a00:5"])
def test_multicast_nat64_and_compatible_refused(monkeypatch, ip):
    resolve_to(monkeypatch, ip)
    assert code_of(lambda: busy(transport=ok(ics()))) == (422, "CALENDAR_URL_INVALID")


def test_idn_host_uses_punycode():
    seen = []
    busy("https://bücher.example/a.ics", ok(ics(), seen))
    assert seen[0].headers["host"] == "xn--bcher-kva.example"
    assert seen[0].extensions["sni_hostname"] == "xn--bcher-kva.example"


def test_scheme_case_insensitive_and_redirect_joined_on_https():
    seen = []

    def handler(request):
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(302, headers={"Location": "/b.ics"})
        return streamed(ics())

    busy("WEBCAL://cal.example.com/a.ics", httpx.MockTransport(handler))
    assert seen[1].url.path == "/b.ics" and seen[1].url.scheme == "https"


def test_access_log_token_masked():
    import logging

    from app.main import MaskToken

    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("1.2.3.4:5", "GET", "/api/v1/calendar.ics?token=SECRET&x=1", "1.1", 200), None)
    assert MaskToken().filter(record)
    assert "SECRET" not in record.getMessage() and "token=***&x=1" in record.getMessage()


def test_busy_range_error_body(client, fake_fetch):
    r = client.get("/api/v1/me/calendar/busy", params={"from": "2026-11-02T00:00:00Z", "to": "2026-11-02T00:00:00Z"})
    assert r.json() == {"detail": "INVALID_RANGE"}


# --- Secret URL at rest

def test_link_without_key_unavailable_and_nothing_stored(client, db, fake_fetch, settings_env):
    settings_env(CALENDAR_KEY="")
    r = client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "google"})
    assert (r.status_code, r.json()) == (503, {"detail": "CALENDAR_UNAVAILABLE"})
    assert user_row(db).calendar_url is None


@pytest.mark.parametrize("legacy", ["https://legacy.example/a.ics", "webcal://legacy.example/a.ics"])
def test_legacy_plaintext_read_then_sealed(client, db, monkeypatch, legacy):
    seen = []
    monkeypatch.setattr(calendar, "fetch_busy", lambda url, s, e, **k: seen.append(url) or [])
    client.get("/api/v1/me")  # creates the user row
    me = user_row(db)
    me.calendar_url = legacy
    db.commit()
    q = {"from": "2026-11-02T00:00:00Z", "to": "2026-11-03T00:00:00Z"}
    assert client.get("/api/v1/me/calendar/busy", params=q).status_code == 200
    assert seen == [legacy]
    stored = user_row(db).calendar_url
    assert stored != legacy and calendar.stored_url(user_row(db)) == legacy


def test_legacy_plaintext_still_read_without_key(client, db, monkeypatch, settings_env):
    settings_env(CALENDAR_KEY="")
    monkeypatch.setattr(calendar, "fetch_busy", lambda url, s, e, **k: [])
    client.get("/api/v1/me")
    me = user_row(db)
    me.calendar_url = "https://legacy.example/a.ics"
    db.commit()
    q = {"from": "2026-11-02T00:00:00Z", "to": "2026-11-03T00:00:00Z"}
    assert client.get("/api/v1/me/calendar/busy", params=q).status_code == 200
    assert user_row(db).calendar_url == "https://legacy.example/a.ics"


def test_sealed_url_without_key_unavailable(client, fake_fetch, settings_env):
    client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "other"})
    settings_env(CALENDAR_KEY="")
    r = client.get("/api/v1/me/calendar/busy", params={"from": "2026-11-02T00:00:00Z", "to": "2026-11-03T00:00:00Z"})
    assert (r.status_code, r.json()) == (503, {"detail": "CALENDAR_UNAVAILABLE"})


def test_url_never_in_responses_errors_or_logs(client, monkeypatch, caplog):
    url = "https://cal.example.com/MARKER-secret.ics"
    real = calendar.fetch_busy
    body = ics(vevent("k", ":20261103T100000Z", ":20261103T110000Z"))
    monkeypatch.setattr(calendar, "fetch_busy", functools.partial(real, transport=ok(body)))
    caplog.set_level(logging.DEBUG)
    q = {"from": "2026-11-02T00:00:00Z", "to": "2026-11-05T00:00:00Z"}
    texts = [client.put("/api/v1/me/calendar/source", json={"url": url, "provider": "google"}).text,
             client.get("/api/v1/me/calendar/busy", params=q).text, client.get("/api/v1/me").text]
    calendar._cache.clear()
    monkeypatch.setattr(calendar, "fetch_busy", functools.partial(real, transport=httpx.MockTransport(
        lambda r: httpx.Response(404))))
    error = client.get("/api/v1/me/calendar/busy", params=q)
    assert error.json() == {"detail": "CALENDAR_UNREACHABLE"}
    texts.append(error.text)
    assert all("MARKER" not in t for t in texts + [caplog.text])
    assert "calendar fetch user=" in caplog.text and "bytes=" in caplog.text and "download_ms=" in caplog.text
    assert "failed=CALENDAR_UNREACHABLE" in caplog.text


# --- Busy cache

@pytest.fixture
def counted(monkeypatch):
    calls = []

    def fetch(url, start, end, **k):
        calls.append((url, start, end))
        return [(START, START + timedelta(hours=1)), (utc(3, 10), utc(3, 11)), (utc(4, 10), utc(4, 11))]

    monkeypatch.setattr(calendar, "fetch_busy", fetch)
    return calls


def get_busy(client, a, b):
    r = client.get("/api/v1/me/calendar/busy", params={"from": a, "to": b})
    assert r.status_code == 200
    return [(s["start"], s["end"]) for s in r.json()]


def test_two_busy_calls_in_the_window_download_once(client, counted):
    client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "google"})
    counted.clear()  # the link downloads on its own
    assert len(get_busy(client, "2026-11-02T00:00:00Z", "2026-11-05T00:00:00Z")) == 3
    assert get_busy(client, "2026-11-03T10:30:00Z", "2026-11-04T00:00:00Z") == [
        ("2026-11-03T10:00:00Z", "2026-11-03T11:00:00Z")]
    # One download: the window from the start of today in Paris (UTC+1 in November) to +9 days.
    assert [(s, e) for _, s, e in counted] == [(datetime(2026, 11, 1, 23, tzinfo=timezone.utc),
                                               datetime(2026, 11, 10, 23, tzinfo=timezone.utc))]


def test_cache_expires_after_ten_minutes(client, counted, frozen_clock):
    client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "google"})
    counted.clear()
    get_busy(client, "2026-11-02T00:00:00Z", "2026-11-05T00:00:00Z")
    frozen_clock.now += timedelta(seconds=599)
    get_busy(client, "2026-11-02T00:00:00Z", "2026-11-05T00:00:00Z")
    assert len(counted) == 1
    frozen_clock.now += timedelta(seconds=2)
    get_busy(client, "2026-11-02T00:00:00Z", "2026-11-05T00:00:00Z")
    assert len(counted) == 2


def test_outside_the_window_fetched_directly(client, counted):
    client.put("/api/v1/me/calendar/source", json={"url": "https://x.example/a.ics", "provider": "google"})
    counted.clear()
    for _ in range(2):
        get_busy(client, "2026-11-09T00:00:00Z", "2026-11-12T00:00:00Z")
    assert [(s, e) for _, s, e in counted] == [(utc(9, 0), utc(12, 0))] * 2


def test_relink_and_unlink_drop_the_cache(client, counted):
    put = lambda url: client.put("/api/v1/me/calendar/source", json={"url": url, "provider": "google"})
    q = ("2026-11-02T00:00:00Z", "2026-11-05T00:00:00Z")
    put("https://x.example/a.ics")
    get_busy(client, *q)
    put("https://x.example/b.ics")
    get_busy(client, *q)
    client.delete("/api/v1/me/calendar/source")
    assert get_busy(client, *q) == []
    put("https://x.example/b.ics")
    get_busy(client, *q)
    busy_urls = [u for u, s, _ in counted if s.hour == 23]
    assert busy_urls == ["https://x.example/a.ics", "https://x.example/b.ics", "https://x.example/b.ics"]
