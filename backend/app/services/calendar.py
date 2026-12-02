"""Reading a user's calendar for busy slots, and writing the OptiSpace feed.

The URL comes from a user, so every hop is resolved here, checked as public, and then
requested on the verified IP: the Host header and the TLS SNI/certificate check keep the
hostname, and a second DNS answer can no longer redirect the connection.
"""
import ipaddress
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
from app.models import Reservation, Space
from app.models.enums import ReservationStatus

PARIS = ZoneInfo("Europe/Paris")
MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_S = 5


def _pin(url: str) -> tuple[httpx.URL, str, str]:
    """(URL on the verified IP, Host header, hostname) or CALENDAR_URL_INVALID."""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL:
        raise DomainError(422, "CALENDAR_URL_INVALID") from None
    if parsed.scheme == "webcal":
        parsed = parsed.copy_with(scheme="https")
    if parsed.scheme != "https" or not parsed.host:
        raise DomainError(422, "CALENDAR_URL_INVALID")
    try:
        infos = socket.getaddrinfo(parsed.host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        raise DomainError(502, "CALENDAR_UNREACHABLE") from None
    addresses = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos]
    # An IPv4-mapped IPv6 address is judged as the IPv4 address it wraps.
    addresses = [getattr(a, "ipv4_mapped", None) or a for a in addresses]
    if not addresses or not all(a.is_global for a in addresses):
        raise DomainError(422, "CALENDAR_URL_INVALID")
    host = f"[{parsed.host}]" if ":" in parsed.host else parsed.host
    host_header = host if parsed.port is None else f"{host}:{parsed.port}"
    return parsed.copy_with(host=str(addresses[0])), host_header, parsed.host


def _download(url: str, transport: httpx.BaseTransport | None) -> bytes:
    with httpx.Client(transport=transport, timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            pinned, host_header, hostname = _pin(url)
            try:
                with client.stream(
                    "GET", pinned, headers={"Host": host_header}, extensions={"sni_hostname": hostname},
                ) as response:
                    if response.is_redirect and "location" in response.headers:
                        url = urljoin(url.replace("webcal://", "https://", 1), response.headers["location"])
                        continue
                    if not response.is_success:
                        raise DomainError(502, "CALENDAR_UNREACHABLE")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise DomainError(502, "CALENDAR_UNREADABLE")
                    return bytes(body)
            except httpx.HTTPError:
                raise DomainError(502, "CALENDAR_UNREACHABLE") from None
    raise DomainError(502, "CALENDAR_UNREACHABLE")


def _utc(value: datetime) -> datetime:
    """Floating times (no zone) are read as Paris, the office's time."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=PARIS)
    return value.astimezone(timezone.utc)


def fetch_busy(
    url: str, start: datetime, end: datetime, *, transport: httpx.BaseTransport | None = None,
) -> list[tuple[datetime, datetime]]:
    """Busy slots of the iCalendar at `url` between `start` and `end`, sorted, aware UTC."""
    body = _download(url, transport)
    try:
        cal = icalendar.Calendar.from_ical(body)
        if cal.name != "VCALENDAR":
            raise ValueError("not a calendar")
        slots = []
        for event in recurring_ical_events.of(cal).between(start, end):
            if str(event.get("TRANSP", "")).upper() == "TRANSPARENT" or str(event.get("STATUS", "")).upper() == "CANCELLED":
                continue
            first, last = event.start, event.end
            if not isinstance(first, datetime):  # all-day events are dates
                continue
            slots.append((_utc(first), _utc(last if isinstance(last, datetime) else first)))
    except Exception:  # the parsers raise many types on foreign input
        raise DomainError(502, "CALENDAR_UNREADABLE") from None
    return sorted(slots)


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
