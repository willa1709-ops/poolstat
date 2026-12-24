import copy
import json
import unittest
import tempfile
from unittest.mock import patch
from scripts import update_data
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from scripts.check_availability import configured_urls
from scripts.check_links import validate_config, validate_payload
from scripts.update_data import detect_exception

CONFIG = json.loads(Path('config/pools.json').read_text())

class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(update_data.notices, 'collect', return_value={}))
        self.enterContext(patch.object(update_data.vysinka, "read", return_value={}))

    def test_config(self):
        validate_config(CONFIG)

    def test_availability_includes_and_deduplicates_hidden_sources(self):
        shared = 'https://example.org/shared'
        feed = 'https://example.org/feed'
        notice = 'https://example.org/notice'
        pools = [
            {'source_url': shared, 'updates_url': shared, 'lane_feed_url': feed},
            {'source_url': shared, 'lane_source_url': feed, 'check_urls': [shared, notice]},
        ]
        self.assertEqual(configured_urls(pools), sorted([shared, feed, notice]))

    def test_bad_config(self):
        for patch in ({'source_url': None}, {'source_url': 'https://bad host/'},
                      {'lane_feed_url': 'http://bad'}, {'check_urls': ['http://bad']},
                      {'updates_url': None, 'updates_label': 'News'}):
            with self.subTest(patch=patch):
                pools = copy.deepcopy(CONFIG)
                pools[0].update(patch)
                with self.assertRaises(ValueError):
                    validate_config(pools)

    def test_payload(self):
        validate_payload(CONFIG, {'pools': CONFIG})
        pools = copy.deepcopy(CONFIG)
        pools[0]['lane_source_url'] = None
        with self.assertRaises(ValueError):
            validate_payload(CONFIG, {'pools': pools})
        with self.assertRaises(ValueError):
            validate_payload(CONFIG, {'pools': CONFIG[:-1]})

    def test_date_hours_config_and_published_payload(self):
        for overrides in (None, {'2026-02-30': []}, {'2026-1-01': []},
                          {'2026-12-24': None}, {'2026-12-24': [['09:00', '08:00']]},
                          {'2026-12-24': [['06:00', '10:00'], ['09:00', '11:00']]}):
            with self.subTest(overrides=overrides):
                pools = copy.deepcopy(CONFIG)
                pools[0]['date_hours'] = overrides
                with self.assertRaises(ValueError):
                    validate_config(pools)

        pools = copy.deepcopy(CONFIG)
        jicin = next(p for p in pools if p['id'] == 'jicin')
        jicin.setdefault('date_hours', {})['2026-12-24'] = [['09:00', '11:00']]
        with self.assertRaisesRegex(ValueError, 'published date_hours differs'):
            validate_payload(CONFIG, {'pools': pools})

    def test_refresh_uses_verified_closure_even_if_html_is_ambiguous(self):
        class ChristmasEve(datetime):
            @classmethod
            def now(cls, tz=None):
                instant = datetime(2026, 12, 24, 16, tzinfo=ZoneInfo('Europe/Prague'))
                return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

        def fake_lanes(url, count, fetched_at):
            return {'source_url': url, 'fetched_at': fetched_at, 'days': {
                day: [{'from': '06:00', 'to': '21:00', 'free': count, 'known_lanes': count}]
                for day in ('2026-12-24', '2026-12-25')
            }}

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'pools.json'
            config = copy.deepcopy(CONFIG)
            jicin = next(p for p in config if p['id'] == 'jicin')
            jicin['date_hours'] = {'2026-12-24': [], '2026-12-25': [['14:00', '21:00']]}
            source = Path(directory) / 'config.json'
            source.write_text(json.dumps([jicin]))
            with patch.object(update_data, 'CONFIG', source), \
                 patch.object(update_data, 'datetime', ChristmasEve), \
                 patch('scripts.check_links.datetime', ChristmasEve), \
                 patch.object(update_data, 'fetch_html', return_value='Dne 24. 12. 2026 změna provozu.'), \
                 patch.object(update_data, 'parse_lane_feed', side_effect=fake_lanes), \
                 patch.object(update_data, 'parse_mb_official_lane_feed', side_effect=fake_lanes):
                update_data.main(output)
            jicin = next(p for p in json.loads(output.read_text())['pools'] if p['id'] == 'jicin')
            self.assertEqual(jicin['public_hours_today'], '—')
            self.assertFalse(jicin['open_now'])
            self.assertFalse(jicin['hours_uncertain'])
            self.assertEqual(jicin['free_lanes_now'], 0)
            self.assertEqual(jicin['date_hours']['2026-12-25'], [['14:00', '21:00']])

    def test_jicin_range(self):
        text = 'V termínu 28. - 30. 10. 2026 bude Aqua centrum otevřeno 10.00 - 21.00 hod. Ranní plavání a aquaerobik v tyto dny není.'
        for day in (28, 29, 30):
            result = detect_exception({}, text, datetime(2026, 10, day, tzinfo=ZoneInfo('Europe/Prague')))
            self.assertEqual(result, {'kind': 'hours', 'intervals': [['10:00', '21:00']]})
        self.assertIsNone(detect_exception({}, text, datetime(2026, 10, 31)))

    def test_failed_fetch_does_not_create_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'pools.json'
            with patch.object(update_data, 'OUT', output), patch.object(update_data, 'fetch_html', return_value=None), patch.object(update_data, 'parse_lane_feed', return_value=None):
                with self.assertRaisesRegex(ValueError, 'official source could not be fetched'):
                    update_data.main()
            self.assertFalse(output.exists())

    def test_ambiguous_notice(self):
        result = detect_exception({}, 'Dne 30. 10. 2026 změna provozu, ověřte telefonicky.', datetime(2026, 10, 30))
        self.assertEqual(result['kind'], 'warning')

    def test_old_closure_does_not_override_hours(self):
        text = 'Dne 30. 10. 2026 otevřeno 10:00–21:00. Dne 3. 10. 2026 uzavřeno.'
        self.assertEqual(detect_exception({}, text, datetime(2026, 10, 30))['kind'], 'hours')

    def test_partial_or_conflicting_closure_is_not_all_day(self):
        day = datetime(2026, 12, 12)
        for text in (
            '12.12.2026 bazén bude uzavřen od 7:00 do 15:00.',
            '12.12.2026 sauna bude zavřena celý den.',
            '12.12.2026 bazén bude celý den zavřen. 12.12.2026 otevřeno 10:00–21:00.',
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_exception({}, text, day)['kind'], 'warning')

    def test_dates_do_not_inherit_the_next_announcements_hours(self):
        text = '12.12.2026 výsledky závodů. 13. - 14. 12. 2026 otevřeno 15:00–22:00.'
        self.assertIsNone(detect_exception({}, text, datetime(2026, 12, 12)))
        self.assertEqual(
            detect_exception({}, text, datetime(2026, 12, 13)),
            {'kind': 'hours', 'intervals': [['15:00', '22:00']]},
        )

if __name__ == '__main__':
    unittest.main()
