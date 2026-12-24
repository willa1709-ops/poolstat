"""Validate configuration and optionally the freshly generated publication payload."""
import argparse
import ipaddress
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
LINK_FIELDS = ('source_url', 'updates_url', 'lane_source_url')
LABEL_FIELDS = ('updates_label', 'lane_source_label')


def validate_url(value):
    if not isinstance(value, str) or not value or re.search(r'[\s\\\x00-\x1f]', value):
        raise ValueError(f'Invalid HTTPS URL: {value!r}')
    try:
        u = urlsplit(value)
        host = u.hostname
        if u.scheme != 'https' or not host or u.username is not None or u.password is not None:
            raise ValueError('HTTPS host required; credentials forbidden')
        _ = u.port
        try:
            ipaddress.ip_address(host)
        except ValueError:
            labels = host.encode('idna').decode().rstrip('.').split('.')
            if not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', x) for x in labels):
                raise ValueError('Invalid hostname')
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f'Invalid HTTPS URL: {value!r}') from exc


def validate_date_hours(ident, overrides):
    if not isinstance(overrides, dict):
        raise ValueError(f'{ident}: date_hours must be an object')
    for day, intervals in overrides.items():
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
            raise ValueError(f'{ident}: invalid date_hours date: {day!r}')
        datetime.strptime(day, '%Y-%m-%d')
        if not isinstance(intervals, list):
            raise ValueError(f'{ident}: invalid date_hours intervals for {day}')
        previous_end = '00:00'
        for interval in intervals:
            if (not isinstance(interval, list) or len(interval) != 2 or
                    not all(isinstance(t, str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t) for t in interval) or
                    not previous_end <= interval[0] < interval[1]):
                raise ValueError(f'{ident}: invalid date_hours interval for {day}: {interval!r}')
            previous_end = interval[1]


def validate_config(pools):
    if not isinstance(pools, list) or not pools:
        raise ValueError('Expected a nonempty pool list')
    seen = set()
    for pool in pools:
        ident = pool.get('id')
        if not isinstance(ident, str) or not ident.strip() or ident in seen:
            raise ValueError(f'Missing or duplicate pool ID: {ident!r}')
        seen.add(ident)
        validate_url(pool.get('source_url'))
        if 'date_hours' in pool:
            validate_date_hours(ident, pool['date_hours'])
        for field in (*LINK_FIELDS[1:], 'lane_feed_url'):
            if pool.get(field) is not None:
                validate_url(pool[field])
        if 'check_urls' in pool:
            if not isinstance(pool['check_urls'], list) or not pool['check_urls']:
                raise ValueError(f'{ident}: check_urls must be a nonempty list')
            for url in pool['check_urls']:
                validate_url(url)
        for label, url in zip(LABEL_FIELDS, LINK_FIELDS[1:]):
            if pool.get(label) is not None:
                if not isinstance(pool[label], str) or not pool[label].strip() or not pool.get(url):
                    raise ValueError(f'{ident}: {label} needs text and {url}')


def validate_payload(config, payload):
    pools = payload.get('pools')
    validate_config(pools)
    expected = {p['id']: p for p in config}
    if set(expected) != {p['id'] for p in pools}:
        raise ValueError('Published pool IDs differ from configuration')
    for pool in pools:
        for field in (*LINK_FIELDS, *LABEL_FIELDS, 'date_hours'):
            if pool.get(field) != expected[pool['id']].get(field):
                raise ValueError(f"{pool['id']}: published {field} differs from configuration")


def validate_refresh(config, payload, *, allow_missing_lanes=False):
    """Validate a fresh snapshot and return missing lane dates for each affected pool."""
    validate_payload(config, payload)
    if payload.get('timezone') != 'Europe/Prague':
        raise ValueError('Expected Europe/Prague timezone')
    generated = datetime.fromisoformat(payload['generated_at'])
    if generated.tzinfo is None:
        raise ValueError('generated_at must include a timezone')
    prague = ZoneInfo('Europe/Prague')
    now = datetime.now(prague)
    age = now.astimezone(generated.tzinfo) - generated
    if not -timedelta(minutes=5) <= age <= timedelta(hours=1):
        raise ValueError('Generated snapshot is not fresh')
    current_day = generated.astimezone(prague).date()
    if current_day != now.date():
        raise ValueError('Snapshot does not cover the current Prague date')
    today = current_day.isoformat()
    tomorrow = (current_day + timedelta(days=1)).isoformat()
    horizon = {(current_day + timedelta(days=i)).isoformat() for i in range(7)}
    daily_at = payload.get('daily_at', payload['generated_at'])
    daily = datetime.fromisoformat(daily_at)
    if not daily.tzinfo or daily.astimezone(prague).date() != current_day or daily > generated:
        raise ValueError('Missing current daily refresh')
    expected = {p['id']: p for p in config}
    gaps = {}
    for pool in payload['pools']:
        original = expected[pool['id']]
        if pool.get('weekly_hours') != original.get('weekly_hours'):
            raise ValueError(f"{pool['id']}: weekly schedule differs from configuration")
        if pool.get('fetched_at') != payload['generated_at'] or pool.get('date') != today:
            raise ValueError(f"{pool['id']}: inconsistent refresh timestamp")
        if original.get('status') == 'reconstruction':
            continue
        if pool.get('source_fetch_ok') is not True:
            raise ValueError(f"{pool['id']}: official source could not be fetched")
        for day, notice in pool.get('official_notices', {}).items():
            if day not in horizon:
                raise ValueError('Unexpected notice date')
            if notice.get('kind') == 'hours':
                validate_date_hours(pool['id'], {day: notice['intervals']})
                validate_url(notice['source_url'])
        exceptions = pool.get('hours_exceptions', {})
        if not isinstance(exceptions, dict) or set(exceptions) - horizon:
            raise ValueError(f"{pool['id']}: invalid hours exception dates")
        for day, exception in exceptions.items():
            if isinstance(exception, dict) and exception.get('kind') == 'hours':
                validate_date_hours(pool['id'], {day: exception.get('intervals')})
            elif not (isinstance(exception, dict) and exception.get('kind') == 'warning'
                      and isinstance(exception.get('message'), str) and exception['message'].strip()):
                raise ValueError(f"{pool['id']}: invalid hours exception for {day}")
        if pool['id'] == 'turnov-vysinka':
            hours = pool.get('calendar_hours', {})
            validate_date_hours(pool['id'], hours)
            if set(hours) - horizon:
                raise ValueError('Unexpected calendar date for Výšinka')
        # Výšinka has a public programme calendar, not a per-lane data feed.
        if not original.get('lane_feed_url'):
            continue
        lanes = pool.get('lane_availability')
        days = lanes.get('days') if isinstance(lanes, dict) else None
        overrides = original.get('date_hours', {})
        for day, label in ((today, 'today'), (tomorrow, 'tomorrow')):
            closed = overrides.get(day, exceptions.get(day, {}).get('intervals')) == []
            slots = days.get(day) if isinstance(days, dict) else None
            if not closed and not slots:
                if not allow_missing_lanes:
                    raise ValueError(f"{pool['id']}: {label}'s configured lane feed is unavailable ({day})")
                gaps.setdefault(pool['id'], []).append(day)
        if lanes is None:
            continue
        if not isinstance(days, dict):
            raise ValueError(f"{pool['id']}: invalid lane feed days")
        stamp = daily_at if pool['id'] == 'praha-hloubetin' else payload['generated_at']
        if lanes.get('fetched_at') != stamp or lanes.get('source_url') != original['lane_feed_url']:
            raise ValueError(f"{pool['id']}: lane feed provenance differs from configuration")
        for day, slots in days.items():
            if not isinstance(slots, list):
                raise ValueError(f"{pool['id']}: invalid lane slots for {day}")
            datetime.strptime(day, '%Y-%m-%d')
            previous_end = 0
            for slot in slots:
                def minutes(value):
                    if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d|24:00', value):
                        raise ValueError(f"Invalid lane time: {value!r}")
                    hours, minute = map(int, value.split(':'))
                    return hours * 60 + minute
                start, end = minutes(slot['from']), minutes(slot['to'])
                if not previous_end <= start < end <= 1440:
                    raise ValueError(f"{pool['id']}: invalid or overlapping lane intervals")
                count = slot.get('unbooked' if lanes.get('source') == 'isportsystem.cz' else 'free')
                if slot['known_lanes'] != original['total_lanes'] or type(count) is not int or not 0 <= count <= original['total_lanes']:
                    raise ValueError(f"{pool['id']}: invalid lane count")
                previous_end = end
    return gaps


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path)
    parser.add_argument('--require-live', action='store_true', help='Require a complete, fresh snapshot from every configured source')
    parser.add_argument('--allow-missing-lanes', action='store_true',
                        help='Allow missing lane dates and verify they are identified in the snapshot')
    args = parser.parse_args()
    if args.allow_missing_lanes and not args.require_live:
        parser.error('--allow-missing-lanes needs --require-live')
    if args.require_live and not args.data:
        parser.error('--require-live needs --data')
    config = json.loads((ROOT / 'config/pools.json').read_text(encoding='utf-8'))
    validate_config(config)
    if args.data:
        payload = json.loads(args.data.read_text(encoding='utf-8'))
        if args.require_live:
            gaps = validate_refresh(config, payload, allow_missing_lanes=args.allow_missing_lanes)
            if args.allow_missing_lanes and payload.get('lane_feed_gaps') != gaps:
                raise ValueError('Snapshot lane feed gaps differ from validation')
            for pool_id, days in gaps.items():
                print(f'Missing lane data for {pool_id}: {", ".join(days)}')
        else:
            validate_payload(config, payload)
    print(f'Configured links valid for {len(config)} pools')


if __name__ == '__main__':
    main()
