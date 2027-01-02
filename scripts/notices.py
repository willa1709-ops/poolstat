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
WEEKDAYS = ('po', 'ut', 'st', 'ct', 'pa', 'so', 'ne')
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


def jicin_hours(text, weekly, days):
    rows = sport_plus(text)
    # The last session and the first one back are both open.
    pause = re.search(
        r'\b(\d{1,2})\.\s*(\d{1,2})\.\s*(20\d\d)?\s*-\s*posledni kondicni plavani,?'
        r'\s+opet zaciname\s+' + DATE, normalize(text))
    if pause:
        try:
            end = date(*map(int, pause.group(6, 5, 4)))
            month = int(pause[2])
            start = date(int(pause[3] or end.year - (month > end.month)), month, int(pause[1]))
        except ValueError:
            return rows
        for day in days:
            if day not in rows and start < day < end and (end-start).days <= 60:
                normal = weekly[str(day.weekday())]
                if normal[:1] == [['06:00', '08:00']]:
                    rows[day] = normal[1:]
    return rows


def hloubetin_day(lines, index, match):
    """Repair a wrong month only inside an unambiguous three-day sequence."""
    day = row_date(match)
    weekday = lines[index][:match.start()].strip().replace('€t', 'ct')
    if weekday not in WEEKDAYS or WEEKDAYS[day.weekday()] == weekday:
        return day
    if 0 < index < len(lines) - 1:
        before = re.search(DATE, lines[index-1])
        after = re.search(DATE, lines[index+1])
        if before and after:
            candidate = row_date(before) + timedelta(days=1)
            if (candidate == row_date(after) - timedelta(days=1)
                    and (candidate.year, candidate.day) == (day.year, day.day)
                    and WEEKDAYS[candidate.weekday()] == weekday):
                return candidate
    raise ValueError('Inconsistent weekday')


def vysinka_poster(text, url):
    # The Christmas poster omits years. Anchor December to the upload year.
    upload = re.search(r'/uploads/(20\d\d)/(?:11|12)/', urlsplit(url).path)
    text = normalize(text)
    if not upload or not re.search(r'verejne\s+plavan[if]', text):
        return {}
    rows = {}
    for line in text.splitlines():
        match = re.match(r'^\W*(\d{1,2})\.\s*(12|0?1)\.\s+(.+)', line)
        if not match:
            continue
        month = int(match[2])
        tail = match[3]
        try:
            day = date(int(upload[1]) + (month == 1), month, int(match[1]))
            if re.fullmatch(r'zav[rfi]eno\b[\W_]*[a-z]?[\W_]*', tail):
                rows[day] = []
            elif hours := SPAN.match(tail):
                rest = tail[hours.end():].strip()
                # Tesseract reads the light beside the time as "oan" on the Výšinka poster.
                # Keep rejecting other trailing words (courses, extra intervals).
                if rest == 'oan' or re.fullmatch(r'(?:ve[rf]ejnost(?:, kurzy nejsou)?)?\s*[a-z0-9]?', rest):
                    rows[day] = [span(hours)]
        except ValueError:
            continue
    return rows


def dated_table(text, kind):
    """Read the first (pool) column only. Never shift left past a blank cell."""
    lines = normalize(text).splitlines()
    result = {}
    ready = kind != 'jablonec'
    for index, line in enumerate(lines):
        if not ready:
            ready = bool(re.search(r'\bbazen\s+(?:atrakce|sauna)\b', line))
            continue
        match = re.search(DATE, line)
        if not match:
            continue
        try:
            day = hloubetin_day(lines, index, match) if kind == 'praha-hloubetin' else row_date(match)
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
    for line in stepanka.replace('€t', 'ct').splitlines():
        m = re.search(r'\b(po|ut|st|ct|pa|so|ne)\s*(\d{1,2})[.,]\s*(\d{1,2})[.,]\s*(20\d\d)?\s*', line)
        if not m:
            continue
        month = int(m[3])
        day = date(int(m[4] or (start.year if month >= start.month else end.year)), month, int(m[2]))
        if WEEKDAYS[day.weekday()] != m[1] or not start <= day <= end:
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
                for url, _ in links(article, base, 'a[href]', 'href'):
                    path = urlsplit(url).path.rstrip('/')
                    if '/omezeni/' not in path or url in seen:
                        continue
                    seen.add(url)
                    yield 'article', url, article.get_text(' ', strip=True)
                    break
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
        if kind not in ('mb-stepanka', 'mb-sokolovna', 'jablonec', 'turnov-vysinka'):
            continue
        for url, title in links(page, base, 'a[href]', 'href'):
            if url in seen or not re.search('oteviraci dob|zavody|uzavren|odstavk|zmena provozu', normalize(title)):
                continue
            if kind == 'turnov-vysinka' and not all(
                    word in urlsplit(url).path for word in ('vanoc', 'oteviraci', 'vysinka')):
                continue
            if kind == 'jablonec' and '/bazen/aktuality/' not in url:
                continue
            if kind.startswith('mb-') and ('/oteviraci-doba/' in url or '#' in url):
                continue
            seen.add(url)
            if len(seen) > 8:
                break
            detail = BeautifulSoup(fetch(url) or '', 'html.parser')
            if kind in ('jablonec', 'turnov-vysinka'):
                selector = 'main .dw_typo img[src]' if kind == 'jablonec' else '.type-attachment img[src]'
                images = list(links(detail, base, selector, 'src'))
                if not images and 'oteviraci' in normalize(title + url):
                    yield 'missing', url, None
                for image, _ in images:
                    yield 'image', image, None
            elif body := detail.select_one('article .ds_text'):
                yield 'text', url, body.get_text(' ', strip=True)


def document_problem(kind, text, rows, days):
    """Check all parsed dates before selecting today and tomorrow."""
    normalized = normalize(text)
    if kind == 'jicin':
        if 'aqua centr' not in normalized:
            return 'Na druhé straně Sport Plus chybí oddíl Aqua centra.'
        # Ordinary issues may carry no special timetable.
        if not rows and not re.search(r'vanoc|provozni doba|oteviraci doba|datum\s+bazen', normalized):
            return None
    if not rows:
        return 'Nepodařilo se rozpoznat žádné datum s provozní dobou.'
    for day in days:
        if day not in rows and min(rows) < day < max(rows):
            return f'V rozpisu chybí čitelný řádek pro {day}.'
    return None


def collect(pool, pages, today, fetch, headers, report=None):
    days = [today + timedelta(days=i) for i in range(7)]
    kind = pool['id']
    found = {}

    def warn(url, reason):
        logging.warning('Cannot read %s notice %s: %s', kind, url, reason)
        if report:
            report('Sport Plus PDF' if kind == 'jicin' else 'Plakát', url, reason)

    for fmt, url, text in sources(pool, pages, fetch):
        try:
            if fmt == 'missing':
                warn(url, 'V oznámení o otevírací době nelze najít plakát.')
                continue
            if fmt == 'pdf':
                raw = binary(url, 20_000_000, headers)
                text = subprocess.run(['pdftotext', '-layout', '-f', '2', '-l', '2', '-', '-'],
                                      input=raw, capture_output=True, check=True, timeout=20).stdout.decode()
                rows = jicin_hours(text, pool['weekly_hours'], days) if 'aqua centr' in normalize(text) else {}
            elif fmt == 'image':
                text = ocr(url, headers)
                if (kind == 'jablonec' and 'bazen' not in normalize(text)
                        and re.search(r'(?m)^\s*sauna\s*$', normalize(text))):
                    continue
                if kind == 'turnov-vysinka':
                    rows = vysinka_poster(text, url)
                elif kind.startswith('mb-'):
                    rows = mb_poster(text, kind)
                else:
                    rows = dated_table(text, kind)
            else:
                rows = {day: article_hours(text, pool, day) for day in days}
                if fmt == 'article':
                    try:
                        detail = BeautifulSoup(fetch(url) or '', 'html.parser')
                        body = (detail.select_one('.elementor-widget-theme-post-content, .entry-content')
                                or detail.select_one('article') or detail.select_one('main'))
                        content = body.get_text(' ', strip=True) if body else ''
                    except (ValueError, OSError, requests.RequestException):
                        content = ''
                    if content:
                        for day in days:
                            hours = article_hours(content, pool, day)
                            if hours is not None:
                                rows[day] = hours
                    else:
                        logging.warning('Cannot read %s, using article preview', url)
            if fmt in ('pdf', 'image') and (problem := document_problem(kind, text, rows, days)):
                warn(url, problem)
            for day in days:
                if rows.get(day) is None:
                    continue
                key = day.isoformat()
                entry = {'kind': 'hours', 'intervals': rows[day], 'source_url': url}
                if key in found and found[key].get('intervals') != rows[day]:
                    entry = {'kind': 'warning', 'message': 'Oznámení provozovatele se liší. Ověřte prosím hodiny.'}
                found[key] = entry
        except (ValueError, OSError, Image.DecompressionBombError, requests.RequestException, subprocess.SubprocessError) as exc:
            if fmt in ('pdf', 'image'):
                warn(url, f'Dokument nelze stáhnout nebo přečíst ({type(exc).__name__}).')
            else:
                logging.warning('Cannot read %s notice %s: %s', kind, url, exc)
    return found
