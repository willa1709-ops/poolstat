"""Decide whether a scheduled run can skip an already published refresh."""
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

PRAGUE = ZoneInfo('Europe/Prague')
PUBLISHED = 'https://willa1709-ops.github.io/poolstat/data/pools.json'


def can_skip_refresh(tracked, published, now):
    if not isinstance(tracked, dict) or tracked != published or tracked.get('lane_feed_gaps') != {}:
        return False
    if tracked.get('source_alert_count'):
        return False
    for pool in tracked.get('pools', []):
        if pool.get('id') == 'turnov-vysinka' and len(pool.get('calendar_hours', {})) != 2:
            return False
    try:
        generated = datetime.fromisoformat(tracked['generated_at'])
    except (KeyError, TypeError, ValueError):
        return False
    return (generated.tzinfo is not None
            and generated <= now
            and generated.astimezone(PRAGUE).date() == now.astimezone(PRAGUE).date())


def scheduled_refresh_due(path, *, now):
    try:
        tracked = json.loads(path.read_text(encoding='utf-8'))
        with urlopen(f'{PUBLISHED}?ts={time.time_ns()}', timeout=10) as response:
            published = json.load(response)
    except (OSError, ValueError):
        return True
    return not can_skip_refresh(tracked, published, now)


if __name__ == '__main__':
    due = scheduled_refresh_due(Path(sys.argv[1]), now=datetime.now(PRAGUE))
    print('true' if due else 'false')
