"""Read the operator's weekly, colour-coded 25 m swimming timetable."""
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import logging
import re
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import pdfplumber
import requests

PAGE = "https://www.bazenhloubetin.eu/navstevni-doba/vnitrni-bazen/"
WEEK = "pondělí úterý středa čtvrtek pátek sobota neděle".split()


def plan_url(html):
    links = set()
    for anchor in BeautifulSoup(html, "html.parser").select("a[href]"):
        url = urljoin(PAGE, anchor["href"]).split("#")[0]
        parts = urlsplit(url)
        if (parts.scheme == "https" and parts.netloc in {"www.bazenhloubetin.eu", "bazenhloubetin.eu"}
                and parts.path.lower().endswith(".pdf")):
            links.add(url)
    if len(links) != 1:
        raise ValueError("Expected one official indoor pool PDF")
    return links.pop()


def download(url, headers):
    with requests.get(url, headers=headers, timeout=(5, 20), stream=True, allow_redirects=False) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_content(65536):
            content.extend(chunk)
            if len(content) > 5_000_000:
                raise ValueError("Oversized pool timetable")
        if not content.startswith(b"%PDF-"):
            raise ValueError("Expected PDF")
        return bytes(content)


def read_grid(words, rects):
    # Use label centres rather than absolute page coordinates.
    labels = [(w["text"].casefold(), (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2)
              for w in words]
    rows = sorted((y, name) for name, x, y in labels if name in "123456" and len(name) == 1)
    if [name for y, name in rows] != list("123456" * 7):
        raise ValueError("Incomplete lane grid")
    weekdays = sorted((y, name) for name, x, y in labels if name in WEEK and rows[0][0] < y < rows[-1][0])
    if [name for y, name in weekdays] != WEEK:
        raise ValueError("Unrecognised weekdays")
    for i, (y, _) in enumerate(weekdays):
        if not rows[6*i][0] < y < rows[6*i+5][0]:
            raise ValueError("Misaligned weekday")

    times = sorted((x, int(t.split(":")[0])*60 + int(t[-2:])) for t, x, y in labels
                   if y < rows[0][0] and re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d|24:00", t))
    if not times or len(times) % 2:
        raise ValueError("Missing time headers")
    columns = []
    for (x1, a), (x2, b) in zip(times[::2], times[1::2]):
        start, end = sorted((a, b))
        if x2 - x1 > 1 or end - start != 15 or (columns and columns[-1][2] != start):
            raise ValueError("Invalid quarter-hour columns")
        columns.append(((x1+x2)/2, start, end))

    fills = [r for r in rects if r["fill"] and r["width"] > 1 and r["height"] > 1]

    def colour(x, y):
        for r in reversed(fills):
            if r["x0"] <= x <= r["x1"] and r["top"] <= y <= r["bottom"]:
                return r["non_stroking_color"]
        return None

    colours = {colour(x, y) for name, x, y in labels if name == "veřejnost"}
    if len(colours) != 1 or None in colours:
        raise ValueError("Ambiguous public lane colour")
    public = colours.pop()
    if public in ((1, 1, 1), (0, 0, 0), 0, 1):
        raise ValueError("No distinct public lane colour")

    def clock(m):
        return f"{m // 60:02d}:{m % 60:02d}"

    week = []
    for i in range(7):
        slots = []
        for x, start, end in columns:
            count = sum(colour(x, y) == public for y, _ in rows[6*i:6*i+6])
            if not count:
                continue
            if slots and slots[-1]["free"] == count and slots[-1]["to"] == clock(start):
                slots[-1]["to"] = clock(end)
            else:
                slots.append({"from": clock(start), "to": clock(end), "free": count, "known_lanes": 6})
        week.append(slots)
    if not any(week):
        raise ValueError("Empty public schedule")
    return week


def feed(html, fetched_at, headers):
    if not html:
        return None
    try:
        url = plan_url(html)
        raw = download(url, headers)
        with pdfplumber.open(BytesIO(raw)) as pdf:
            if len(pdf.pages) != 1:
                raise ValueError("Expected a single timetable")
            page = pdf.pages[0]
            words = page.extract_words(line_dir_rotated="ltr", char_dir_rotated="btt")
            week = read_grid(words, page.rects)
    except Exception as exc:
        # Keep unrelated pools publishing even on malformed third-party PDFs.
        logging.warning("Hloubětín timetable unavailable: %s", exc)
        return None
    today = datetime.fromisoformat(fetched_at).astimezone(ZoneInfo("Europe/Prague")).date()
    return {"source": "bazenhloubetin.eu", "source_url": PAGE, "pdf_url": url,
            "pdf_sha256": sha256(raw).hexdigest(), "fetched_at": fetched_at,
            "days": {d.isoformat(): week[d.weekday()] for d in (today + timedelta(days=i) for i in range(7))}}
