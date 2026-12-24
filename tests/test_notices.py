from datetime import date
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
from scripts import notices as n


class NoticeTests(unittest.TestCase):
    def test_jicin_ignores_sauna_and_skating(self):
        pdf = """Vánoční provozní doba Aqua centra
   Den           Datum                    Bazén                   Sauna
Čtvrtek        24. 12. 2026             –––––                    –––––
Pátek          25. 12. 2026          14.00 – 21.00            15.00 – 21.00
Sobota         26. 12. 2026                                   15.00 – 21.00
Veřejné bruslení
Pátek          25. 12. 2026           9.00 – 11.00"""
        self.assertEqual(n.sport_plus(pdf), {date(2026, 12, 24): [],
                                             date(2026, 12, 25): [['14:00', '21:00']]})

    def test_jablonec_pool_column_only(self):
        text = """BAZEN ATRAKCE
23.12.2026 STREDA 6:00 - 21:30 8:00 - 21:00
24.12.2026 CTVRTEK ZAVRENO ZAVRENO
25.12.2026 PATEK 28:00 - 19:00"""
        self.assertEqual(n.dated_table(text, 'jablonec'), {
            date(2026, 12, 23): [['06:00', '21:30']], date(2026, 12, 24): []})
        self.assertFalse(n.dated_table(text.replace('BAZEN ATRAKCE', 'SAUNA'), 'jablonec'))

    def test_mb_poster_separates_facilities_and_years(self):
        text = """Vánoční provoz - Štěpánka
ČT 24.12. 8:30 - 14:00
PÁ 25.12. ZAVŘENO
PÁ 1.1.2027 ZAVŘENO
SOKOLOVNA
Od 21.12.2026 - 3.1.2027 ZAVŘENO"""
        stepanka = n.mb_poster(text, 'mb-stepanka')
        self.assertEqual(stepanka[date(2026, 12, 24)], [['08:30', '14:00']])
        self.assertEqual(stepanka[date(2027, 1, 1)], [])
        sokolovna = n.mb_poster(text, 'mb-sokolovna')
        self.assertEqual(len(sokolovna), 14)
        self.assertEqual(sokolovna[date(2026, 12, 24)], [])
        self.assertEqual(sokolovna[date(2027, 1, 3)], [])

    def test_race_partial_closure(self):
        pool = {'id': 'mb-stepanka', 'weekly_hours': {'5': [['08:30', '22:00']], '6': [['08:30', '22:00']]}}
        msg = '25M bude z důvodu závodů uzavřen: Sobota 12.12.2026 celý den Neděle 13.12.2026 od 7:00 - 15:00'
        self.assertEqual(n.article_hours(msg, pool, date(2026, 12, 12)), [])
        self.assertEqual(n.article_hours(msg, pool, date(2026, 12, 13)), [['15:00', '22:00']])

    def test_sokolovna_article(self):
        pool = {'id': 'mb-sokolovna', 'weekly_hours': {'0': [], '5': [['08:00', '20:00']]}}
        msg = 'Pondělí : 16.11.2026 6:00 - 8:00 / 9:30 - 22:00 Úterý: 17.11.2026 8:00 - 20:00'
        self.assertEqual(n.article_hours(msg, pool, date(2026, 11, 16)), [['06:00','08:00'], ['09:30','22:00']])
        msg = '7.11.2026 bude otevírací doba v bazénu pro veřejnost do 19:00 hodin.'
        self.assertEqual(n.article_hours(msg, pool, date(2026, 11, 7)), [['08:00', '19:00']])

    def test_hloubetin_closure_and_poster(self):
        pool = {'id': 'praha-hloubetin', 'weekly_hours': {'1': []}}
        self.assertEqual(n.article_hours('17. listopadu 2026 bude náš areál uzavřen.', pool, date(2026,11,17)), [])
        self.assertEqual(n.dated_table('CT 24.12. 2026 ZAVRENO', pool['id']), {date(2026,12,24): []})

    def test_poster_failure_does_not_break_other_sources(self):
        pool = {'id': 'mb-stepanka', 'source_url': 'https://stepanka.bazenmb.cz/'}
        page = BeautifulSoup('<div class="pum-content"><img src="/poster.png"></div>', 'html.parser')
        with patch.object(n, 'ocr', side_effect=OSError), self.assertLogs(level='WARNING'):
            self.assertEqual(n.collect(pool, [page], date(2026,12,24), None, {}), {})
