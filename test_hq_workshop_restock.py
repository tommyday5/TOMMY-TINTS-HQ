import sqlite3
import unittest
from unittest.mock import patch

from flask import Blueprint, Flask
from jinja2 import Environment, FileSystemLoader, select_autoescape
from hq_workshop_restock import apply, rows, schema, register

ITEM = "a" * 32
OTHER = "b" * 32


class RestockTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.execute("""CREATE TABLE hq_workshop_stock (
            id TEXT PRIMARY KEY,label TEXT,label_key TEXT,unit TEXT,
            quantity INTEGER,revision INTEGER,archived INTEGER)""")
        self.db.executemany("INSERT INTO hq_workshop_stock VALUES (?,?,?,?,?,?,?)",
                            [(ITEM,"Synthetic B-code A","a","ml",1200,7,0),
                             (OTHER,"Synthetic B-code B","b","ml",400,8,0)])
        schema(self.db)

    def act(self, action, rev, item=ITEM, **fields):
        apply(self.db,dict(item_id=item,action=action,revision=str(rev),**fields))

    def test_dedup_and_pack_edit_never_changes_stock(self):
        self.act("low",0)
        self.act("low",0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM hq_workshop_restock").fetchone()[0],1)
        first = rows(self.db)[0]
        self.assertIsNone(first["pack_size"])
        self.assertIsNone(first["packs"])
        self.assertEqual(first["priority"],"review")
        self.act("edit",1,signal="out",priority="needed",pack_size="500",packs="2")
        self.act("check",2)
        self.assertEqual(rows(self.db)[0]["checked"],1)
        self.act("edit",3,signal="out",priority="needed",pack_size="1000",packs="1")
        row = rows(self.db)[0]
        self.assertEqual((row["pack_size"],row["packs"],row["checked"]),(1000000,1,0))
        self.assertEqual(tuple(self.db.execute("SELECT quantity,revision FROM hq_workshop_stock WHERE id=?",(ITEM,)).fetchone()),(1200,7))
        self.act("out",0,item=OTHER)
        self.assertEqual(sum(bool(x["active"]) for x in rows(self.db)),2)

    def test_stale_archived_and_unknown_values(self):
        self.act("out",0)
        with self.assertRaises(ValueError):
            self.act("edit",1,signal="out",priority="wait",pack_size="100",packs="")
        with self.assertRaises(ValueError):
            self.act("edit",1,signal="out",priority="wait",pack_size="0",packs="1")
        with self.assertRaises(ValueError):
            self.act("check",0)
        self.act("remove",1)
        with self.assertRaises(ValueError):
            self.act("out",0)
        self.act("out",2)
        self.db.execute("UPDATE hq_workshop_stock SET archived=1 WHERE id=?",(ITEM,))
        with self.assertRaises(ValueError):
            self.act("check",3)
        self.act("remove",3)
        self.assertNotIn(ITEM,[x["id"] for x in rows(self.db)])

    def test_template_separates_purchase_and_plan(self):
        self.act("low",0)
        self.act("edit",1,signal="low",priority="wait",pack_size="500",packs="2")
        env = Environment(loader=FileSystemLoader("templates"),autoescape=select_autoescape())
        html = env.get_template("hq_workshop_restock.html").render(rows=rows(self.db),csrf="synthetic",error=None)
        self.assertIn("Needed for booked work",html)
        self.assertIn("Can wait",html)
        self.assertIn("2 × 500.000 ml",html)
        self.assertIn("checkout cost unavailable",html)
        self.assertIn("A shopping tick is not a purchase",html)

    def test_owner_gate(self):
        app = Flask(__name__)
        app.secret_key = "synthetic-only"
        bp = Blueprint("restock_test",__name__)
        register(bp)
        app.register_blueprint(bp)
        with patch("hq_auth.configured",return_value=True), patch("hq_auth.active_session",return_value=None):
            response = app.test_client().get("/hq/workshop-stock/shopping")
            self.assertEqual(response.status_code,302)
            self.assertNotIn(b"shopping list",response.data)


if __name__ == "__main__":
    unittest.main()
