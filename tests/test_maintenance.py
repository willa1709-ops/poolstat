import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('maintenance', Path(__file__).resolve().parents[1] / '.github/maintenance.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class MaintenanceTests(unittest.TestCase):
    def test_budget_and_duplicate(self):
        history = {}
        with patch.dict(os.environ, GITHUB_RUN_ID='42'), patch.object(m, 'summary'), \
                patch.object(m, 'commit', return_value='rev'), patch.object(m, 'api') as api:
            for i in range(10):
                m.reserve('parent', history, '2027-01', str(i))
            with self.assertRaises(ValueError):
                m.reserve('parent', history, '2027-01', '11')
            m.reserve('parent', history, '2027-02', '1')
            with self.assertRaises(ValueError):
                m.reserve('parent', history, '2027-02', '1')
            self.assertEqual(api.call_count, 11)
            self.assertFalse(api.call_args.args[1]['force'])

    def test_failed_reservation_blocks_request(self):
        with patch.dict(os.environ, SIMULATE='false', OPENAI_API_KEY='dummy'), \
                patch.object(m, 'budget', return_value=('parent', {})), \
                patch.object(m, 'candidates', return_value=[('issue-1', 'test')]), \
                patch.object(m, 'api', return_value=[]), patch.object(m, 'request') as request, \
                patch.object(m, 'reserve', side_effect=OSError):
            with self.assertRaises(OSError):
                m.plan()
            request.assert_not_called()

    def test_paths_and_size(self):
        with self.assertRaises(ValueError):
            m.payload('x' * 180000)
        for path in ['../app.js', '.github/workflows/pages.yml', 'scripts/watchdog.cjs', 'tests/render.cjs']:
            with self.assertRaises(ValueError):
                m.changes([dict(path=path, old='old', new='new')])
        self.assertIn('sw.js', m.changes([dict(path='sw.js', old='const cacheName =', new='const cacheName  =')]))

    def test_external_issue_is_ignored(self):
        issues = [dict(number=1, title='test', body='', user={'login':'stranger'})]
        with patch.object(m, 'api', side_effect=[issues, {'workflow_runs': []}]):
            self.assertEqual(list(m.candidates()), [])

    def test_draft_only(self):
        with patch.dict(os.environ, INCIDENT='issue-3', GITHUB_SHA='main-rev', GITHUB_RUN_ID='1'), \
                patch.object(m, 'commit', return_value='draft'), patch.object(m, 'summary'), \
                patch.object(m, 'api', side_effect=[{'state':'open'}, {'sha':'main-rev'},
                             {'tree':{'sha':'tree'}}, {}, {'html_url':'draft-url'}]) as api:
            m.publish({'sw.js':'test'})
            self.assertTrue(api.call_args.args[1]['draft'])
            self.assertEqual(api.call_args.args[1]['head'], 'maintenance/issue-3/1')
