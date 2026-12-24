import unittest
from datetime import date
from icalendar import Calendar
from scripts import vysinka


def calendar(*events):
    rows = ['BEGIN:VCALENDAR', 'VERSION:2.0']
    for uid, (summary, start, end, extra) in enumerate(events):
        rows.extend(['BEGIN:VEVENT', f'UID:{uid}@test', f'SUMMARY:{summary}',
                     'DTSTART' + start, 'DTEND' + end, *extra, 'END:VEVENT'])
    return Calendar.from_ical('\r\n'.join(rows + ['END:VCALENDAR']))


class VysinkaTests(unittest.TestCase):
    def test_public_morning_recurrence_across_dst_and_exclusion(self):
        main = calendar((' Veřejnost', ';TZID=Europe/Prague:20270322T063000',
                         ';TZID=Europe/Prague:20270322T073000',
                         ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE',
                          'EXDATE;TZID=Europe/Prague:20270331T063000']))
        calendars = {vysinka.MAIN: main}
        self.assertEqual(vysinka.programme(calendars, date(2027, 3, 29))['2027-03-29'],
                         [['06:30', '07:30']])
        self.assertEqual(vysinka.programme(calendars, date(2027, 3, 31))['2027-03-31'], [])

    def test_morning_school_group_and_aqua_are_not_public(self):
        main = calendar(('Ranní plavání', ':20270104T053000Z', ':20270104T063000Z', []),
                        ('AQUA', ':20270104T180000Z', ':20270104T190000Z', []))
        school = calendar(('GYTU ranní plavání', ':20270105T053000Z', ':20270105T063000Z', []),
                          ('Ranní plavání', ':20270104T043000Z', ':20270104T053000Z', []))
        self.assertEqual(vysinka.programme({vysinka.MAIN: main, 'Bazén školy': school}, date(2027, 1, 4)),
                         {'2027-01-04': [['06:30', '07:30']], '2027-01-05': []})

    def test_extra_public_hours_partial_and_full_closure(self):
        main = calendar(('Veřejnost', ':20270105T140000Z', ':20270105T190000Z', []),
                        ('Veřejnost', ':20270106T053000Z', ':20270106T063000Z', []))
        groups = calendar(('Veřejnost', ':20270105T130000Z', ':20270105T150000Z', []),
                          ('SANITA', ':20270105T160000Z', ':20270105T170000Z', []),
                          ('ZAVŘENO', ';VALUE=DATE:20270106', ';VALUE=DATE:20270107', []))
        self.assertEqual(vysinka.programme({vysinka.MAIN: main, 'Bazén skupiny': groups}, date(2027, 1, 5)),
                         {'2027-01-05': [['14:00', '17:00'], ['18:00', '20:00']], '2027-01-06': []})

    def test_missing_calendar_is_not_a_confirmed_closure(self):
        with self.assertLogs(level='WARNING'):
            self.assertEqual(vysinka.read('https://calendar.google.com/?src=x', date(2027, 1, 5),
                                          lambda url: None), {})
