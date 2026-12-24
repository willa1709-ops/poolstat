const grid = document.querySelector('#grid');
const summary = document.querySelector('#summary');
const updated = document.querySelector('#updated');
const dataStatus = document.querySelector('#data-status');
const reload = document.querySelector('#reload');
const pageTitle = document.querySelector('#page-title');
const tabToday = document.querySelector('#tab-today');
const tabTomorrow = document.querySelector('#tab-tomorrow');
const visitTime = document.querySelector('#visit-time');
const timeNow = document.querySelector('#time-now');
let selectedTime = null;
try {
  const saved = localStorage.getItem('poolstat.visitTime');
  if (/^\d{2}:\d{2}$/.test(saved) && hhmmToMinutes(saved) !== null) selectedTime = saved;
} catch {}
function visitClock(clock, view) {
  const day = view === 'tomorrow' ? shiftedClock(clock, 1) : {...clock};
  if (selectedTime !== null) day.minutes = hhmmToMinutes(selectedTime);
  return day;
}
function clockText(clock) {
  return String(Math.floor(clock.minutes / 60)).padStart(2, '0') + ':' + String(clock.minutes % 60).padStart(2, '0');
}
function saveTime(value) {
  selectedTime = value;
  try {
    if (value === null) localStorage.removeItem('poolstat.visitTime');
    else localStorage.setItem('poolstat.visitTime', value);
  } catch {}
  if (currentData) renderData(currentData);
}
visitTime.addEventListener('input', () => visitTime.setCustomValidity(''));
visitTime.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.isComposing) {
    event.preventDefault();
    applyVisitTime();
  }
});
visitTime.addEventListener('change', applyVisitTime);

function applyVisitTime() {
  const raw = visitTime.value.trim();
  const digits = /^(\d{1,2}):(\d{2})$/.exec(raw) || /^(\d{2})(\d{2})$/.exec(raw);
  const normalized = digits ? digits[1].padStart(2, '0') + ':' + digits[2] : '';
  if (normalized && hhmmToMinutes(normalized) !== null) {
    visitTime.setCustomValidity('');
    visitTime.value = normalized;
    saveTime(normalized);
  } else {
    visitTime.setCustomValidity('Zadejte čas 00:00 až 23:59, například 14:30.');
    visitTime.reportValidity();
  }
}
timeNow.addEventListener('click', () => { visitTime.setCustomValidity(''); saveTime(null); });
let currentData = null;
let refreshFailed = false;
let currentView = 'today';

const preferredOrder = new Map([
  ['turnov-vysinka', 0],
  ['jablonec', 10],
  ['mb-stepanka', 20],
  ['mb-sokolovna', 30],
  ['jicin', 40],
  ['praha-hloubetin', 50],
]);

function sortedPools(pools) {
  return [...pools].sort((a, b) => {
    const aReconstruction = a.status === 'reconstruction';
    const bReconstruction = b.status === 'reconstruction';
    if (aReconstruction !== bReconstruction) return aReconstruction ? 1 : -1;

    const aOrder = preferredOrder.get(a.id) ?? 500;
    const bOrder = preferredOrder.get(b.id) ?? 500;
    if (aOrder !== bOrder) return aOrder - bOrder;

    return String(a.name || '').localeCompare(String(b.name || ''), 'cs');
  });
}


function pragueNow(timeZone = 'Europe/Prague') {
  const now = new Date();
  try {
    const fmt = new Intl.DateTimeFormat('en-GB', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23'
    });
    const parts = Object.fromEntries(
      fmt.formatToParts(now)
        .filter(p => p.type !== 'literal')
        .map(p => [p.type, p.value])
    );
    const weekdayMap = { Mon: 0, Tue: 1, Wed: 2, Thu: 3, Fri: 4, Sat: 5, Sun: 6 };
    return {
      date: `${parts.year}-${parts.month}-${parts.day}`,
      weekday: weekdayMap[parts.weekday],
      minutes: Number(parts.hour) * 60 + Number(parts.minute)
    };
  } catch {
    const jsDay = now.getDay();
    return {
      date: `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`,
      weekday: jsDay === 0 ? 6 : jsDay - 1,
      minutes: now.getHours() * 60 + now.getMinutes()
    };
  }
}

function hhmmToMinutes(value) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(value || '').trim());
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2]);
  if (h < 0 || h > 23 || min < 0 || min > 59) return null;
  return h * 60 + min;
}

function parseHoursText(text) {
  const re = /(\d{1,2}:\d{2})\s*[–-]\s*(\d{1,2}:\d{2})/g;
  const out = [];
  let match;
  while ((match = re.exec(String(text || ''))) !== null) out.push([match[1], match[2]]);
  return out;
}

function formatIntervals(intervals) {
  if (!intervals || !intervals.length) return '—';
  return intervals.map(([a, b]) => `${a}–${b}`).join(', ');
}

function shiftedClock(clock, days) {
  const parts = String(clock.date || '').split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) {
    return { date: clock.date, weekday: (clock.weekday + days + 7) % 7, minutes: clock.minutes };
  }
  const d = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + days));
  return {
    date: `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`,
    weekday: (clock.weekday + days + 7) % 7,
    minutes: clock.minutes
  };
}

function hoursOverride(p, clock) {
  const intervals = p.date_hours?.[clock.date];
  return Array.isArray(intervals) ? intervals : null;
}

function hoursWarning(p, clock) {
  if (hoursOverride(p, clock) !== null) return null;
  const exception = p.hours_exceptions?.[clock.date];
  if (exception?.kind === 'warning') return exception.message;
  if (p.date === clock.date && p.hours_uncertain) {
    return p.warning || 'Přesné hodiny ověřte ve zdroji.';
  }
  return null;
}

function scheduleForDay(p, clock) {
  if (p.status === 'reconstruction') return [];

  const override = hoursOverride(p, clock);
  if (override !== null) return override;

  const exception = p.hours_exceptions?.[clock.date];
  if (exception?.kind === 'hours' && Array.isArray(exception.intervals)) return exception.intervals;

  if (p.date === clock.date && p.public_hours_today) {
    const detected = parseHoursText(p.public_hours_today);
    if (detected.length || p.public_hours_today === '—') return detected;
  }
  if (p.weekly_hours && clock.weekday !== undefined) {
    const weekly = p.weekly_hours[String(clock.weekday)];
    if (Array.isArray(weekly)) return weekly;
  }

  return [];
}

function liveState(p, clock) {
  if (p.status === 'reconstruction') return { open: false, intervals: [] };
  const intervals = scheduleForDay(p, clock);
  if (hoursWarning(p, clock)) return { open: false, uncertain: true, intervals };
  for (const interval of intervals) {
    const start = hhmmToMinutes(interval[0]);
    const end = hhmmToMinutes(interval[1]);
    if (start === null || end === null) continue;
    if (clock.minutes >= start && clock.minutes < end) {
      return { open: true, intervals };
    }
  }
  return { open: false, intervals };
}

function stateFor(p, live) {
  if (p.status === 'reconstruction') return ['rekonstrukce', 'reconstruction'];
  if (live.uncertain) return ['aktuální hodiny nepotvrzené', 'unknown'];
  if (live.open) return ['otevřeno pro veřejnost', 'open'];
  return ['teď zavřeno', 'closed'];
}

function futureStateFor(p, live) {
  if (p.status === 'reconstruction') return ['rekonstrukce', 'reconstruction'];
  if (live.uncertain) return ['zítřejší hodiny nepotvrzené', 'unknown'];
  if (live.intervals.length) return ['veřejnost zítra', 'future'];
  return ['zítra zavřeno', 'closed'];
}

function laneLength(p) {
  const values = Array.isArray(p.lane_lengths_m) ? p.lane_lengths_m : [];
  if (!values.length) return '—';
  return values.map(v => `${String(v).replace('.', ',')} m`).join(' + ');
}

function laneCount(p, clock) {
  const days = p.lane_availability && p.lane_availability.days;
  const ranges = days && days[clock.date];
  if (!Array.isArray(ranges)) return null;

  for (const item of ranges) {
    const start = hhmmToMinutes(item.from);
    const end = item.to === '24:00' ? 1440 : hhmmToMinutes(item.to);
    if (start === null || end === null) continue;
    if (clock.minutes >= start && clock.minutes < end) {
      const count = p.lane_availability.source === 'isportsystem.cz' ? item.unbooked : item.free;
      return Number.isInteger(count) ? count : null;
    }
  }
  return null;
}

function lanes(p, live, clock, stale) {
  if (live.uncertain) return '?';
  if (p.status === 'reconstruction' || !live.open) return '0';
  if (stale) return '?';
  if (p.whole_pool_public) {
    const confirmed = hoursOverride(p, clock) !== null || p.hours_exceptions?.[clock.date]?.kind === 'hours';
    return confirmed ? String(p.total_lanes) : '?';
  }
  const current = laneCount(p, clock);
  return current === null ? '?' : String(current);
}

function node(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined && text !== null) el.textContent = String(text);
  return el;
}

function safeExternalUrl(raw) {
  if (!raw) return null;
  try {
    const u = new URL(raw);
    return u.protocol === 'https:' ? u.href : null;
  } catch {
    return null;
  }
}

function externalLink(label, rawUrl) {
  const href = safeExternalUrl(rawUrl);
  if (!href) return null;
  const a = node('a', '', label);
  a.href = href;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  return a;
}

function stat(label, value, options = {}) {
  const classes = ['stat'];
  if (options.primary) classes.push('stat-primary');
  const box = node('div', classes.join(' '));
  box.append(node('span', 'label', label));
  box.append(node('span', `value${options.unknown ? ' unknown' : ''}`, value));
  return box;
}

function detailsNote(text) {
  const details = node('details', 'details');
  details.append(node('summary', '', 'Podrobnosti'));
  details.append(node('p', 'note', text));
  return details;
}

function card(p, clock, view, stale, laneFeedGaps) {
  const isTomorrow = view === 'tomorrow';
  const targetClock = visitClock(clock, view);
  const targetLive = liveState(p, targetClock);
  const live = liveState(p, clock);
  const displayedLive = isTomorrow ? targetLive : live;
  const [label, cls] = isTomorrow ? futureStateFor(p, displayedLive) : stateFor(p, displayedLive);
  const article = node('article', 'card');

  const top = node('div', 'top');
  const heading = node('div');
  heading.append(node('div', 'city', p.city || ''));
  heading.append(node('h2', '', p.name || 'Neznámý bazén'));
  top.append(heading);
  top.append(node('span', `state ${cls}`, label));
  article.append(top);

  const { intervals, uncertain } = displayedLive;
  const opening = p.status === 'reconstruction'
    ? `plán ${p.expected_opening || 'neuveden'}`
    : formatIntervals(intervals);

  const stats = node('div', 'stats');
  stats.append(stat(uncertain ? 'Běžný rozvrh – nepotvrzený' : isTomorrow ? 'Zítra veřejnost' : 'Dnes veřejnost', opening, { primary: true }));

  function laneTitle(state) {
    if (p.whole_pool_public) return 'Dráhy pro veřejnost';
    if (state.open && p.lane_availability?.source === 'isportsystem.cz') return 'Dráhy bez rezervace';
    return 'Volné dráhy';
  }
  if (!isTomorrow) {
    const free = lanes(p, live, clock, stale);
    const laneLabel = p.total_lanes ? `${free} / ${p.total_lanes}` : free;
    stats.append(stat(`${laneTitle(live)} teď`, laneLabel, { unknown: free === '?' }));
  }

  if (isTomorrow || selectedTime !== null) {
    const free = lanes(p, targetLive, targetClock, stale);
    stats.append(stat(`${laneTitle(targetLive)} ${isTomorrow ? 'zítra ' : ''}v ${clockText(targetClock)}`,
      p.total_lanes ? `${free} / ${p.total_lanes}` : free, { unknown: free === '?' }));
  }

  stats.append(stat('Délka dráhy', laneLength(p)));
  article.append(stats);

  const warning = hoursWarning(p, isTomorrow ? targetClock : clock);
  if (warning) article.append(node('div', 'warning', warning));
  if (laneFeedGaps?.includes(targetClock.date)) {
    article.append(node('div', 'warning', 'Rozpis drah pro tento den není dostupný.'));
  }
  if (p.source_fetch_ok === false) {
    article.append(node('div', 'warning', 'Kontrola oficiálního zdroje se nezdařila; zobrazen je uložený pravidelný rozvrh.'));
  }
  const notice = p.official_notices?.[targetClock.date];
  const noticeLink = notice?.kind === 'hours' && !warning &&
    JSON.stringify(notice.intervals) === JSON.stringify(intervals)
    ? externalLink('Mimořádná otevírací doba ↗', notice.source_url) : null;
  if (p.notes || noticeLink) {
    const details = detailsNote(p.notes || '');
    if (noticeLink) details.append(noticeLink);
    article.append(details);
  }

  const links = node('div', 'links');
  const source = externalLink('Oficiální zdroj ↗', p.source_url);
  const updates = p.updates_url && p.updates_url !== p.source_url
    ? externalLink(`${p.updates_label || 'Aktuality'} ↗`, p.updates_url)
    : null;
  const primary = updates || (p.updates_url ? externalLink(`${p.updates_label || 'Aktuality'} ↗`, p.updates_url) : source);
  const laneSource = externalLink(`${p.lane_source_label || 'Rozpis drah'} ↗`, p.lane_source_url);
  if (primary) links.append(primary);
  if (source && primary !== source && (!p.updates_url || p.updates_url !== p.source_url)) links.append(source);
  if (laneSource) links.append(laneSource);
  if (links.childElementCount) article.append(links);

  return article;
}

function pill(text) {
  return node('span', 'pill', text);
}

function staleHours(generatedAt) {
  if (typeof generatedAt !== 'string') return null;
  const d = new Date(generatedAt);
  if (Number.isNaN(d.getTime())) return null;
  return (Date.now() - d.getTime()) / 3600000;
}

function setActiveTab(view) {
  const tomorrow = view === 'tomorrow';
  tabToday.classList.toggle('active', !tomorrow);
  tabTomorrow.classList.toggle('active', tomorrow);
  tabToday.setAttribute('aria-selected', String(!tomorrow));
  tabTomorrow.setAttribute('aria-selected', String(tomorrow));
  pageTitle.textContent = tomorrow ? 'Kde si zítra zaplavat?' : 'Kde si dnes zaplavat?';
}

function renderData(data) {
  if (!data || !Array.isArray(data.pools)) throw new Error('Neplatný formát dat');
  const clock = pragueNow(data.timezone || 'Europe/Prague');
  const pools = sortedPools(data.pools);
  const isTomorrow = currentView === 'tomorrow';
  if (document.activeElement !== visitTime) visitTime.value = selectedTime || clockText(clock);
  timeNow.setAttribute('aria-pressed', String(selectedTime === null));
  setActiveTab(currentView);
  const age = staleHours(data.generated_at);
  const stale = age === null || age > 30;
  grid.replaceChildren(...pools.map(p => card(p, clock, currentView, stale, data.lane_feed_gaps?.[p.id])));

  const reconstruction = pools.filter(p => p.status === 'reconstruction').length;

  if (isTomorrow) {
    const tomorrow = shiftedClock(clock, 1);
    const withPublic = pools.filter(p => !hoursWarning(p, tomorrow) && scheduleForDay(p, tomorrow).length > 0).length;
    summary.replaceChildren(
      pill(`${withPublic} se zítřejším časem pro veřejnost`),
      pill(`${pools.length} sledovaných míst`),
      pill(`${reconstruction} v rekonstrukci`)
    );
  } else {
    const open = pools.filter(p => liveState(p, clock).open).length;
    summary.replaceChildren(
      pill(`${open} právě otevřeno`),
      pill(`${pools.length} sledovaných míst`),
      pill(`${reconstruction} v rekonstrukci`)
    );
  }

  const warnings = [];
  if (refreshFailed) warnings.push('Načtení selhalo. Zobrazují se naposledy načtená data.');
  if (age !== null && stale) warnings.push(`Pozor, data jsou ${Math.floor(age)} h stará.`);
  const warningText = warnings.join(' ');
  if (dataStatus.textContent !== warningText) {
    dataStatus.replaceChildren(...(warningText ? [node('div', 'warning', warningText)] : []));
  }
  const d = new Date(data.generated_at);
  updated.textContent = age === null
    ? 'Čas aktualizace není známý'
    : `Poslední aktualizace: ${d.toLocaleString('cs-CZ', {timeZone: 'Europe/Prague'})} (pražský čas)`;
}

async function load() {
  grid.setAttribute('aria-busy', 'true');
  reload.disabled = true;
  reload.textContent = 'Načítám…';
  if (!currentData) grid.replaceChildren(node('article', 'card', 'Načítám…'));

  try {
    const dataUrl = new URL('./data/pools.json', document.baseURI);
    dataUrl.searchParams.set('ts', String(Date.now()));
    const r = await fetch(dataUrl, {
      cache: 'no-store',
      credentials: 'omit',
      referrerPolicy: 'no-referrer'
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();
    refreshFailed = false;
    renderData(data);
    currentData = data;
  } catch (e) {
    refreshFailed = true;
    if (currentData) {
      renderData(currentData);
    } else {
      const errorCard = node('article', 'card');
      errorCard.append(node('b', '', 'Data se nepodařilo načíst.'));
      errorCard.append(node('p', 'note', e instanceof Error ? e.message : 'Neznámá chyba'));
      grid.replaceChildren(errorCard);
    }
  } finally {
    grid.setAttribute('aria-busy', 'false');
    reload.disabled = false;
    reload.textContent = 'Načíst znovu';
  }
}

tabToday.addEventListener('click', () => {
  currentView = 'today';
  if (currentData) renderData(currentData);
});

tabTomorrow.addEventListener('click', () => {
  currentView = 'tomorrow';
  if (currentData) renderData(currentData);
});

reload.addEventListener('click', load);
load();

window.setInterval(() => {
  if (currentData) renderData(currentData);
}, 60000);
