"""Child process of services.calendar.fetch_busy: iCalendar on stdin, busy spans as JSON on stdout.

Standalone on purpose (stdlib + icalendar + recurring_ical_events, no app import): foreign iCalendar can burn CPU
or memory in the parsers and in dateutil's rule walk, so the parent runs this under rlimits and a timeout.
Usage: python -I ical_worker.py <start ISO> <end ISO> <CPU seconds> <address space bytes>. Exit 1 on anything unreadable.
"""
import json
import os
import resource
import sys

if __name__ == "__main__":
    # Limits go on before icalendar is imported, so the parent needs no preexec_fn (unsafe in a threaded process).
    _cpu, _mem = int(sys.argv[3]), int(sys.argv[4])
    resource.setrlimit(resource.RLIMIT_CPU, (_cpu, _cpu))
    resource.setrlimit(resource.RLIMIT_AS, (_mem, _mem))
    os.nice(19)  # the API goes first on the pod's shared CPU

from datetime import datetime, time, timedelta, timezone  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

import icalendar  # noqa: E402
import recurring_ical_events  # noqa: E402

PARIS = ZoneInfo("Europe/Paris")
MAX_EVENTS = 5000
MAX_RECURRING = 200
MAX_RECURRENCE_AGE = timedelta(days=5 * 365)
SLOW_FREQ = {"SECONDLY", "MINUTELY", "HOURLY"}
BY_TIME = {"BYHOUR", "BYMINUTE", "BYSECOND"}


def aware(value) -> datetime:
    value = value if isinstance(value, datetime) else datetime.combine(value, time())
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def guarded(cal: icalendar.Calendar, start: datetime) -> icalendar.Calendar:
    """A clean copy: time zones plus the VEVENTs found at any depth (the expander walks recursively) whose
    recurrence is cheap. dateutil walks a rule from its DTSTART, so slow rules and old starts are dropped."""
    clean = icalendar.Calendar()
    for key, value in cal.items():
        clean[key] = value
    for zone in cal.walk("VTIMEZONE"):
        clean.add_component(zone)
    events = recurring = 0
    for event in cal.walk("VEVENT"):
        if events >= MAX_EVENTS:
            break
        try:
            event.start, event.end  # a malformed event is skipped, not fatal
            rules = event.get("RRULE")
            if rules is not None:
                rules = rules if isinstance(rules, list) else [rules]
                slow = any(set(map(str, r.get("FREQ", []))) & SLOW_FREQ or set(r) & BY_TIME for r in rules)
                if slow or aware(event["DTSTART"].dt) < start - MAX_RECURRENCE_AGE or recurring >= MAX_RECURRING:
                    continue
                recurring += 1
            event.subcomponents = [c for c in event.subcomponents if c.name == "VALARM"]
        except Exception:
            continue
        events += 1
        clean.add_component(event)
    return clean


def to_utc(value: datetime) -> datetime:
    """Floating times (no zone) are read as Paris, the office's time."""
    return (value if value.tzinfo else value.replace(tzinfo=PARIS)).astimezone(timezone.utc)


def main() -> None:
    start, end = datetime.fromisoformat(sys.argv[1]), datetime.fromisoformat(sys.argv[2])
    cal = icalendar.Calendar.from_ical(sys.stdin.buffer.read())
    if cal.name != "VCALENDAR":
        raise ValueError("not a calendar")
    slots = []
    for event in recurring_ical_events.of(guarded(cal, start)).between(start, end):
        if str(event.get("TRANSP", "")).upper() == "TRANSPARENT" or str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        first, last = event.start, event.end
        if not isinstance(first, datetime):  # all-day events are dates
            continue
        slots.append((to_utc(first), to_utc(last if isinstance(last, datetime) else first)))
    print(json.dumps([[s.isoformat(), e.isoformat()] for s, e in sorted(slots)]))


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        sys.exit(1)
