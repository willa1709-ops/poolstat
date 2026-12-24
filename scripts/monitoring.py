"""Cross-check dated hours and retain one observation per local hour."""
from datetime import timedelta


def minutes(clock):
    h, m = map(int, clock.split(':'))
    return h * 60 + m


def anomaly(slots, previous):
    if any(a < '05:00' or b > '23:00' for a, b in slots):
        return 'Čas leží mimo obvyklé rozmezí 05:00–23:00.'
    duration = sum(minutes(b) - minutes(a) for a, b in slots)
    if slots and not 30 <= duration <= 17 * 60:
        return 'Neobvykle krátký nebo dlouhý provoz pro veřejnost.'
    if previous is not None and (bool(slots) != bool(previous) or
            slots and max(abs(minutes(a) - minutes(b)) for a, b in
                          [(slots[0][0], previous[0][0]), (slots[-1][1], previous[-1][1])]) >= 240):
        return 'Oproti předchozímu rozpisu stejného dne se změnilo uzavření nebo čas alespoň o 4 hodiny.'
    return None


def inspect_hours(item, previous, report):
    exceptions = item['hours_exceptions']
    for day, entry in exceptions.items():
        if entry['kind'] != 'hours':
            continue
        before = previous.get('hours_exceptions', {}).get(day, {}).get('intervals')
        reason = anomaly(entry['intervals'], before)
        if reason:
            report('Neobvyklé hodiny', entry.get('source_url', item['source_url']), f'{day} – {reason}')
            item.setdefault('review_dates', []).append(day)


def record(pool, previous, now):
    if not pool.get('lane_source_url') or pool.get('whole_pool_public') or pool['id'] == 'praha-hloubetin':
        return
    start = (now.date() - timedelta(days=55)).isoformat()
    today = now.date().isoformat()
    history = {d: dict(values) for d, values in previous.get('lane_history', {}).items()
               if start <= d <= today}
    feed = pool.get('lane_availability') or {}
    if pool.get('open_now') and not pool.get('document_error') and today not in pool.get('review_dates', []) and feed.get('fetched_at') == pool['fetched_at']:
        clock = now.strftime('%H:%M')
        for slot in feed['days'].get(today, []):
            if slot['from'] <= clock < slot['to']:
                count = slot.get('free', slot.get('unbooked'))
                if type(count) is int and 0 <= count <= pool['total_lanes']:
                    history.setdefault(today, {})[clock[:2]] = count
                break
    pool['lane_history'] = history
