"""Dated operator notices. Only accept hours in the relevant pool section."""
import logging
import re
import subprocess
import unicodedata
from datetime import date, timedelta
from io import BytesIO
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from PIL import Image
import requests

SPORT_PLUS = 'https://www.sport-jicin.cz/sport-plus'
DATE = r'(?<!\d)(\d{1,2})\.\s*(\d{1,2})\.\s*(20\d\d)(?!\d)'
TIME = r'(\d{1,2})[:.,]([0-5]\d)'
SPAN = re.compile(TIME + r'\s*-\s*' + TIME)
MONTHS = 'ledna unora brezna dubna kvetna cervna cervence srpna zari rijna listopadu prosince'.split()


def normalize(text):
    text = unicodedata.normalize('NFKD', text.lower())
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return re.sub('[–—−]', '-', text).replace('\xa0', ' ')


def stamp(h, m):
    if int(h) > 23:
        raise ValueError('Invalid hour')
    return f'{int(h):02}:{m}'


def span(match):
    a, b = stamp(*match.group(1, 2)), stamp(*match.group(3, 4))
    if a >= b:
        raise ValueError('Invalid interval')
    return [a, b]


def row_date(match):
    d, m, y = map(int, match.groups()[:3])
    return date(y, m, d)


def sport_plus(text):
    """Stop at the end of the Aqua centrum table, before public skating."""
    rows = {}
    bounds = None
    for line in normalize(text).splitlines():
        if bounds is None:
            header = re.search(r'\bdatum\s+bazen\s+sauna\b', line)
            if header:
                positions = [line.index(word, header.start()) for word in ('datum', 'bazen', 'sauna')]
                bounds = ((positions[0]+positions[1])//2 + 2, (positions[1]+positions[2])//2 + 2)
            continue
        match = re.search(DATE, line)
        if not match or match.end() > bounds[0]:
            break
        value = line[slice(*bounds)].strip()
        if re.fullmatch(r'-{3,}', value):
            rows[row_date(match)] = []
        elif hours := SPAN.fullmatch(value):
            rows[row_date(match)] = [span(hours)]
    return rows


def dated_table(text, kind):
    """Read the first (pool) column only. Never shift left past a blank cell."""
    lines = normalize(text).splitlines()
    result = {}
    ready = kind != 'jablonec'
    for line in lines:
        if not ready:
            ready = bool(re.search(r'\bbazen\s+(?:atrakce|sauna)\b', line))
            continue
        match = re.search(DATE, line)
        if not match:
            continue
        try:
            day = row_date(match)
            tail = line[match.end():].strip()
            if kind == 'jablonec':
                tail = re.sub(r'^[a-z€]+[\s_-]+', '', tail)
                # A missing pool cell must not turn attraction hours into pool hours.
                if len(SPAN.findall(tail)) + tail.count('zavreno') < 2:
                    continue
            if re.match(r'^(?:zavreno\b|-{3,})', tail):
                result[day] = []
            elif first := SPAN.match(tail):
                if kind != 'jablonec' and SPAN.search(tail[first.end():]):
                    continue
                result[day] = [span(first)]
        except ValueError:
            continue
    return result


def mb_poster(text, kind):
    text = normalize(text)
    stepanka, sep, sokolovna = text.partition('sokolovna')
    if not sep or 'stepanka' not in stepanka:
        if (kind == 'mb-stepanka' and not sep and 'stepanka' in text or
                kind == 'mb-sokolovna' and sep and not stepanka.strip(' -\n')):
            return dated_table(text, kind)
        if kind != 'mb-sokolovna' or not sep:
            return {}
    period = re.search(DATE + r'\s*-\s*' + DATE + r'\s+zavreno\b', sokolovna)
    if not period:
        return {}
    start = row_date(period)
    end = date(*map(int, period.group(6, 5, 4)))
    if not 0 <= (end-start).days <= 60:
        return {}
    if kind == 'mb-sokolovna':
        return {start + timedelta(days=i): [] for i in range((end-start).days+1)}
    result = {}
    # The poster omits the year on December rows. Check both date and weekday.
    weekdays = ('po', 'ut', 'st', 'ct', 'pa', 'so', 'ne')
    for line in stepanka.replace('€t', 'ct').splitlines():
        m = re.search(r'\b(po|ut|st|ct|pa|so|ne)\s*(\d{1,2})[.,]\s*(\d{1,2})[.,]\s*(20\d\d)?\s*', line)
        if not m:
            continue
        month = int(m[3])
        day = date(int(m[4] or (start.year if month >= start.month else end.year)), month, int(m[2]))
        if weekdays[day.weekday()] != m[1] or not start <= day <= end:
            continue
        tail = line[m.end():]
        if tail.startswith('zavreno'):
            result[day] = []
        elif hours := SPAN.match(tail):
            result[day] = [span(hours)]
    return result


def article_hours(text, pool, day):
    text = ' '.join(normalize(text).split())
    for i, month in enumerate(MONTHS, 1):
        text = re.sub(r'(\d)\.\s*' + month + r'\s+(20\d\d)', rf'\g<1>.{i}.\2', text)
    normal = pool['weekly_hours'][str(day.weekday())]
    for match in re.finditer(DATE, text):
        if row_date(match) != day:
            continue
        rest = re.split(DATE, text[match.end():], maxsplit=1)[0].strip(' :')
        if pool['id'] == 'mb-stepanka' and re.search(r'25\s*m\b.{0,80}uzavren', text):
            if rest.startswith('cely den'):
                return []
            if closed := re.match(r'od\s+' + SPAN.pattern, rest):
                start, end = span(closed)
                return [[a, b] for left, right in normal
                        for a, b in ((left, min(right, start)), (max(left, end), right)) if a < b]
        if pool['id'] == 'praha-hloubetin':
            if re.match(r'(?:bude |je )?(?:nas )?areal (?:z technickych duvodu )?uzavren[.!]', rest):
                return []
        if pool['id'] == 'mb-sokolovna' and normal:
            limit = re.match(r'(?:bude )?(?:oteviraci doba v bazenu pro verejnost|pro verejnost otevreno) (od|do) ' + TIME, rest)
            if limit:
                t = stamp(limit[2], limit[3])
                if limit[1] == 'do':
                    return [[a, min(b, t)] for a, b in normal if a < t]
                return [[max(a, t), b] for a, b in normal if b > t]
        if pool['id'] == 'mb-stepanka' and not re.search(r'25\s*m\b|plavecky bazen', text):
            continue
        if SPAN.match(rest):
            slots = []
            while part := SPAN.match(rest):
                a, b = span(part)
                if slots and a < slots[-1][1]:
                    return None
                slots.append([a, b])
                rest = rest[part.end():].lstrip(' /|,')
            return slots
    return None


def binary(url, limit, headers):
    with requests.get(url, headers=headers, stream=True, timeout=(5, 20)) as r:
        r.raise_for_status()
        if urlsplit(r.url).netloc != urlsplit(url).netloc:
            raise ValueError('Unexpected notice host')
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf.extend(chunk)
            if len(buf) > limit:
                raise ValueError('Oversized notice')
        return bytes(buf)


def ocr(url, headers):
    raw = binary(url, 6_000_000, headers)
    with Image.open(BytesIO(raw)) as im:
        if im.width * im.height > 12000000:
            raise ValueError('Oversized poster')
    return subprocess.run(['tesseract', 'stdin', 'stdout', '-l', 'eng', '--psm', '6'],
                          input=raw, capture_output=True, check=True, timeout=20).stdout.decode()


def links(page, base, selector, attr):
    for tag in page.select(selector):
        url = urljoin(base, tag[attr])
        parts = urlsplit(url)
        if parts.scheme == 'https' and parts.netloc == urlsplit(base).netloc:
            yield url, tag.get_text(' ', strip=True)


def sources(pool, pages, fetch):
    kind = pool['id']
    base = pool['source_url']
    if kind == 'jicin':
        yield 'pdf', SPORT_PLUS, None
        return
    seen = set()
    for page in pages:
        if kind == 'praha-hloubetin':
            for article in page.select('article'):
                link = article.select_one('a[href*="/omezeni/"]')
                if link and urlsplit(link['href']).netloc == urlsplit(base).netloc:
                    yield 'text', link['href'], article.get_text(' ', strip=True)
            selector = '.elementor-location-popup img[src]'
        elif kind.startswith('mb-'):
            selector = '.pum-content img[src]'
        else:
            selector = None
        if selector:
            for url, _ in links(page, base, selector, 'src'):
                if url not in seen:
                    seen.add(url)
                    yield 'image', url, None
        if kind not in ('mb-stepanka', 'mb-sokolovna', 'jablonec'):
            continue
        for url, title in links(page, base, 'a[href]', 'href'):
            if url in seen or not re.search('oteviraci dob|zavody|uzavren|odstavk|zmena provozu', normalize(title)):
                continue
            if kind == 'jablonec' and '/bazen/aktuality/' not in url:
                continue
            if kind.startswith('mb-') and ('/oteviraci-doba/' in url or '#' in url):
                continue
            seen.add(url)
            if len(seen) > 8:
                break
            detail = BeautifulSoup(fetch(url) or '', 'html.parser')
            if kind == 'jablonec':
                for image, _ in links(detail, base, 'main .dw_typo img[src]', 'src'):
                    yield 'image', image, None
            elif body := detail.select_one('article .ds_text'):
                yield 'text', url, body.get_text(' ', strip=True)


def collect(pool, pages, today, fetch, headers):
    days = (today, today + timedelta(days=1))
    kind = pool['id']
    found = {}
    for fmt, url, text in sources(pool, pages, fetch):
        try:
            if fmt == 'pdf':
                raw = binary(url, 20_000_000, headers)
                text = subprocess.run(['pdftotext', '-layout', '-f', '2', '-l', '2', '-', '-'],
                                      input=raw, capture_output=True, check=True, timeout=20).stdout.decode()
                if 'aqua centr' not in normalize(text):
                    continue
                rows = sport_plus(text)
            elif fmt == 'image':
                text = ocr(url, headers)
                rows = mb_poster(text, kind) if kind.startswith('mb-') else dated_table(text, kind)
            else:
                rows = {day: article_hours(text, pool, day) for day in days}
            for day in days:
                if rows.get(day) is None:
                    continue
                key = day.isoformat()
                entry = {'kind': 'hours', 'intervals': rows[day], 'source_url': url}
                if key in found and found[key].get('intervals') != rows[day]:
                    entry = {'kind': 'warning', 'message': 'Oznámení provozovatele se liší. Ověřte prosím hodiny.'}
                found[key] = entry
        except (ValueError, OSError, requests.RequestException, subprocess.SubprocessError) as exc:
            logging.warning('Cannot read %s notice %s: %s', kind, url, exc)
    return found
