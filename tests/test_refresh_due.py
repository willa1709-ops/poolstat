import io
import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

from scripts.refresh_due import PRAGUE, scheduled_refresh_due


class ScheduledRefreshTests(unittest.TestCase):
    def test_scheduled_refresh_deduplicates_only_complete_deployed_prague_snapshot(self):
        before = datetime(2026, 12, 11, 0, 10, tzinfo=PRAGUE)
        backup = datetime(2026, 12, 11, 8, 17, tzinfo=PRAGUE)
        current = {'generated_at': '2026-12-11T06:03:00+01:00', 'lane_feed_gaps': {}}
        previous = {'generated_at': '2026-12-10T23:50:00+01:00', 'lane_feed_gaps': {}}
        partial = {**current, 'lane_feed_gaps': {'jablonec': ['2026-12-12']}}
        missing = {**current, 'pools': [{'id': 'turnov-vysinka', 'calendar_hours': {}}]}
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'pools.json'
            for label, tracked, published, now, expected in (
                ('missed run across midnight', previous, previous, before, True),
                ('backup after previous day', previous, previous, backup, True),
                ('backup after successful primary', current, current, backup, False),
                ('retry after unreadable notice', dict(current, source_alert_count=1), dict(current, source_alert_count=1), backup, True),
                ('retry after calendar failure', missing, missing, backup, True),
                ('retry after partial primary', partial, partial, backup, True),
                ('retry after deployment failure', current, previous, backup, True),
                ('timestamp in the future', current, current, before, True),
                ('delay after successful backup', current, current, backup, False),
            ):
                with self.subTest(label=label):
                    path.write_text(json.dumps(tracked), encoding='utf-8')
                    with patch('scripts.refresh_due.urlopen', return_value=io.StringIO(json.dumps(published))):
                        self.assertEqual(scheduled_refresh_due(path, now=now), expected)
            with patch('scripts.refresh_due.urlopen', side_effect=URLError('network unavailable')):
                self.assertTrue(scheduled_refresh_due(path, now=backup))
