from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from urllib.parse import urlparse
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

if __package__:
    from . import hloubetin, monitoring, notices, vysinka
    from .check_links import validate_config, validate_refresh
else:
    import hloubetin, monitoring, notices, vysinka
    from check_links import validate_config, validate_refresh

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "pools.json"
OUT = ROOT / "data" / "pools.json"
TZ = ZoneInfo("Europe/Prague")
UA = {"User-Agent": "BazenyOkoli/0.3 (+personal pool opening-hours aggregator)"}
MAX_HTML_BYTES = 2_000_000


def parse_hhmm(v: str) -> time:
    h, m = map(int, v.split(":"))
    return time(h, m)


def hhmm_minutes(v: str) -> int | None:
    try:
        h, m = map(int, v.split(":"))
        if h == 24 and m == 0:
            return 1440
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except Exception:
        pass
    return None


def interval_state(intervals, now: datetime):
    current = now.timetz().replace(tzinfo=None)
    for start_s, end_s in intervals:
        start, end = parse_hhmm(start_s), parse_hhmm(end_s)
        if start <= current < end:
            return True, f"{start_s}–{end_s}"
    return False, None


def fmt_intervals(intervals):
    return ", ".join(f"{a}–{b}" for a, b in intervals) if intervals else "—"


def fetch_html(url: str) -> str | None:
    """Fetch a normal HTTPS page, without credentials, with a strict size cap."""
    try:
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            return None
        host = parsed.hostname.lower()
        if host == "localhost" or host.endswith(".local"):
            return None

        with requests.get(
            url,
            headers=UA,
            timeout=(5, 20),
            stream=True,
            allow_redirects=True,
        ) as r:
            r.raise_for_status()
            chunks = []
            size = 0
            for chunk in r.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                size += len(chunk)
                if size > MAX_HTML_BYTES:
                    return None
                chunks.append(chunk)
            content = b"".join(chunks)
            encoding = r.encoding or "utf-8"
            return content.decode(encoding, errors="replace")
    except requests.RequestException:
        return None
    except Exception:
        return None


def detect_exception(pool, text: str | None, now: datetime):
    """Best-effort detection for the target local day, not the fetch day."""
    if not text:
        return None
    d = now.date()

    # Limit closure/hour interpretation to the dated announcement, not the whole page.
    range_re = re.compile(r"(\d{1,2})\s*\.\s*[–-]\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{4})")
    matches = []
    for match in range_re.finditer(text):
        try:
            start = date(int(match[4]), int(match[3]), int(match[1]))
            end = date(int(match[4]), int(match[3]), int(match[2]))
        except ValueError:
            continue
        if start <= d <= end:
            matches.append(match)
    single_re = re.compile(r"(?<![\d.])(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{4})(?!\d)")
    for match in single_re.finditer(text):
        try:
            if date(int(match[3]), int(match[2]), int(match[1])) == d:
                matches.append(match)
        except ValueError:
            continue
    candidates = []
    ambiguous = False
    for match in matches:
        fragment = text[match.end():match.end() + 240]
        next_dates = [m.start() for pattern in (single_re, range_re) if (m := pattern.search(fragment))]
        if next_dates:
            fragment = fragment[:min(next_dates)]
        fragment = fragment.lstrip(" :–-")
        closure = re.search(r"uzavřen|zavřen|odstávk|mimo provoz", fragment, re.I)
        # Only a self-contained, unqualified full-day closure for the pool
        # itself can set zero hours. Partial or unclear closures remain warnings.
        whole_day = re.match(
            r"(?:plavecký |sportovní )?bazén\s+(?:(?:bude|je)\s+)?(?:pro veřejnost\s+)?"
            r"(?:celý den\s+(?:uzavřen|zavřen)|(?:uzavřen|zavřen)\s+celý den)(?=\s*[.!]|\s*$)",
            fragment, re.I,
        )
        hours = re.search(r"(?:otevřeno|provozní doba)[^.!?]{0,60}?(\d{1,2})[.:](\d{2})\s*[–-]\s*(\d{1,2})[.:](\d{2})", fragment, re.I)
        if whole_day and not hours:
            candidates.append([])
        elif hours and not closure:
            start = f"{int(hours[1]):02d}:{hours[2]}"
            end = f"{int(hours[3]):02d}:{hours[4]}"
            sm, em = hhmm_minutes(start), hhmm_minutes(end)
            if sm is not None and em is not None and sm < em and em < 1440:
                candidates.append([[start, end]])
            else:
                ambiguous = True
        elif closure or re.search(r"změn[ayě]\s+provozu|omezení\s+provozu", fragment, re.I):
            ambiguous = True
    if not ambiguous and candidates and all(x == candidates[0] for x in candidates):
        return {"kind": "hours", "intervals": candidates[0]}
    if ambiguous or candidates:
        return {"kind": "warning", "message": "Oficiální web uvádí mimořádný provoz pro tento den. Přesné hodiny ověřte ve zdroji."}
    return None


def merge_timeline(items):
    merged = []
    for item in items:
        if (
            merged
            and merged[-1]["to"] == item["from"]
            and merged[-1]["free"] == item["free"]
            and merged[-1]["known_lanes"] == item["known_lanes"]
        ):
            merged[-1]["to"] = item["to"]
        else:
            merged.append(dict(item))
    return merged


JABLONEC = "https://sportjablonec.isportsystem.cz/?op=tab-id-20"
JICIN = "https://sport-jicin.isportsystem.cz/?op=tab-id-44"


def isport_slots(html, day, count, sport):
    """Read only the swimming grid. Phone-only cells mean no listed booking."""
    soup = BeautifulSoup(html, "html.parser")
    field = "unbooked" if sport == 44 else "free"
    marker = soup.select_one(f'.schemaTop [data-id_sport="{sport}"][data-date="{day}"]')
    if not marker:
        return []
    wrapper = marker.find_parent(class_="schemaTop").find_next_sibling()
    table = wrapper.select_one(f"table.schema_sport_{sport}") if wrapper else None
    if not table:
        return []
    headers = table.select("tr.times td")
    if not headers or any(h.get("colspan") != "2" for h in headers):
        return []
    start = hhmm_minutes(headers[0].get_text(strip=True))
    if start is None or start + len(headers) * 60 > 1440:
        return []
    if any(hhmm_minutes(h.get_text(strip=True)) != start + i * 60 for i, h in enumerate(headers)):
        return []

    rows = table.select('tr[class*="trSchemaLane_"]')
    if len(rows) != count:
        return []
    lanes = []
    for i, row in enumerate(rows, 1):
        if not row.th or row.th.get_text(strip=True) != f"Dráha {i}":
            return []
        lane = []
        for cell in row.find_all("td", recursive=False):
            span = cell.get("colspan", "1")
            if not re.fullmatch(r"[1-9][0-9]?", span) or cell.has_attr("rowspan"):
                return []
            classes = cell.get("class", [])
            if "booked" in classes:
                unbooked = 0
            elif sport == 20 and cell.get("title", "").endswith(" Vyhrazeno pro veřejnost"):
                unbooked = 1
            elif sport == 44 and "tdNoBooking" in classes and cell.get("title") == "Rezervace pouze telefonicky":
                unbooked = 1
            else:
                unbooked = None
            lane.extend([unbooked] * int(span))
        # Jablonec closes at the half hour on some days.
        if len(lane) != len(headers) * 2 and not (sport == 20 and len(lane) == len(headers) * 2 - 1):
            return []
        if lanes and len(lane) != len(lanes[0]):
            return []
        lanes.append(lane)

    def label(minutes):
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    slots = []
    for i, column in enumerate(zip(*lanes)):
        minute = start + i * 30
        if None in column:
            continue
        if not slots or slots[-1]["to"] != label(minute) or slots[-1][field] != sum(column):
            slots.append({"from": label(minute), field: sum(column), "known_lanes": count})
        slots[-1]["to"] = label(minute + 30)
    return slots


def isport_feed(url, count, fetched_at, horizon=7):
    sport = 44 if url == JICIN else 20
    endpoint = url.split("?")[0] + "ajax/ajax.schema.php"
    today = datetime.fromisoformat(fetched_at).astimezone(TZ).date()
    days = {}
    for offset in range(horizon):
        day = today + timedelta(days=offset)
        try:
            # Public date selector used by the iSport timetable.
            with requests.post(endpoint,
                               data=dict(id_sport=sport, day=day.day, month=day.month, year=day.year,
                                         event="changeDate", timetableWidth=1210),
                               headers=UA, timeout=(5, 20), stream=True, allow_redirects=False) as response:
                response.raise_for_status()
                html = bytearray()
                for chunk in response.iter_content(65536):
                    html.extend(chunk)
                    if len(html) > MAX_HTML_BYTES:
                        break
                if len(html) > MAX_HTML_BYTES:
                    continue
                slots = isport_slots(html.decode("utf-8"), day.isoformat(), count, sport)
                if slots:
                    days[day.isoformat()] = slots
        except (requests.RequestException, OSError, UnicodeError):
            continue
    if days:
        source = "isportsystem.cz" if sport == 44 else "sportjablonec.isportsystem.cz"
        return {"source": source, "source_url": url, "fetched_at": fetched_at, "days": days}
    return None


def parse_lane_feed(url, total_lanes, fetched_at):
    if url == hloubetin.PAGE and total_lanes == 6:
        return hloubetin.feed(fetch_html(url), fetched_at, UA)
    if url in (JICIN, JABLONEC):
        return isport_feed(url, total_lanes, fetched_at)
    raise ValueError(f"Unknown lane source: {url}")


def parse_mb_official_lane_feed(url: str, total_lanes: int | None, fetched_at: str):
    """Parse the official Mladá Boleslav 15-minute lane occupancy grid.

    The page renders each quarter-hour cell with a stable data-nbr and stores
    occupied cells in the hidden ds_week_data JSON. Cells not listed there are free.
    """
    if not total_lanes:
        return None

    html = fetch_html(url)
    if not html:
        return None

    try:
        soup = BeautifulSoup(html, "html.parser")
        data_el = soup.select_one(".ds_week_data")
        if not data_el:
            return None

        raw = data_el.get("value") or data_el.get_text()
        actions = json.loads(raw)
        occupied = set()
        for action in actions:
            for value in str(action.get("hours") or "").split(","):
                value = value.strip()
                if value.isdigit():
                    occupied.add(int(value))

        slots_by_day = {}
        for cell in soup.select("td.ds_td_item[data-nbr][data-draha][data-date][data-hour][data-min]"):
            try:
                nbr = int(cell.get("data-nbr"))
                lane = int(cell.get("data-draha"))
                ts = int(cell.get("data-date"))
                hour = int(cell.get("data-hour"))
                minute = int(cell.get("data-min"))
            except (TypeError, ValueError):
                continue

            if lane < 1 or lane > int(total_lanes):
                continue
            if not (0 <= hour <= 23 and minute in {0, 15, 30, 45}):
                continue

            day = datetime.fromtimestamp(ts, TZ).date().isoformat()
            key = hour * 60 + minute
            slots_by_day.setdefault(day, {}).setdefault(key, {})[lane] = nbr in occupied

        days = {}
        for day, by_minute in slots_by_day.items():
            timeline = []
            for minute in sorted(by_minute):
                lane_states = by_minute[minute]
                if len(lane_states) != int(total_lanes):
                    continue

                end = minute + 15
                timeline.append({
                    "from": f"{minute // 60:02d}:{minute % 60:02d}",
                    "to": "24:00" if end == 1440 else f"{end // 60:02d}:{end % 60:02d}",
                    "free": sum(1 for is_occupied in lane_states.values() if not is_occupied),
                    "known_lanes": len(lane_states),
                })

            if timeline:
                days[day] = merge_timeline(timeline)

        if not days:
            return None

        return {
            "source": urlparse(url).hostname or "bazenmb.cz",
            "source_url": url,
            "fetched_at": fetched_at,
            "days": days,
        }
    except Exception:
        return None


def free_lanes_at(lane_availability, now: datetime):
    if not lane_availability:
        return None
    ranges = lane_availability.get("days", {}).get(now.date().isoformat(), [])
    minute = now.hour * 60 + now.minute
    for item in ranges:
        start = hhmm_minutes(item.get("from", ""))
        end = hhmm_minutes(item.get("to", ""))
        if start is not None and end is not None and start <= minute < end:
            return item.get("free")
    return None


def main(output: Path | None = None, *, allow_missing_lanes=False, alerts=None, lanes_only=False, previous=None):
    output = output if output is not None else OUT
    pools = json.loads(CONFIG.read_text(encoding="utf-8"))
    validate_config(pools)
    now = datetime.now(TZ)
    fetched_at = now.isoformat(timespec="seconds")
    weekday = str(now.weekday())
    horizon = [now + timedelta(days=i) for i in range(7)]
    old = {p['id']: p for p in (previous or {}).get('pools', [])}
    daily_at = fetched_at
    if lanes_only:
        daily_at = previous.get('daily_at', previous['generated_at'])
        if datetime.fromisoformat(daily_at).astimezone(TZ).date() != now.date():
            raise ValueError('Hourly job requires a daily snapshot for today')
    result = []
    if alerts is None:
        alerts = []

    for pool in pools:
        def report(document, url, reason):
            if document in ("Plakát", "Sport Plus PDF"):
                item["document_error"] = True
            alerts.append({"pool": pool["id"], "name": f'{pool["city"]} – {pool["name"]}',
                           "document": document, "url": url, "reason": reason})

        item = {
            k: v
            for k, v in pool.items()
            if k not in {"check_urls", "lane_feed_url", "lane_feed_kind"}
        }
        item["fetched_at"] = fetched_at
        item["date"] = now.date().isoformat()

        if pool.get("status") == "reconstruction":
            item["source_fetch_ok"] = None
            item.update({
                "open_now": False,
                "public_hours_today": "uzavřeno – rekonstrukce",
                "current_public_block": None,
                "free_lanes_now": 0,
                "lane_data_status": "closed",
                "warning": None,
                "lane_availability": None,
            })
            result.append(item)
            continue

        intervals = pool.get("weekly_hours", {}).get(weekday, [])
        prior = old.get(pool['id'], {})
        overrides = pool.get("date_hours", {})
        if lanes_only:
            for field in ('source_fetch_ok', 'hours_exceptions', 'official_notices', 'calendar_hours', 'review_dates', 'document_error'):
                if field in prior:
                    item[field] = prior[field]
            detected = item['hours_exceptions']
        else:
            check_urls = list(pool.get("check_urls") or [pool["source_url"]])
            if pool.get("updates_url"):
                check_urls.append(pool["updates_url"])
            check_urls = list(dict.fromkeys(check_urls))
            pages = [BeautifulSoup(fetch_html(url) or "", "html.parser") for url in check_urls]
            fetched_texts = [page.get_text(" ", strip=True) for page in pages]
            valid_texts = [text for text in fetched_texts if text]
            text = " ".join(valid_texts) if valid_texts else None
            item["source_fetch_ok"] = len(valid_texts) == len(check_urls)

            detected = {}
            # Check each local date against the same downloaded pages.
            for day in horizon:
                key = day.date().isoformat()
                if key not in overrides and (exception := detect_exception(pool, text, day)):
                    detected[key] = exception
            official = notices.collect(pool, pages, now.date(), fetch_html, UA, report)
            item["official_notices"] = official
            for key, entry in official.items():
                if key not in overrides:
                    detected[key] = entry
            if pool["id"] == "turnov-vysinka":
                hours = vysinka.read(pool["lane_source_url"], now.date(), fetch_html)
                item["calendar_hours"] = hours
                for day in horizon:
                    key = day.date().isoformat()
                    if key in overrides or key in detected:
                        continue
                    if key in hours:
                        detected[key] = {"kind": "hours", "intervals": hours[key]}
                    else:
                        detected[key] = {"kind": "warning", "message":
                                         "Časy pro veřejnost se nepodařilo ověřit v kalendáři Výšinky."}
            item["hours_exceptions"] = detected
            monitoring.inspect_hours(item, prior, report)
        override = overrides.get(item["date"])
        exc = detected.get(item["date"])
        warning = None
        if override is not None:
            intervals = override
        elif exc and exc["kind"] == "hours":
            intervals = exc["intervals"]
        elif exc and exc["kind"] == "warning":
            warning = exc["message"]

        item["hours_uncertain"] = bool(warning)
        lane_availability = None
        if pool.get("lane_feed_url"):
            url = pool["lane_feed_url"]
            if lanes_only and url == hloubetin.PAGE:
                lane_availability = prior.get("lane_availability")
            elif lanes_only and url in (JICIN, JABLONEC):
                lane_availability = isport_feed(url, pool["total_lanes"], fetched_at, horizon=2)
                # Keep the morning forecast even when both near dates are closed.
                later = horizon[2].date().isoformat()
                old_feed = prior.get("lane_availability") or {}
                forecasts = {d: slots for d, slots in old_feed.get("days", {}).items() if d >= later}
                if forecasts:
                    if not lane_availability:
                        lane_availability = {**old_feed, "days": {}, "fetched_at": fetched_at}
                    lane_availability["days"].update(forecasts)
                    lane_availability["forecast_at"] = daily_at
            elif pool.get("lane_feed_kind") == "mb_official_grid":
                lane_availability = parse_mb_official_lane_feed(
                    pool["lane_feed_url"],
                    pool.get("total_lanes"),
                    fetched_at,
                )
            else:
                lane_availability = parse_lane_feed(
                    pool["lane_feed_url"],
                    pool.get("total_lanes"),
                    fetched_at,
                )

        if pool.get("lane_feed_url") == hloubetin.PAGE and not lane_availability:
            report("PDF drah", hloubetin.PAGE, "Nelze najít, stáhnout nebo přečíst týdenní PDF rozpis drah.")

        # A weekly plan does not establish lane counts on exceptional days.
        if lane_availability and lane_availability["source_url"] == hloubetin.PAGE:
            for day in horizon:
                key = day.date().isoformat()
                if key in overrides or key in detected:
                    lane_availability["days"].pop(key, None)

        open_now, block = interval_state(intervals, now)
        free = free_lanes_at(lane_availability, now) if open_now else 0
        if pool.get("whole_pool_public") and open_now and (override is not None or exc):
            free = pool["total_lanes"]
        if item["hours_uncertain"]:
            open_now, block, free = None, None, None

        item.update({
            "open_now": open_now,
            "public_hours_today": fmt_intervals(intervals),
            "current_public_block": block,
            "free_lanes_now": free,
            "lane_data_status": "unknown" if item["hours_uncertain"] or (open_now and free is None) else ("closed" if not open_now else "live"),
            "warning": warning,
            "lane_availability": lane_availability,
        })
        monitoring.record(item, prior, now)
        result.append(item)

    payload = {
        "generated_at": fetched_at,
        "daily_at": daily_at,
        "timezone": "Europe/Prague",
        "pools": result,
        "notice": "Počty vycházejí z rozpisů a rezervací. Na Výšince má veřejnost ve svých hodinách celý bazén."
    }
    if lanes_only and previous.get("source_alert_count"):
        payload["source_alert_count"] = previous["source_alert_count"]
    elif alerts:
        payload["source_alert_count"] = len(alerts)
    payload["lane_feed_gaps"] = validate_refresh(pools, payload, allow_missing_lanes=allow_missing_lanes)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent,
                                         prefix=f'.{output.name}.', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, output.stat().st_mode & 0o777 if output.exists() else 0o644)
        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(f"Wrote {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Fetch and atomically save a complete, validated pool snapshot.')
    parser.add_argument('--output', type=Path, help='Candidate output path; defaults to data/pools.json')
    parser.add_argument('--allow-missing-lanes', action='store_true',
                        help='Publish verified hours and lane schedules from the available sources')
    parser.add_argument('--report-alerts', action='store_true', help='Send document diagnostics to GitHub Actions')
    parser.add_argument('--lanes-only', action='store_true', help='Reuse daily hours and PDF, refresh dynamic grids')
    args = parser.parse_args()
    alerts = []
    try:
        main(args.output, allow_missing_lanes=args.allow_missing_lanes, alerts=alerts,
             lanes_only=args.lanes_only, previous=json.loads(OUT.read_text()) if OUT.exists() else {})
    finally:
        if args.report_alerts:
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
                print("alerts=" + json.dumps(alerts), file=stream)
