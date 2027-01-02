from pathlib import Path
import unittest


class PagesTests(unittest.TestCase):
    def test_offline_candidate_before_accept_and_push(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/pages.yml').read_text()
        steps = ['cp .tmp/pools.candidate.json _site/data/pools.json',
                 'node tests/offline.cjs', 'mv .tmp/pools.candidate.json data/pools.json',
                 'git push origin HEAD:main']
        positions = [workflow.index(step) for step in steps]
        self.assertEqual(positions, sorted(positions))
