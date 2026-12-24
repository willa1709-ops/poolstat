from __future__ import annotations

import argparse
import hashlib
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
    from .check_links import validate_config, validate_refresh
else:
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


def fetch_text(url: str) -> str | None:
    html = fetch_html(url)
    if not html:
        return None
    try:
        return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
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


def isport_feed(url, count, fetched_at):
    sport = 44 if url == JICIN else 20
    endpoint = url.split("?")[0] + "ajax/ajax.schema.php"
    today = datetime.fromisoformat(fetched_at).astimezone(TZ).date()
    days = {}
    for day in (today, today + timedelta(days=1)):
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


HLOUBETIN_PAGE = "https://www.bazenhloubetin.eu/navstevni-doba/vnitrni-bazen/"
HLOUBETIN_PDF = "https://www.bazenhloubetin.eu/wp-content/uploads/2026/09/Hloubetin-bazen-plan-26-27.pdf"
PLAN_SHA256 = "a47241dff998ee68cb90505d5dee30e59f2df2a863414006ec839c783ac0c3ba"

# Counts of blue public lanes in the verified 2026/27 plan, Monday first.
# Each pair gives a change of count at the indicated time, until 22:00.
PUBLIC_LANES = (
    "06:00=6 08:00=0 12:30=6 14:00=4 15:00=6 16:00=0 20:00=5 21:00=6",
    "06:00=6 06:15=5 07:30=6 08:00=0 12:30=6 16:00=0 18:00=5 21:00=6",
    "06:00=6 06:15=5 07:30=6 08:00=0 12:30=6 14:00=3 15:00=0 18:00=6 18:15=5 19:45=6 20:00=5 21:00=6",
    "06:00=6 06:30=5 07:30=6 08:00=0 12:30=6 14:00=4 15:00=6 16:00=0 18:00=6 19:00=3 21:00=6",
    "06:00=6 08:00=0 12:30=6 13:00=5 15:00=0 18:00=6",
    "10:00=6 21:00=0",
    "10:00=6 18:00=5 19:00=6 19:30=5 20:30=6 21:00=0",
)


def current_plan(url):
    page = fetch_html(HLOUBETIN_PAGE)
    if not page or not BeautifulSoup(page, "html.parser").find("a", href=url):
        return False
    try:
        with requests.get(url, headers=UA, timeout=(5, 20), stream=True) as response:
            response.raise_for_status()
            digest = hashlib.sha256()
            size = 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > MAX_HTML_BYTES:
                    return False
                digest.update(chunk)
            return digest.hexdigest() == PLAN_SHA256
    except requests.RequestException:
        return False


def hloubetin_feed(url, fetched_at):
    if not current_plan(url):
        return None
    today = datetime.fromisoformat(fetched_at).astimezone(TZ).date()
    days = {}
    for day in (today, today + timedelta(days=1)):
        changes = [pair.split("=") for pair in PUBLIC_LANES[day.weekday()].split()]
        changes.append(("22:00", "0"))
        days[day.isoformat()] = [
            {"from": start, "to": end, "free": int(value), "known_lanes": 6}
            for (start, value), (end, _) in zip(changes, changes[1:]) if value != "0"
        ]
    return {"source": "bazenhloubetin.eu", "source_url": url, "fetched_at": fetched_at, "days": days}


def parse_lane_feed(url, total_lanes, fetched_at):
    if url == HLOUBETIN_PDF and total_lanes == 6:
        return hloubetin_feed(url, fetched_at)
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


def main(output: Path | None = None, *, allow_missing_lanes=False):
    output = output if output is not None else OUT
    pools = json.loads(CONFIG.read_text(encoding="utf-8"))
    validate_config(pools)
    now = datetime.now(TZ)
    fetched_at = now.isoformat(timespec="seconds")
    weekday = str(now.weekday())
    result = []

    for pool in pools:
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
        check_urls = list(pool.get("check_urls") or [pool["source_url"]])
        if pool.get("updates_url"):
            check_urls.append(pool["updates_url"])
        check_urls = list(dict.fromkeys(check_urls))
        fetched_texts = [fetch_text(url) for url in check_urls]
        valid_texts = [text for text in fetched_texts if text]
        text = " ".join(valid_texts) if valid_texts else None
        item["source_fetch_ok"] = len(valid_texts) == len(check_urls)

        overrides = pool.get("date_hours", {})
        detected = {}
        # Reuse the official pages we already fetched. Check local calendar
        # dates independently; the next public day is not an extra 24-hour feed.
        for day in (now, now + timedelta(days=1)):
            key = day.date().isoformat()
            if key not in overrides and (exception := detect_exception(pool, text, day)):
                detected[key] = exception
        item["hours_exceptions"] = detected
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
            if pool.get("lane_feed_kind") == "mb_official_grid":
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

        # A weekly plan does not establish lane counts on exceptional days.
        if lane_availability and lane_availability["source_url"] == HLOUBETIN_PDF:
            for day in (now, now + timedelta(days=1)):
                key = day.date().isoformat()
                if key in overrides or key in detected:
                    lane_availability["days"].pop(key, None)

        open_now, block = interval_state(intervals, now)
        free = free_lanes_at(lane_availability, now) if open_now else 0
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
        result.append(item)

    payload = {
        "generated_at": fetched_at,
        "timezone": "Europe/Prague",
        "pools": result,
        "notice": "Volné dráhy se zobrazí jen tam, kde má každá dráha pro daný čas explicitní stav. Chybějící data se neodhadují."
    }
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
    args = parser.parse_args()
    main(args.output, allow_missing_lanes=args.allow_missing_lanes)
