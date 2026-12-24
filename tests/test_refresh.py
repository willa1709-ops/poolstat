import copy
import json
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from scripts import update_data
from scripts.check_links import validate_refresh


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.notices = self.enterContext(patch.object(update_data.notices, 'collect', return_value={}))
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name) / 'pools.json'
        self.original = Path('data/pools.json').read_bytes()
        self.output.write_bytes(self.original)
        self.config = json.loads(Path('config/pools.json').read_text())
        self.mocks = self.enterContext(ExitStack())
        self.now = datetime(2026, 12, 10, 12, tzinfo=update_data.TZ)
        for module in ('scripts.update_data', 'scripts.check_links'):
            clock = self.mocks.enter_context(patch(f'{module}.datetime', wraps=datetime))
            clock.now.return_value = self.now
        self.mocks.enter_context(patch.object(update_data, 'fetch_html', return_value='Official pool programme'))
        self.calendar = self.mocks.enter_context(patch.object(update_data.vysinka, "read", return_value={}))
        self.feed = self.mocks.enter_context(patch.object(update_data, 'parse_lane_feed', side_effect=self.lane_feed))
        self.mocks.enter_context(patch.object(update_data, 'parse_mb_official_lane_feed', side_effect=self.lane_feed))

    @staticmethod
    def lane_feed(url, count, fetched_at):
        today = datetime.fromisoformat(fetched_at).date()
        return {
            'source': 'test', 'source_url': url, 'fetched_at': fetched_at,
            'days': {
                (today + timedelta(days=offset)).isoformat(): [
                    {'from': '06:00', 'to': '24:00', 'free': count, 'known_lanes': count}
                ] for offset in (0, 1)
            },
        }

    def generate(self):
        update_data.main(self.output)
        return json.loads(self.output.read_text())

    def assert_original_preserved(self):
        self.assertEqual(self.output.read_bytes(), self.original)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_dated_notices_override_weekly_hours_for_both_tabs(self):
        def collect(pool, *args):
            if pool['id'] != 'mb-stepanka':
                return {}
            return {day: {'kind': 'hours', 'intervals': slots, 'source_url': pool['source_url']}
                    for day, slots in [('2026-12-10', [['08:30', '14:00']]), ('2026-12-11', [])]}
        self.notices.side_effect = collect
        pool = next(p for p in self.generate()['pools'] if p['id'] == 'mb-stepanka')
        self.assertEqual(pool['public_hours_today'], '08:30–14:00')
        self.assertTrue(pool['open_now'])
        self.assertEqual(pool['hours_exceptions']['2026-12-11']['intervals'], [])

    def test_turnov_calendar_replaces_weekly_hours_for_both_days(self):
        self.calendar.return_value = {'2026-12-10': [], '2026-12-11': [['14:00', '20:00']]}
        pool = self.generate()['pools'][0]
        self.assertEqual(pool['public_hours_today'], '—')
        self.assertEqual(pool['hours_exceptions']['2026-12-11']['intervals'], [['14:00', '20:00']])
        self.assertIsNone(pool['lane_availability'])
        self.calendar.return_value = {'2026-12-10': [['11:00', '13:00']]}
        self.assertEqual(self.generate()['pools'][0]['free_lanes_now'], 4)
        self.calendar.return_value = {}
        self.assertIsNone(self.generate()['pools'][0]['free_lanes_now'])
        self.assertTrue(self.generate()['pools'][0]['hours_uncertain'])

    def test_complete_refresh_and_calendar_without_lane_feed(self):
        payload = self.generate()
        validate_refresh(self.config, payload)
        active = [p for p in payload['pools'] if p.get('status') != 'reconstruction']
        self.assertEqual(len(active), 6)
        self.assertTrue(all(p['source_fetch_ok'] for p in active))
        self.assertIsNone(active[0]['lane_availability'])
        self.assertEqual(sum(bool(p['lane_availability']) for p in active), 5)

    def test_reads_both_local_days_and_keeps_warnings_separate(self):
        day = self.now.date()
        next_day = day + timedelta(days=1)
        today, tomorrow = day.isoformat(), next_day.isoformat()
        today_text, tomorrow_text = (d.strftime('%d.%m.%Y') for d in (day, next_day))
        notices = {
            'bazen-vysinka': f'{today_text}: otevřeno 10:00–21:00. {tomorrow_text}: bazén bude celý den zavřen.',
            'sportjablonec': f'{tomorrow_text}: uzavřen bazén od 7:00 do 15:00.',
        }

        def fetch(url):
            return next((notice for key, notice in notices.items() if key in url), 'Regular programme')

        with patch.object(update_data, 'fetch_html', side_effect=fetch):
            payload = self.generate()
        pools = {p['id']: p for p in payload['pools']}
        self.assertEqual({d: pools['turnov-vysinka']['hours_exceptions'][d] for d in (today, tomorrow)}, {
            today: {'kind': 'hours', 'intervals': [['10:00', '21:00']]},
            tomorrow: {'kind': 'hours', 'intervals': []},
        })
        self.assertEqual(pools['jablonec']['hours_exceptions'][tomorrow]['kind'], 'warning')
        self.assertFalse(pools['jablonec']['hours_uncertain'])
        pools['turnov-vysinka']['hours_exceptions']['2020-01-01'] = {'kind': 'hours', 'intervals': []}
        with self.assertRaisesRegex(ValueError, 'invalid hours exception dates'):
            validate_refresh(self.config, payload)

    def test_confirmed_closure_does_not_require_a_lane_schedule_for_that_day(self):
        day = self.now.date()
        next_day = day + timedelta(days=1)
        for closed_days in ((day,), (next_day,), (day, next_day)):
            with self.subTest(closed_days=closed_days):
                notice = ' '.join(
                    f'{date:%d.%m.%Y}: plavecký bazén bude uzavřen celý den.'
                    for date in closed_days
                )

                def fetch(url):
                    return notice if 'sportjablonec' in url else 'Regular programme'

                def feed(url, count, updated):
                    result = self.lane_feed(url, count, updated)
                    if 'jablonec' in url:
                        for date in closed_days:
                            del result['days'][date.isoformat()]
                        if not result['days']:
                            return None
                    return result

                self.feed.side_effect = feed
                with patch.object(update_data, 'fetch_html', side_effect=fetch):
                    payload = self.generate()
                pool = next(p for p in payload['pools'] if p['id'] == 'jablonec')
                for date in closed_days:
                    self.assertEqual(pool['hours_exceptions'][date.isoformat()]['intervals'], [])
                if day in closed_days:
                    self.assertEqual(pool['public_hours_today'], '—')
                    self.assertEqual(pool['free_lanes_now'], 0)

    def test_today_closed_does_not_exempt_open_tomorrow(self):
        notice = f'{self.now:%d.%m.%Y}: plavecký bazén bude uzavřen celý den.'

        def fetch(url):
            return notice if 'sportjablonec' in url else 'Regular programme'

        def feed(url, count, updated):
            return None if 'jablonec' in url else self.lane_feed(url, count, updated)

        self.feed.side_effect = feed
        with patch.object(update_data, 'fetch_html', side_effect=fetch):
            with self.assertRaisesRegex(ValueError, "jablonec: tomorrow's configured lane feed is unavailable"):
                self.generate()
        self.assert_original_preserved()

    def test_partial_official_fetch_preserves_previous_snapshot(self):
        def fetch(url):
            return None if 'bazenhloubetin.eu' in url else 'Official programme'
        with patch.object(update_data, 'fetch_html', side_effect=fetch):
            with self.assertRaisesRegex(ValueError, 'praha-hloubetin: official source'):
                self.generate()
        self.assert_original_preserved()

    def test_missing_required_lane_feed_preserves_previous_snapshot(self):
        self.feed.side_effect = None
        self.feed.return_value = None
        with self.assertRaisesRegex(ValueError, 'lane feed is unavailable'):
            self.generate()
        self.assert_original_preserved()

    def test_missing_or_empty_tomorrow_preserves_previous_snapshot(self):
        for empty in (False, True):
            with self.subTest(empty=empty):
                def incomplete_feed(url, count, fetched_at):
                    result = self.lane_feed(url, count, fetched_at)
                    tomorrow = (datetime.fromisoformat(fetched_at).date() + timedelta(days=1)).isoformat()
                    if empty:
                        result['days'][tomorrow] = []
                    else:
                        del result['days'][tomorrow]
                    return result

                self.feed.side_effect = incomplete_feed
                with self.assertRaisesRegex(ValueError, "jablonec: tomorrow's configured lane feed is unavailable"):
                    self.generate()
                self.assert_original_preserved()

    def test_degraded_refresh_keeps_healthy_pools_current_during_repeated_outages(self):
        for elapsed in (0, 3):
            with self.subTest(days_since_outage=elapsed):
                now = self.now + timedelta(days=elapsed)
                for module in ('scripts.update_data', 'scripts.check_links'):
                    clock = self.mocks.enter_context(patch(f'{module}.datetime', wraps=datetime))
                    clock.now.return_value = now
                today = now.date().isoformat()
                tomorrow = (now.date() + timedelta(days=1)).isoformat()

                def feed(url, count, fetched_at):
                    result = self.lane_feed(url, count, fetched_at)
                    if 'jablonec' in url:
                        if elapsed:
                            return None
                        del result['days'][tomorrow]
                    return result

                self.feed.side_effect = feed
                update_data.main(self.output, allow_missing_lanes=True)
                payload = json.loads(self.output.read_text())
                expected = {'jablonec': [today, tomorrow] if elapsed else [tomorrow]}
                self.assertEqual(payload['lane_feed_gaps'], expected)
                self.assertEqual(validate_refresh(self.config, payload, allow_missing_lanes=True), expected)
                pools = {p['id']: p for p in payload['pools']}
                self.assertEqual(pools['jicin']['date'], today)
                self.assertIn(tomorrow, pools['jicin']['lane_availability']['days'])
                if elapsed:
                    self.assertIsNone(pools['jablonec']['lane_availability'])

    def test_snapshot_generated_before_prague_midnight_is_rejected_after_it(self):
        payload = self.generate()
        payload['generated_at'] = '2026-12-09T23:59:00+01:00'
        with patch('scripts.check_links.datetime', wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 10, 0, 1, tzinfo=update_data.TZ)
            with self.assertRaisesRegex(ValueError, 'current Prague date'):
                validate_refresh(self.config, payload, allow_missing_lanes=True)

    def test_invalid_tomorrow_lane_count_preserves_previous_snapshot(self):
        def invalid_feed(url, count, fetched_at):
            result = self.lane_feed(url, count, fetched_at)
            tomorrow = (datetime.fromisoformat(fetched_at).date() + timedelta(days=1)).isoformat()
            result['days'][tomorrow][0]['free'] = count + 1
            return result
        self.feed.side_effect = invalid_feed
        for allow_missing in (False, True):
            with self.subTest(allow_missing=allow_missing):
                with self.assertRaisesRegex(ValueError, 'invalid lane count'):
                    update_data.main(self.output, allow_missing_lanes=allow_missing)
                self.assert_original_preserved()

    def test_invalid_lane_count_preserves_previous_snapshot(self):
        def invalid_feed(url, count, fetched_at):
            result = self.lane_feed(url, count, fetched_at)
            result['days'][fetched_at[:10]][0]['free'] = count + 1
            return result
        self.feed.side_effect = invalid_feed
        with self.assertRaisesRegex(ValueError, 'invalid lane count'):
            self.generate()
        self.assert_original_preserved()

    def test_atomic_replace_failure_preserves_previous_snapshot(self):
        with patch.object(update_data.os, 'replace', side_effect=OSError('Disk error')):
            with self.assertRaisesRegex(OSError, 'Disk error'):
                self.generate()
        self.assert_original_preserved()

    def test_invalid_config_is_rejected_before_fetching(self):
        bad_config = Path(self.directory.name) / 'bad-config.json'
        config = copy.deepcopy(self.config)
        config[0]['source_url'] = 'http://invalid.example'
        bad_config.write_text(json.dumps(config))
        with patch.object(update_data, 'CONFIG', bad_config), patch.object(update_data, 'fetch_html') as fetch:
            with self.assertRaises(ValueError):
                self.generate()
            fetch.assert_not_called()
        self.assertEqual(self.output.read_bytes(), self.original)

    def test_lane_dates_intervals_and_provenance(self):
        payload = self.generate()
        original = payload['pools'][1]['lane_availability']
        mutations = [
            {'days': {}},
            {'source_url': 'https://other.example/'},
            {'days': {payload['pools'][1]['date']: [{'from': '22:00', 'to': '06:00', 'free': 0, 'known_lanes': 8}]}},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                payload['pools'][1]['lane_availability'] = {**original, **mutation}
                with self.assertRaises(ValueError):
                    validate_refresh(self.config, payload)

    def test_stale_snapshot_is_rejected(self):
        payload = self.generate()
        payload['generated_at'] = '2020-01-01T06:00:00+01:00'
        with self.assertRaisesRegex(ValueError, 'not fresh'):
            validate_refresh(self.config, payload)

    def test_vysinka_poster_overrides_calendar_only_on_listed_dates(self):
        self.calendar.return_value = {'2026-12-10': [['06:30', '07:30'], ['14:00', '20:00']],
                                      '2026-12-11': [['12:00', '14:00']]}
        self.notices.side_effect = lambda pool, *args: {
            '2026-12-10': {'kind': 'hours', 'intervals': [['14:00', '20:00']],
                           'source_url': pool['source_url']}
        } if pool['id'] == 'turnov-vysinka' else {}
        pool = self.generate()['pools'][0]
        self.assertEqual(pool['public_hours_today'], '14:00–20:00')
        self.assertEqual(pool['hours_exceptions']['2026-12-11']['intervals'], [['12:00', '14:00']])

    def test_missing_hloubetin_pdf_reports_even_when_pool_is_closed(self):
        self.feed.side_effect = lambda url, *args: (
            None if url == update_data.hloubetin.PAGE else self.lane_feed(url, *args))
        alerts = []
        update_data.main(self.output, allow_missing_lanes=True, alerts=alerts)
        self.assertEqual(json.loads(self.output.read_text())['source_alert_count'], 1)
        self.assertEqual(alerts[0]['pool'], 'praha-hloubetin')
        self.assertEqual(alerts[0]['url'], update_data.hloubetin.PAGE)

    def test_hourly_refresh_reuses_hours_pdf_and_future_forecast(self):
        before = self.generate()
        old = {p['id']: p for p in before['pools']}
        old['jablonec']['lane_availability']['days']['2026-12-14'] = old['jablonec']['lane_availability']['days']['2026-12-10']
        before['daily_at'] = (self.now - timedelta(hours=1)).isoformat()
        old['praha-hloubetin']['lane_availability']['fetched_at'] = before['daily_at']
        self.notices.reset_mock()
        self.calendar.reset_mock()
        self.feed.reset_mock()
        with patch.object(update_data, 'isport_feed', return_value=None):
            update_data.main(self.output, previous=before, lanes_only=True, allow_missing_lanes=True)
        after = json.loads(self.output.read_text())
        self.notices.assert_not_called()
        self.calendar.assert_not_called()
        self.feed.assert_not_called()
        self.assertEqual(after['daily_at'], before['daily_at'])
        self.assertNotEqual(after['daily_at'], after['generated_at'])
        pools = {p['id']: p for p in after['pools']}
        self.assertEqual(pools['praha-hloubetin']['lane_availability'], old['praha-hloubetin']['lane_availability'])
        self.assertEqual(list(pools['jablonec']['lane_availability']['days']), ['2026-12-14'])
        self.assertIn('jablonec', after['lane_feed_gaps'])
