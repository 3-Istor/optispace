"""Reading a user's calendar for busy slots, and writing the OptiSpace feed.

The URL comes from a user, so every hop is resolved here, checked as public, and then
requested on the verified IP: the Host header and the TLS SNI/certificate check keep the
hostname, and a second DNS answer can no longer redirect the connection.
"""
import asyncio
import hashlib
import ipaddress
import json
import logging
import secrets
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
import icalendar
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import get_settings
from app.errors import DomainError
from app.models import AppUser, Reservation, Space
from app.models.enums import ReservationStatus

MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT_S = 5
WORKER = Path(__file__).with_name("ical_worker.py")
WORKER_CPU_S = 3  # the bomb guard
WORKER_TIMEOUT_S = 8  # wall clock: the child shares the pod's 500m CPU, so 3 s of CPU can take longer
# Measured peak of the child on a 2 MB calendar (about 25k events): 82 MB resident. The pod has 256Mi.
WORKER_MEMORY = 128 * 1024 * 1024
# ponytail: one child at a time keeps a worst case (~82 MB) inside the pod; raise with the memory limit.
_workers = threading.BoundedSemaphore(1)
# DNS runs here, not in asyncio's default executor, whose shutdown would wait for a stuck lookup.
_dns = ThreadPoolExecutor(max_workers=4)
NAT64 = ipaddress.ip_network("64:ff9b::/96")
COMPATIBLE = ipaddress.ip_network("::/96")
PARIS = ZoneInfo("Europe/Paris")
LEGACY = ("https://", "webcal://")  # plaintext stored before the key existed; a Fernet token starts with gAAAAA
CACHE_TTL = timedelta(seconds=600)
CACHE_DAYS = 9
# ponytail: per-pod memory cache, share it (DB/Redis) if replicas > 1 matter
_cache: dict = {}  # user_id: (url_hash, window_start, window_end, spans, expires_at)
_cache_lock = threading.Lock()
log = logging.getLogger(__name__)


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
        infos = await asyncio.get_running_loop().run_in_executor(
            _dns, lambda: socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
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


def _expand(body: bytes, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Parse and expand in a child process: foreign iCalendar can burn CPU or memory in the parsers and in
    dateutil's rule walk, and the process boundary also keeps icalendar's process-wide time zone cache out of
    the backend. One child at a time."""
    if not _workers.acquire(timeout=WORKER_TIMEOUT_S):
        raise DomainError(502, "CALENDAR_UNREACHABLE")
    try:
        try:
            done = subprocess.run(
                [sys.executable, "-I", str(WORKER), start.isoformat(), end.isoformat(), str(WORKER_CPU_S), str(WORKER_MEMORY)],
                input=body, capture_output=True, timeout=WORKER_TIMEOUT_S, env={},
            )
            if done.returncode != 0:
                raise ValueError("worker failed")
            return [(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in json.loads(done.stdout)]
        except (subprocess.TimeoutExpired, ValueError, OSError):  # includes bad JSON
            raise DomainError(502, "CALENDAR_UNREADABLE") from None
    finally:
        _workers.release()


def _log_failed(user, code, began) -> None:
    log.warning("calendar fetch user=%s failed=%s download_ms=%d", user, code, (time.perf_counter() - began) * 1000)


def fetch_busy(
    url: str, start: datetime, end: datetime, *, transport: httpx.AsyncBaseTransport | None = None, user=None,
) -> list[tuple[datetime, datetime]]:
    """Busy slots of the iCalendar at `url` between `start` and `end`, sorted, aware UTC.
    Sync on purpose (routes are sync, so this runs in a worker thread): one deadline covers DNS, every hop,
    headers and body."""
    began = time.perf_counter()
    try:
        body = asyncio.run(asyncio.wait_for(_download(url, transport), TIMEOUT_S))
    except TimeoutError:
        _log_failed(user, "CALENDAR_UNREACHABLE", began)
        raise DomainError(502, "CALENDAR_UNREACHABLE") from None
    except DomainError as e:
        _log_failed(user, e.code, began)
        raise
    downloaded = time.perf_counter()
    spans = _expand(body, start, end)
    # WARNING: root logging stays at WARNING on the platform. Never the URL: it is a read key to the calendar.
    log.warning("calendar fetch user=%s bytes=%d download_ms=%d parse_ms=%d", user, len(body),
                (downloaded - began) * 1000, (time.perf_counter() - downloaded) * 1000)
    return spans


def cached_busy(user_id, url: str, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """fetch_busy, with one download per user covering [start of today in Paris, +9 days) for CACHE_TTL."""
    now = clock.now()
    window_start = now.astimezone(PARIS).replace(hour=0, minute=0, second=0, microsecond=0)
    window_start, window_end = (window_start.astimezone(timezone.utc),
                                (window_start + timedelta(days=CACHE_DAYS)).astimezone(timezone.utc))
    if not window_start <= start < end <= window_end:
        return fetch_busy(url, start, end, user=user_id)
    url_hash = hashlib.sha256(url.encode()).hexdigest()
    with _cache_lock:
        entry = _cache.get(user_id)
    if entry and entry[:3] == (url_hash, window_start, window_end) and now < entry[4]:
        spans = entry[3]
    else:
        spans = fetch_busy(url, window_start, window_end, user=user_id)
        with _cache_lock:
            _cache[user_id] = (url_hash, window_start, window_end, spans, now + CACHE_TTL)
    return [(s, e) for s, e in spans if s < end and e > start]


def forget(user_id) -> None:
    with _cache_lock:
        _cache.pop(user_id, None)


def _cipher() -> Fernet:
    try:
        return Fernet(get_settings().calendar_key.get_secret_value().encode())
    except (ValueError, TypeError):
        raise DomainError(503, "CALENDAR_UNAVAILABLE") from None


def seal_url(url: str) -> str:
    return _cipher().encrypt(url.encode()).decode()


def stored_url(user: AppUser) -> str:
    """The user's calendar URL. Legacy plaintext is sealed in place when a key is set; the caller commits."""
    value = user.calendar_url
    if value.lower().startswith(LEGACY):
        if get_settings().calendar_key.get_secret_value():
            user.calendar_url = seal_url(value)
        return value
    try:
        return _cipher().decrypt(value.encode()).decode()
    except InvalidToken:
        raise DomainError(503, "CALENDAR_UNAVAILABLE") from None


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
