"""Synthetic invoice exposure and ageing; no provider or live records."""
import sqlite3
import unittest
from datetime import date

from hq_receivable_payments import tables
from hq_receivable_exposure import exposure


class ExposureTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        self.addCleanup(self.db.close)
        tables(self.db)
        self.today=date(2026,11,29)
        self.customer="c"*32
        self.db.execute("INSERT INTO hq_customers(id,source_request_id,name,email,phone,created_at) VALUES(?,?,?,?,?,?)",
            (self.customer,None,"Synthetic customer","test@example.invalid","","now"))

    def invoice(self,n,due,status="issued",archived=0,issue="2026-01-01",amount=10000):
        ref=f"{n:032x}"
        self.db.execute("INSERT INTO hq_receivables VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ref,self.customer,None,f"TEST-{n}",issue,due,amount,status,"",archived,1,"now","now"))
        return ref

    def allocation(self,n,invoice,amount,day="2026-11-01",status="reported"):
        self.db.execute("INSERT INTO hq_receivable_allocations VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (f"{n:032x}",invoice,amount,day,"bank_reported","","",status,1,"now","now"))

    def test_empty_and_lifecycle_aging(self):
        self.assertIsNone(exposure(self.db,self.today)["ordinary"])
        a=self.invoice(1,"2026-11-29")
        self.allocation(101,a,2500)
        self.allocation(102,a,1000,status="reversed")
        self.allocation(103,a,500,day="2026-12-01")
        for n,due in enumerate(["2026-10-30","2026-10-29","2026-09-30","2026-09-29","2026-08-31","2026-08-30"],2):
            self.invoice(n,due)
        self.invoice(8,"2026-10-01",status="disputed")
        self.invoice(9,"2026-10-01",archived=1)
        self.invoice(10,"2026-10-01",status="disputed",archived=1)
        self.invoice(11,"2026-10-01",status="draft")
        self.invoice(12,"2026-10-01",status="void")
        self.invoice(13,"2026-12-10",issue="2026-12-01")
        r=exposure(self.db,self.today)
        self.assertEqual(r["count"],10)
        self.assertEqual(r["invoiced"],100000)
        self.assertEqual(r["allocated"],2500)
        self.assertEqual(r["ordinary"],67500)
        self.assertEqual(r["overdue"],60000)
        self.assertEqual(r["bands"],dict(not_due=7500,days_1_30=10000,days_31_60=20000,
            days_61_90=20000,days_91_plus=10000))
        self.assertEqual((r["disputed"],r["archived"]),(10000,20000))
        self.assertEqual((r["future"],r["future_invoices"]),(500,1))
        self.assertEqual(r["ordinary"]+r["disputed"]+r["archived"],r["invoiced"]-r["allocated"])
        self.assertFalse(r["bank_verified"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM hq_receivable_allocations").fetchone()[0],3)

    def test_complete_totals_beyond_display_limit(self):
        for n in range(501):
            self.invoice(n,"2026-11-01")
        r=exposure(self.db,self.today)
        self.assertEqual((r["open_count"],len(r["rows"]),r["ordinary"]),(501,100,5010000))

    def test_invalid_arithmetic_fails_closed(self):
        a=self.invoice(1,"2026-11-01")
        self.allocation(1,a,10001)
        with self.assertRaises(ValueError):
            exposure(self.db,self.today)
