"""Synthetic creditor exposure with unknowns, lifecycle and full ledger totals."""
import json
import sqlite3
import unittest
from datetime import date

from hq_creditor_cases import _tables
from hq_creditor_exposure import exposure


class CreditorExposureTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        _tables(self.db)
        self.today = date(2026, 11, 29)

    def add(self, n, **values):
        state = dict(creditor="Synthetic creditor", scope="business",
            status="arrangement_reported", inclusion="include", archived=False,
            claimed_balance=10000, committed_monthly=1000, proposed_monthly=1500,
            review_date="2026-12-01", last_confirmed="2026-11-01")
        state.update(values)
        self.db.execute("INSERT INTO hq_creditor_cases VALUES(?,?,?,?,?,?)",
            (f"{n:032x}",1,str(n),json.dumps(state),int(state["archived"]),"now"))

    def test_scope_lifecycle_unknowns_and_known_zero(self):
        self.assertEqual(exposure(self.db,self.today)["groups"],[])
        self.add(1)
        self.add(2,claimed_balance=None,committed_monthly=0,proposed_monthly=None,
                 review_date="",last_confirmed="")
        self.add(3,status="disputed",claimed_balance=40000,review_date="2026-11-29")
        self.add(4,scope="personal",claimed_balance=90000,inclusion="exclude")
        self.add(5,scope="joint_or_guarantee",last_confirmed="2026-12-01")
        self.add(6,scope="unknown",claimed_balance=None)
        self.add(7,status="closed_reported",claimed_balance=70000)
        self.add(8,archived=True,status="disputed",claimed_balance=80000)
        report=exposure(self.db,self.today)
        groups={(g["scope"],g["state"]):g for g in report["groups"]}
        business=groups[("Business","Open / other status")]
        self.assertEqual(business["count"],2)
        self.assertEqual(business["claimed_balance"],dict(known=10000,missing=1))
        self.assertEqual(business["committed_monthly"],dict(known=1000,missing=0))
        self.assertEqual(groups[("Business","Disputed")]["claimed_balance"]["known"],40000)
        self.assertEqual(groups[("Business","Reported closed")]["claimed_balance"]["known"],70000)
        self.assertEqual(groups[("Business","Archived — review")]["claimed_balance"]["known"],80000)
        self.assertEqual(groups[("Unknown scope","Open / other status")]["claimed_balance"],
                         dict(known=None,missing=1))
        self.assertEqual(sum(g["count"] for g in groups.values()),8)
        self.assertEqual(report["review_count"],4)
        self.assertFalse(report["liabilities_verified"])
        self.assertFalse(report["bank_verified"])

    def test_full_totals_before_bounded_display_and_bad_amount(self):
        for n in range(301):
            self.add(n,claimed_balance=0,committed_monthly=None)
        r=exposure(self.db,self.today)
        self.assertEqual((r["count"],len(r["rows"]),r["review_count"]),(301,100,301))
        self.assertEqual(r["groups"][0]["claimed_balance"],dict(known=0,missing=0))
        self.assertEqual(r["groups"][0]["committed_monthly"],dict(known=None,missing=301))
        self.add(999,claimed_balance=-1)
        with self.assertRaises(ValueError):
            exposure(self.db,self.today)
