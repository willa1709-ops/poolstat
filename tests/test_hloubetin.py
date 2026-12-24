import unittest
from unittest.mock import patch

from scripts import hloubetin as plan


def grid(colour):
    words, rects = [], []

    def label(text, x, y):
        words.append(dict(text=text, x0=x-1, x1=x+1, top=y-1, bottom=y+1))

    for col, start in enumerate((0, 15, 30)):
        label(f"6:{start:02}", 30+col*10, 10)
        label(f"6:{start+15:02}", 30+col*10, 5)
    for i, day in enumerate(plan.WEEK):
        top = 20 + i*60
        label(day, 5, top+30)
        for lane in range(6):
            label(str(lane+1), 15, top+5+lane*10)
        label("Veřejnost", 30, top+15)
        rects.append(dict(fill=True, x0=25, x1=55, top=top, bottom=top+60,
                          width=30, height=60, non_stroking_color=colour))
    return words, rects


class HloubetinTests(unittest.TestCase):
    def test_discovery(self):
        for path in ('/old.pdf', '/new.PDF?v=2'):
            self.assertEqual(plan.plan_url(f'<a href="{path}">PDF</a>'),
                             'https://www.bazenhloubetin.eu' + path)
        for html in ('', '<a href="https://example.org/a.pdf">x</a>',
                     '<a href="a.pdf">x</a><a href="b.pdf">y</a>'):
            with self.assertRaises(ValueError):
                plan.plan_url(html)

    def test_counts_follow_colour_and_changed_booking(self):
        for colour in ((0.3, 0.4, 0.7), (0.1, 0.8, 0.4)):
            words, rects = grid(colour)
            self.assertEqual(plan.read_grid(words, rects)[0][0]['free'], 6)
            rects.append(dict(fill=True, x0=35, x1=45, top=70, bottom=80,
                              width=10, height=10, non_stroking_color=(1, 0, 0)))
            week = plan.read_grid(words, rects)
            self.assertEqual([(s['from'], s['free']) for s in week[0]],
                             [('06:00', 6), ('06:15', 5), ('06:30', 6)])
            self.assertEqual(week[1][0]['to'], '06:45')

    def test_incomplete_plan_is_rejected(self):
        words, rects = grid((0.3, 0.4, 0.7))
        for missing in ('1', 'pondělí', '6:15', 'Veřejnost'):
            with self.assertRaises(ValueError):
                plan.read_grid([w for w in words if w['text'] != missing], rects)

    @patch.object(plan, 'download', return_value=b'%PDF-broken')
    def test_invalid_pdf_returns_no_lanes(self, download):
        with self.assertLogs(level='WARNING'):
            self.assertIsNone(plan.feed('<a href="/schedule.pdf">PDF</a>', '2027-01-03T05:17:00+01:00', {}))
