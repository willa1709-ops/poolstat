import unittest
from datetime import datetime
from scripts.monitoring import anomaly, inspect_hours, record


class MonitoringTests(unittest.TestCase):
    def test_compare_same_date_only(self):
        normal = [['06:00', '21:00']]
        self.assertIsNone(anomaly([], None))
        self.assertIsNone(anomaly(normal, normal))
        self.assertTrue(anomaly([], normal))
        self.assertTrue(anomaly(normal, []))
        self.assertTrue(anomaly([['02:00', '21:00']], None))
        self.assertTrue(anomaly([['14:00', '14:10']], None))
        alerts = []
        item = {'source_url': 'https://example.org/', 'hours_exceptions': {
            '2027-01-01': {'kind':'hours', 'intervals':normal}}}
        inspect_hours(item, {'hours_exceptions': {'2027-01-01': {'intervals': [['10:00','21:00']]}}},
                      lambda *args: alerts.append(args))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(item['review_dates'], ['2027-01-01'])

    def test_history_deduplicates_and_expires(self):
        now = datetime.fromisoformat('2027-01-01T12:37:00+01:00')
        pool = dict(id='jicin', lane_source_url='https://example.org/', total_lanes=2, open_now=True,
                    fetched_at=now.isoformat(), lane_availability={'fetched_at':now.isoformat(),
                    'days': {'2027-01-01':[{'from':'12:30', 'to':'13:00', 'unbooked':0}]}})
        record(pool, {'lane_history': {'2026-01-01': {'12':1}, '2027-01-01': {'12':2}}}, now)
        self.assertEqual(pool['lane_history'], {'2027-01-01': {'12':0}})
        pool['open_now'] = False
        record(pool, {}, now)
        self.assertFalse(pool['lane_history'])
