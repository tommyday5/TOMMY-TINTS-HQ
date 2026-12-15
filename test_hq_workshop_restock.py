import sqlite3
import unittest
import tempfile
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from flask import Blueprint, Flask
from jinja2 import Environment, FileSystemLoader, select_autoescape
from hq_workshop_restock import apply, rows, schema, register, flag_matches, flag_url
from hq_workshop_groups import assign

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
        self.db.execute("CREATE TABLE hq_workshop_stock_events (item_id TEXT,action TEXT,payload TEXT)")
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

    def test_usual_pack_is_optional_and_never_overwrites_plan(self):
        self.db.execute("INSERT INTO hq_workshop_stock_events VALUES (?,?,?)",
                        (ITEM,"create_catalogue",'{"catalogue_pack":500000}'))
        self.act("low",0)
        before = self.db.execute("SELECT * FROM hq_workshop_stock ORDER BY id").fetchall()
        env = Environment(loader=FileSystemLoader("templates"),autoescape=select_autoescape())
        def render():
            return env.get_template("hq_workshop_restock.html").render(rows=rows(self.db),csrf="synthetic",error=None)
        row = rows(self.db)[0]
        self.assertEqual(row["usual_pack"],500000)
        self.assertIsNone(row["pack_size"])
        self.assertIsNone(row["packs"])
        self.assertIn('data-usual-pack="500.000"',render())
        self.assertIn("Pack and quantity not yet chosen",render())
        with self.assertRaises(ValueError):
            self.act("edit",1,signal="low",priority="needed",pack_size="500",packs="")
        self.act("edit",1,signal="low",priority="needed",pack_size="1000",packs="1")
        self.assertEqual((rows(self.db)[0]["pack_size"],rows(self.db)[0]["packs"]),(1000000,1))
        self.assertNotIn('data-usual-pack="500.000"',render())
        self.assertIn("1 × 1000.000 ml",render())
        self.assertEqual(before,self.db.execute("SELECT * FROM hq_workshop_stock ORDER BY id").fetchall())

    def test_each_pack_size_and_pack_count_are_whole(self):
        self.db.execute("UPDATE hq_workshop_stock SET unit='each' WHERE id=?",(ITEM,))
        self.act("out",0)
        for size, count in [("1.5","1"),("50","1.5")]:
            with self.assertRaises(ValueError):
                self.act("edit",1,signal="out",priority="needed",pack_size=size,packs=count)
        self.act("edit",1,signal="out",priority="needed",pack_size="50",packs="2")
        self.assertEqual((rows(self.db)[0]["pack_size"],rows(self.db)[0]["packs"]),(50000,2))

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

    def test_service_group_is_optional_metadata_in_stock_and_shopping(self):
        self.assertEqual({r["group_label"] for r in rows(self.db)}, {"Unallocated"})
        before = self.db.execute("SELECT * FROM hq_workshop_stock ORDER BY id").fetchall()
        assign(self.db, ITEM, "tinting", "0")
        assign(self.db, OTHER, "shared", "0")
        with self.assertRaisesRegex(ValueError, "has changed"):
            assign(self.db, ITEM, "bodywork", "0")
        with self.assertRaisesRegex(ValueError, "Choose a workshop service group"):
            assign(self.db, ITEM, "guessed", "1")
        self.act("low",0)
        self.assertEqual(flag_matches(rows(self.db), "B-code A")[0]["group_label"], "Window tinting")
        self.assertEqual(flag_matches(rows(self.db), "B-code B")[0]["group_label"], "Shared workshop")
        env = Environment(loader=FileSystemLoader("templates"),autoescape=select_autoescape())
        html = env.get_template("hq_workshop_restock.html").render(rows=rows(self.db),csrf="synthetic",error=None)
        self.assertIn("Synthetic B-code A — Window tinting — LOW", html)
        self.assertEqual(before, self.db.execute("SELECT * FROM hq_workshop_stock ORDER BY id").fetchall())
        assign(self.db, ITEM, "unallocated", "1")
        self.assertEqual(flag_matches(rows(self.db), "B-code A")[0]["group_label"], "Unallocated")

    def test_search_86_saved_labels_no_match_and_archived(self):
        self.db.execute("DELETE FROM hq_workshop_stock")
        self.db.executemany("INSERT INTO hq_workshop_stock VALUES (?,?,?,?,?,?,?)",
            [(f"{i+1:032x}",f"Synthetic B{i:02d} colour",f"b{i:02d}","ml",0,1,0)
             for i in range(86)])
        all_rows = rows(self.db)
        self.assertEqual(len(all_rows),86)
        for query, idx in [("b12",12),(" B28 colour ",28)]:
            result = flag_matches(all_rows,query)
            self.assertEqual([r["id"] for r in result],[f"{idx+1:032x}"])
        self.assertEqual(flag_matches(all_rows,""),[])
        self.assertEqual(flag_matches(all_rows,"unknown"),[])
        self.db.execute("UPDATE hq_workshop_stock SET archived=1 WHERE label_key='b28'")
        self.assertEqual(flag_matches(rows(self.db),"B28"),[])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM hq_workshop_stock").fetchone()[0],86)

    def test_flag_route_retains_filter_and_saved_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp)/"synthetic.db")
            self.db.commit()
            with sqlite3.connect(database) as db:
                self.db.backup(db)
            def connect_fixture():
                db = sqlite3.connect(database)
                db.row_factory = sqlite3.Row
                return db
            app = Flask(__name__)
            app.secret_key = "synthetic-only"
            bp = Blueprint("restock_test",__name__)
            register(bp)
            app.register_blueprint(bp)
            client = app.test_client()
            with client.session_transaction() as sess:
                sess["csrf"]="synthetic"
                sess["google_sub"]="synthetic-owner"
            # Bypass the owner decorator only by replacing its wrapped view in
            # this isolated test; owner gate is exercised independently below.
            endpoint = "restock_test.workshop_restock"
            app.view_functions[endpoint] = app.view_functions[endpoint].__wrapped__
            url = flag_url("B-code A")
            form = dict(csrf="synthetic",item_id=ITEM,revision="0",action="low")
            with patch("hq_workshop_restock.storage_ready",return_value=True), patch(
                "hq_workshop_restock.connect",side_effect=connect_fixture), patch("hq_workshop_stock.tables"):
                response = client.post(url,data=form)
                self.assertEqual(response.status_code,303)
                self.assertEqual(response.headers["Location"],flag_url("B-code A",ITEM))
                response = client.get(response.headers["Location"])
                self.assertIn(b'Saved',response.data)
                self.assertIn(b'data-saved="yes"',response.data)
                self.assertIn(b'value="B-code A"',response.data)
                self.assertNotIn(b"Synthetic B-code B",response.data)
                self.assertEqual(client.post(url,data=form).status_code,303)
                wrong = dict(form,item_id=OTHER)
                self.assertEqual(client.post(url,data=wrong).status_code,409)
                self.assertIn(b"No matching saved material",client.get(flag_url("unknown")).data)
                checklist = client.get("/hq/workshop-stock/shopping").data
                self.assertIn(b"Shopping list, not ordered",checklist)
                self.assertIn(b"Pack and quantity not yet chosen",checklist)
                self.assertNotIn(b"Synthetic B-code B",checklist)
            with connect_fixture() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_restock").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock").fetchone()[0],2)

    def test_supplier_prices_display_only_for_owner_and_do_not_write(self):
        self.db.execute("UPDATE hq_workshop_stock SET label=? WHERE id=?", ("Octobase B00 White",ITEM))
        self.act("low",0)
        self.act("edit",1,signal="low",priority="review",pack_size="3500",packs="2")
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "synthetic.db")
            self.db.commit()
            with closing(sqlite3.connect(database)) as target:
                self.db.backup(target)
            def conn():
                db = sqlite3.connect(database)
                db.row_factory = sqlite3.Row
                return db
            def snapshot():
                with closing(conn()) as db:
                    return "\n".join(db.iterdump())
            app = Flask(__name__)
            app.secret_key = "fixture-only"
            bp = Blueprint("restock_test", __name__)
            register(bp)
            app.register_blueprint(bp)
            path = "/hq/workshop-stock/shopping"
            client = app.test_client()
            before = snapshot()
            with patch.dict("os.environ", {"HQ_OCTOBASE_SHOPPING_PRICES":
                    '{"month":"2026-11","rows":[["B00",3500,12345],["B12",3500,null]]}'}), patch(
                    "hq_auth.configured", return_value=True), patch(
                    "hq_workshop_restock.storage_ready", return_value=True), patch(
                    "hq_workshop_restock.connect", side_effect=conn), patch("hq_workshop_stock.tables"):
                with patch("hq_auth.active_session", return_value=None):
                    denied = client.get(path)
                    self.assertEqual(denied.status_code, 302)
                    self.assertNotIn("148.14",denied.get_data(as_text=True))
                with client.session_transaction() as sess:
                    sess["csrf"], sess["google_sub"] = "fixture-only", "fixture-owner"
                with patch("hq_auth.active_session", return_value={"owner": True}):
                    result = client.get(path)
                    self.assertEqual(result.status_code,200)
                    self.assertIn("private",result.headers["Cache-Control"])
                    html = result.get_data(as_text=True)
                    self.assertEqual(html.count("Estimated line total: £296.28"),2)
                    self.assertIn("B12 · 3.5 L · price not supplied",html)
                    self.assertIn("£296.28 including VAT",html)
                    self.assertIn("£246.90 excluding VAT + £49.38 VAT",html)
                    flag = client.get(flag_url("B00")).get_data(as_text=True)
                    self.assertIn("£148.14 incl. VAT per pot",flag)
                    self.assertNotIn("Estimated paint cost",flag)
                self.assertEqual(before,snapshot())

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
