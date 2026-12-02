"""Reading a user's calendar for busy slots, and writing the OptiSpace feed.

The URL comes from a user, so every hop is resolved here, checked as public, and then
requested on the verified IP: the Host header and the TLS SNI/certificate check keep the
hostname, and a second DNS answer can no longer redirect the connection.
"""
import asyncio
import hashlib
import ipaddress
import secrets
import socket
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
import icalendar
import recurring_ical_events
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import DomainError
from app.models import AppUser, Reservation, Space
from app.models.enums import ReservationStatus

PARIS = ZoneInfo("Europe/Paris")
MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_S = 5
MAX_RECURRING = 200
MAX_RECURRENCE_AGE = timedelta(days=5 * 365)
SLOW_FREQ = {"SECONDLY", "MINUTELY", "HOURLY"}
BY_TIME = {"BYHOUR", "BYMINUTE", "BYSECOND"}
NAT64 = ipaddress.ip_network("64:ff9b::/96")
COMPATIBLE = ipaddress.ip_network("::/96")


def _public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            address = address.ipv4_mapped
        elif address in NAT64:  # judged as the embedded IPv4 address
            address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        elif address in COMPATIBLE:  # deprecated ::a.b.c.d form
            return False
    return address.is_global and not address.is_multicast


async def _pin(url: str) -> tuple[str, httpx.URL, str, str]:
    """(normalised https URL, URL on the verified IP, Host header, hostname) or CALENDAR_URL_INVALID."""
    try:
        parsed = httpx.URL(url)
        if parsed.scheme.lower() == "webcal":
            parsed = parsed.copy_with(scheme="https")
        host = parsed.raw_host.decode("ascii")
    except (httpx.InvalidURL, UnicodeError):
        raise DomainError(422, "CALENDAR_URL_INVALID") from None
    if parsed.scheme.lower() != "https" or not host or parsed.port not in (None, 443):
        raise DomainError(422, "CALENDAR_URL_INVALID")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise DomainError(502, "CALENDAR_UNREACHABLE") from None
    addresses = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos]
    if not addresses or not all(_public(a) for a in addresses):
        raise DomainError(422, "CALENDAR_URL_INVALID")
    host_header = f"[{host}]" if ":" in host else host
    return str(parsed), parsed.copy_with(host=str(addresses[0])), host_header, host


async def _download(url: str, transport: httpx.AsyncBaseTransport | None) -> bytes:
    headers = {"Accept-Encoding": "identity"}  # no compression: the size cap counts what is parsed
    async with httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            url, pinned, host_header, hostname = await _pin(url)
            try:
                async with client.stream(
                    "GET", pinned, headers={**headers, "Host": host_header}, extensions={"sni_hostname": hostname},
                ) as response:
                    if response.is_redirect and "location" in response.headers:
                        url = urljoin(url, response.headers["location"])
                        continue
                    if not response.is_success:
                        raise DomainError(502, "CALENDAR_UNREACHABLE")
                    body = bytearray()
                    async for chunk in response.aiter_raw():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise DomainError(502, "CALENDAR_UNREADABLE")
                    return bytes(body)
            except httpx.HTTPError:
                raise DomainError(502, "CALENDAR_UNREACHABLE") from None
    raise DomainError(502, "CALENDAR_UNREACHABLE")


def _guarded(cal: icalendar.Calendar, start: datetime) -> icalendar.Calendar:
    """A clean copy: time zones plus the VEVENTs found at any depth (the expander walks recursively) whose
    recurrence is cheap. dateutil walks a rule from its DTSTART, so slow rules and old starts are dropped."""
    clean = icalendar.Calendar()
    for key, value in cal.items():
        clean[key] = value
    for zone in cal.walk("VTIMEZONE"):
        clean.add_component(zone)
    recurring = 0
    for event in cal.walk("VEVENT"):
        rules = event.get("RRULE")
        if rules is not None:
            rules = rules if isinstance(rules, list) else [rules]
            first = event.get("DTSTART").dt
            first = first if isinstance(first, datetime) else datetime.combine(first, datetime.min.time())
            first = first if first.tzinfo else first.replace(tzinfo=timezone.utc)
            slow = any(set(map(str, r.get("FREQ", []))) & SLOW_FREQ or set(r) & BY_TIME for r in rules)
            if slow or first < start - MAX_RECURRENCE_AGE or recurring >= MAX_RECURRING:
                continue
            recurring += 1
        event.subcomponents = [c for c in event.subcomponents if c.name == "VALARM"]
        clean.add_component(event)
    return clean


def _utc(value: datetime) -> datetime:
    """Floating times (no zone) are read as Paris, the office's time."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=PARIS)
    return value.astimezone(timezone.utc)


def fetch_busy(
    url: str, start: datetime, end: datetime, *, transport: httpx.AsyncBaseTransport | None = None,
) -> list[tuple[datetime, datetime]]:
    """Busy slots of the iCalendar at `url` between `start` and `end`, sorted, aware UTC.
    Sync on purpose (routes are sync, so this runs in a worker thread): one deadline covers DNS, every hop,
    headers and body."""
    try:
        body = asyncio.run(asyncio.wait_for(_download(url, transport), TIMEOUT_S))
    except TimeoutError:
        raise DomainError(502, "CALENDAR_UNREACHABLE") from None
    try:
        cal = icalendar.Calendar.from_ical(body)
        if cal.name != "VCALENDAR":
            raise ValueError("not a calendar")
        slots = []
        for event in recurring_ical_events.of(_guarded(cal, start)).between(start, end):
            if str(event.get("TRANSP", "")).upper() == "TRANSPARENT" or str(event.get("STATUS", "")).upper() == "CANCELLED":
                continue
            first, last = event.start, event.end
            if not isinstance(first, datetime):  # all-day events are dates
                continue
            slots.append((_utc(first), _utc(last if isinstance(last, datetime) else first)))
    except Exception:  # the parsers raise many types on foreign input
        raise DomainError(502, "CALENDAR_UNREADABLE") from None
    return sorted(slots)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_feed_token(db: Session, user: AppUser) -> str:
    """Replaces the user's token; only the hash is kept, so the raw token is shown once."""
    token = secrets.token_urlsafe(32)
    user.feed_token_hash = token_hash(token)
    db.commit()
    return token


def user_for_token(db: Session, token: str) -> AppUser | None:
    return db.scalar(select(AppUser).where(AppUser.feed_token_hash == token_hash(token))) if token else None


def build_feed(db: Session, user_id, now: datetime) -> bytes:
    cal = icalendar.Calendar()
    cal.add("PRODID", "-//OptiSpace//FR")
    cal.add("VERSION", "2.0")
    cal.add("X-WR-CALNAME", "OptiSpace")
    rows = db.execute(
        select(Reservation, Space).join(Space, Space.id == Reservation.space_id).where(
            Reservation.user_id == user_id,
            Reservation.status != ReservationStatus.CANCELLED,
            Reservation.start_at >= now - timedelta(days=30),
            Reservation.start_at <= now + timedelta(days=90),
        ).order_by(Reservation.start_at)
    )
    for reservation, space in rows:
        event = icalendar.Event()
        event.add("UID", f"{reservation.id}@optispace")
        event.add("DTSTAMP", now)
        event.add("DTSTART", reservation.start_at.astimezone(timezone.utc))
        event.add("DTEND", (reservation.released_at or reservation.end_at).astimezone(timezone.utc))
        event.add("SUMMARY", f"OptiSpace · {space.name}")
        event.add("LOCATION", f"Étage {space.floor}")
        cal.add_component(event)
    return cal.to_ical()
