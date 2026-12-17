from pathlib import Path
from jinja2 import Environment, select_autoescape
import unittest

class CasePanelTests(unittest.TestCase):
    def setUp(self):
        self.template = Environment(autoescape=select_autoescape(default_for_string=True)).from_string((Path(__file__).resolve().parents[1] / 'templates' / 'hq_case_followthrough.html').read_text())
        self.case = dict(scope='business', status='hold_requested', evidence='Synthetic letter p1', last_confirmed='2026-12-13', deadline_date='2026-12-15', deadline_action='Review court notice', deadline_reference='Synthetic notice p2', review_date='2026-12-14', archived=False)
    def render(self, **changes):
        return self.template.render(record={**self.case, **changes})
    def test_request_and_dates(self):
        s=self.render()
        for expected in ('Hold requested, not confirmed.', 'Reported external date: 2026-12-15', 'Internal check-back:</strong> 2026-12-14', 'Synthetic notice p2', 'Synthetic letter p1', 'Recorded evidence date: 2026-12-13', 'Next review owner:', 'no extension or missed deadline is inferred'):
            self.assertIn(expected,s)
    def test_reported_hold_is_not_stay(self):
        s=self.render(status='hold_reported')
        self.assertIn('Hold reported, not independently confirmed.',s)
        self.assertIn('No court stay is verified here.',s)
    def test_no_date(self):
        s=self.render(deadline_date='',review_date='',evidence='',last_confirmed='')
        self.assertIn('Reported external date: not recorded.',s)
        self.assertIn('Internal check-back:</strong> Not set',s)
        self.assertIn('Recorded status source: Not recorded',s)
    def test_personal_and_unknown(self):
        for scope in ('personal','unknown'):
            s=self.render(scope=scope)
            self.assertNotIn('Company case follow-through',s)
            self.assertNotIn('Synthetic letter p1',s)
            self.assertIn('Reported date: 2026-12-15',s)
    def test_guarantee(self):
        self.assertIn('not proof of a signed personal guarantee',self.render(scope='joint_or_guarantee'))
    def test_archive(self):
        self.assertIn('Review the closing evidence before taking further action.',self.render(archived=True))
    def test_untrusted_source_escaped(self):
        s=self.render(evidence='<script>approve payment</script>')
        self.assertNotIn('<script>',s)
        self.assertIn('&lt;script&gt;approve payment&lt;/script&gt;',s)
    def test_arrangement_not_accepted(self):
        self.assertIn('acceptance is not established',self.render(status='arrangement_proposed'))

if __name__ == '__main__': unittest.main()
