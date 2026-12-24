"""Public swimming at Výšinka from the operator's embedded Google calendars."""
import logging
import re
from datetime import datetime, time, timedelta
from urllib.parse import parse_qs, quote, urlsplit
from zoneinfo import ZoneInfo

from icalendar import Calendar
import recurring_ical_events

TZ = ZoneInfo("Europe/Prague")
MAIN = "Bazén Výšinka"
POOL_CALENDARS = {MAIN, "Bazén skupiny", "Bazén školy"}
SCHOOL_YEAR = "bqettkjududod4avmcdn83pc44@group.calendar.google.com"
PUBLIC = {"veřejnost", "veřejné plavání", "plavání pro veřejnost",
          "vánoční plavání pro veřejnost", "ranní plavání pro veřejnost"}


def local(value):
    if isinstance(value, datetime):
        return value.astimezone(TZ) if value.tzinfo else value.replace(tzinfo=TZ)
    return datetime.combine(value, time.min, TZ)


def combine(public, closures):
    merged = []
    for start, end in sorted(public):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    for start, end in closures:
        remaining = []
        for a, b in merged:
            if a < start:
                remaining.append([a, min(start, b)])
            if b > end:
                remaining.append([max(end, a), b])
        merged = remaining
    return [[a.strftime("%H:%M"), b.strftime("%H:%M")] for a, b in merged]


def programme(calendars, today, horizon=2):
    first = local(today)
    days = [first + timedelta(days=i) for i in range(horizon)]
    public, closures = [], []
    active = False
    for name, calendar in calendars.items():
        # Include neighbouring dates to distinguish an empty day from an expired feed.
        events = recurring_ical_events.of(calendar).between(first - timedelta(days=7), first + timedelta(days=9))
        for event in events:
            if event.get("STATUS") == "CANCELLED":
                continue
            title = " ".join(str(event.get("SUMMARY", "")).casefold().split())
            start, end = local(event.start), local(event.end)
            if re.match(r"^(?:bazén )?(?:zavřeno|uzavřen[oa]?|sanita|sanitace)\b", title):
                closures.append((start, end))
            elif title in PUBLIC or (name == MAIN and title == "ranní plavání"
                                     and start.weekday() in (0, 2)
                                     and (start.time(), end.time()) == (time(6, 30), time(7, 30))):
                if start.date() != end.date() or start >= end:
                    raise ValueError("Invalid public swimming interval")
                public.append((start, end))
                if name == MAIN:
                    active = True

    hours = {}
    for day in days:
        blocks = [(a, b) for a, b in public if a.date() == day.date()]
        closed = [(a, b) for a, b in closures if a < day + timedelta(days=1) and b > day]
        if active or blocks or any(a <= day and b >= day + timedelta(days=1) for a, b in closed):
            hours[day.date().isoformat()] = combine(blocks, closed)
    return hours


def read(embed, today, fetch):
    calendars = {}
    try:
        for ident in parse_qs(urlsplit(embed).query)["src"]:
            # The school holiday calendar does not establish pool closures.
            if ident == SCHOOL_YEAR:
                continue
            url = f"https://calendar.google.com/calendar/ical/{quote(ident, safe='')}/public/basic.ics"
            raw = fetch(url)
            if not raw or not raw.rstrip().endswith("END:VCALENDAR"):
                raise ValueError("Missing or incomplete calendar")
            calendar = Calendar.from_ical(raw)
            name = str(calendar.get("X-WR-CALNAME", ""))
            if name in POOL_CALENDARS:
                calendars[name] = calendar
        if set(calendars) != POOL_CALENDARS:
            raise ValueError("Missing pool calendar")
        return programme(calendars, today, horizon=7)
    except Exception as exc:
        logging.warning("Výšinka calendar unavailable: %s", exc)
        return {}
