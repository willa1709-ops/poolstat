import unittest
from unittest.mock import patch

from scripts import update_data as data


PHONE = '<td class="tdNoBooking" title="Rezervace pouze telefonicky"></td>'
BOOKED = '<td class="booked" colspan="2"></td>'
DAY = '2026-12-25'


def grid(first, second):
    return f"""
    <div class="schemaTop"><div data-id_sport="44" data-date="{DAY}"></div></div>
    <div><table class="schema_sport_44">
    <tr class="times"><td colspan="2">14:00</td><td colspan="2">15:00</td></tr>
    <tr class="trSchemaLane_120"><th>Dráha 1</th>{first}</tr>
    <tr class="trSchemaLane_121"><th>Dráha 2</th>{second}</tr>
    </table></div>"""


class JicinTests(unittest.TestCase):
    def test_bookings_are_not_confirmed_free_lanes(self):
        slots = data.isport_slots(grid(BOOKED + PHONE * 2, BOOKED * 2), DAY, 2, 44)
        self.assertEqual(slots, [
            dict(unbooked=0, known_lanes=2, **{'from': '14:00', 'to': '15:00'}),
            dict(unbooked=1, known_lanes=2, **{'from': '15:00', 'to': '16:00'}),
        ])

    def test_wrong_date_or_incomplete_grid(self):
        self.assertEqual(data.isport_slots(grid(PHONE * 4, PHONE * 4), '2026-12-26', 2, 44), [])
        self.assertEqual(data.isport_slots(grid(PHONE * 4, PHONE * 3), DAY, 2, 44), [])

    def test_unknown_cells_leave_gaps(self):
        slots = data.isport_slots(grid(PHONE + '<td class="old"></td>' + PHONE * 2, PHONE * 4), DAY, 2, 44)
        self.assertEqual([(s['from'], s['to']) for s in slots], [('14:00', '14:30'), ('15:00', '16:00')])

    @patch.object(data.requests, 'post')
    def test_today_failure_preserves_tomorrow(self, post):
        response = post.return_value
        post.side_effect = [data.requests.Timeout(), response] + [data.requests.Timeout()] * 5
        response.__enter__.return_value.iter_content.return_value = [grid(PHONE * 4, PHONE * 4).encode()]
        feed = data.parse_lane_feed(data.JICIN, 2, '2026-12-24T05:17:00+01:00')
        self.assertEqual(feed['source_url'], data.JICIN)
        self.assertEqual(list(feed['days']), [DAY])
        self.assertEqual(feed['days'][DAY][0]['unbooked'], 2)


class JablonecTests(unittest.TestCase):
    def test_explicit_public_slots_with_half_hour_close(self):
        public = '<td colspan="3" title="14:00–15:30 Vyhrazeno pro veřejnost"></td>'
        last = '<td title="15:00–15:30 Vyhrazeno pro veřejnost"></td>'
        html = grid(public, BOOKED + last).replace('44', '20')
        slots = data.isport_slots(html, DAY, 2, 20)
        self.assertEqual([(s['from'], s['to'], s['free']) for s in slots],
                         [('14:00', '15:00', 1), ('15:00', '15:30', 2)])
        self.assertEqual(data.isport_slots(html.replace(last, PHONE), DAY, 2, 20)[-1]['to'], '15:00')
        self.assertFalse(data.isport_slots(html, DAY, 8, 20))
