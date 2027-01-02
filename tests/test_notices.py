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

    def test_hloubetin_article_detail_and_fallback(self):
        pool = {'id': 'praha-hloubetin', 'source_url': 'https://pool.test/sluzby/',
                'weekly_hours': {str(i): [['06:00', '20:00']] for i in range(7)}}
        closure = '17. listopadu 2026 bude náš areál uzavřen.'
        url = 'https://pool.test/omezeni/svatek/'
        for detail, preview in [
            (f'<main><div class="elementor-widget-theme-post-content">{closure}</div></main>', 'Více…'),
            ('<main>Bez dalších informací</main>', closure),
            (None, closure),
        ]:
            with self.subTest(detail=detail):
                page = BeautifulSoup(f"""<article>
                    <a href="/category/omezeni/">Archiv</a>
                    <a href="https://other.test/omezeni/notice/">Jiný web</a>
                    <a href="/omezeni/svatek/">{preview}</a>
                    </article>""", 'html.parser')
                calls = []
                found = n.collect(pool, [page, page], date(2026, 11, 16),
                                  lambda link: calls.append(link) or detail, {})
                self.assertEqual(calls, [url])
                self.assertEqual(found, {'2026-11-17': {
                    'kind': 'hours', 'intervals': [], 'source_url': url}})

    def test_poster_failure_does_not_break_other_sources(self):
        pool = {'id': 'mb-stepanka', 'source_url': 'https://stepanka.bazenmb.cz/'}
        page = BeautifulSoup('<div class="pum-content"><img src="/poster.png"></div>', 'html.parser')
        with patch.object(n, 'ocr', side_effect=OSError), self.assertLogs(level='WARNING'):
            self.assertEqual(n.collect(pool, [page], date(2026,12,24), None, {}), {})

    def test_jicin_pause_excludes_only_conditioning_between_sessions(self):
        text = 'Pátek 18. 12. - poslední kondiční plavání, opět začínáme 5. 1. 2027'
        hours = [['06:00', '08:00'], ['14:00', '21:00']]
        weekly = {str(i): hours for i in range(7)}
        days = [date(2026, 12, 18), date(2026, 12, 22), date(2027, 1, 5)]
        self.assertEqual(n.jicin_hours(text, weekly, days), {days[1]: hours[1:]})
        self.assertFalse(n.jicin_hours(text.replace('kondiční plavání', 'Aqua aerobik'), weekly, days))
        with patch.object(n, 'sport_plus', return_value={days[1]: []}):
            self.assertEqual(n.jicin_hours(text, weekly, days), {days[1]: []})

    def test_vysinka_ocr_decoration_after_hours(self):
        url = 'https://www.sportturnov.cz/wp-content/uploads/2026/12/poster.png'
        text = """VEREJNE PLAVANf
1.1. zavieno - ‘
2.1.  14:00-19:00 oan
°° 3.1. 14:00-19:00"""
        day = date(2027, 1, 2)
        rows = n.vysinka_poster(text, url)
        self.assertEqual(rows.get(day), [['14:00', '19:00']])
        self.assertIsNone(n.document_problem('turnov-vysinka', text, rows, [day]))
        for suffix in ('kurz', 'abc', '20:00-21:00'):
            ambiguous = text.replace('oan', suffix)
            rows = n.vysinka_poster(ambiguous, url)
            self.assertNotIn(day, rows)
            self.assertIn('2027-01-02', n.document_problem('turnov-vysinka', ambiguous, rows, [day]))

    def test_vysinka_public_poster_over_new_year(self):
        url = 'https://www.sportturnov.cz/wp-content/uploads/2027/12/poster.png'
        text = """VEREJNE PLAVANf
21.12. odpoledne kurzy, 19:00-20:00 aqua
22.12. 15:00-20:00 vefejnost a
23.12. 14:00-20:00 verejnost, kurzy nejsou 2
24.12. zavfeno J
25.12. 10:00-11:00 kurz
26.12. 10:00-11:00 14:00-19:00
1.1. zavieno"""
        self.assertEqual(n.vysinka_poster(text, url), {
            date(2027, 12, 22): [['15:00', '20:00']], date(2027, 12, 23): [['14:00', '20:00']],
            date(2027, 12, 24): [], date(2028, 1, 1): []})
        self.assertFalse(n.vysinka_poster(text, 'https://www.sportturnov.cz/poster.png'))
        self.assertFalse(n.vysinka_poster(text.replace('VEREJNE', 'SKOLNI'), url))

    def test_hloubetin_wrong_month_needs_both_neighbors_and_weekday(self):
        text = """ST 30.12. 2026 6:00 - 22:00
€T 31.01. 2026 6:00-14:00
PA 01.01. 2027 ZAVRENO"""
        rows = n.dated_table(text, 'praha-hloubetin')
        self.assertEqual(rows[date(2026, 12, 31)], [['06:00', '14:00']])
        self.assertNotIn(date(2026, 1, 31), rows)
        for ambiguous in (text.replace('€T', 'PA'), text.replace('30.12.', '29.12.'),
                          text.split('\n', 1)[1]):
            self.assertNotIn(date(2026, 12, 31), n.dated_table(ambiguous, 'praha-hloubetin'))

    def test_poster_alert_distinguishes_unreadable_off_date_and_sauna(self):
        pool = {'id': 'jablonec', 'source_url': 'https://example.org/'}
        url = 'https://example.org/poster.png'
        for text, expected in [('Nový formát', 1), ('SAUNA\n1.1.2027 ZAVRENO', 0),
                               ('BAZEN ATRAKCE\n1.1.2027 PATEK ZAVRENO ZAVRENO', 0),
                               ('BAZEN ATRAKCE\n23.12.2026 STREDA ZAVRENO ZAVRENO\n'
                                '24.12.2026 ???\n25.12.2026 PATEK ZAVRENO ZAVRENO', 1)]:
            alerts = []
            with patch.object(n, 'sources', return_value=[('image', url, None)]), patch.object(n, 'ocr', return_value=text):
                n.collect(pool, [], date(2026, 12, 24), None, {}, lambda *args: alerts.append(args))
            self.assertEqual(len(alerts), expected)
            if expected:
                self.assertEqual(alerts[0][:2], ('Plakát', url))

    def test_missing_vysinka_attachment_reports_article(self):
        pool = {'id': 'turnov-vysinka', 'source_url': 'https://example.org/'}
        page = BeautifulSoup('<a href="/vanocni-oteviraci-vysinka/">Otevírací doba</a>', 'html.parser')
        alerts = []
        n.collect(pool, [page], date(2026, 12, 24), lambda url: '<main/>', {}, lambda *args: alerts.append(args))
        self.assertEqual(alerts[0][1], 'https://example.org/vanocni-oteviraci-vysinka/')

    def test_sport_plus_changed_layout_and_regular_issue(self):
        pool = {'id': 'jicin', 'source_url': n.SPORT_PLUS, 'weekly_hours': {}}
        for text, expected in [('Přesunutá stránka', 1), ('Aqua centrum – vánoční doba ???', 1),
                               ('Aqua centrum – běžný měsíc', 0)]:
            alerts = []
            with patch.object(n, 'binary', return_value=b'pdf'), patch.object(n.subprocess, 'run') as reader:
                reader.return_value.stdout = text.encode()
                n.collect(pool, [], date(2026, 12, 24), None, {}, lambda *args: alerts.append(args))
            self.assertEqual(len(alerts), expected)
