"""Synthetic owner stock receipt, usage and correction flow."""
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from app import app
from customer_request_store import connect
from hq_auth import issue_session
from hq_auth_store import auth_db
from hq_native_work import create_native_work
from hq_core_records import read_work_record
from hq_work_materials import material_ledger_snapshot, correct_work_material_cost, void_work_material


class WorkshopStockTests(unittest.TestCase):
    def test_catalogue_creation_does_not_invent_stock_or_purchase(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-catalogue-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client = app.test_client()
            path = "/hq/workshop-stock"
            self.assertEqual(client.get(path).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"), csrf="test-csrf",google_sub="test-owner")
            self.assertIn(b"+ Add material",client.get(path).data)
            item, receipt, count = (uuid.uuid4().hex for _ in range(3))
            url = path+"/"+item
            def post(where, action, revision, op, **extra):
                return client.post(where,data=dict(csrf="test-csrf",confirm="yes",
                    action=action,revision=str(revision),operation=op,**extra))
            args=dict(label="Synthetic Brand P80 discs",unit="each",service_group="bodywork",catalogue_pack="50")
            def finance():
                with connect() as db:
                    return tuple(tuple(tuple(row) for row in db.execute("SELECT * FROM "+table+" ORDER BY id"))
                                 for table in ("finance_transactions","finance_bills","finance_plan"))
            baseline=finance()
            self.assertEqual(post(path,"create_catalogue",0,item,**args).status_code,303)
            self.assertEqual(post(path,"create_catalogue",0,item,**args).status_code,303)
            self.assertEqual(post(path,"create_catalogue",0,uuid.uuid4().hex,**args).status_code,409)
            self.assertEqual(post(path,"create_catalogue",0,uuid.uuid4().hex,
                **dict(args,label="Synthetic other",catalogue_pack="1.5")).status_code,409)
            self.assertIn(b"Physical quantity not counted",client.get(path).data)
            self.assertIn(b"Physical quantity not counted",client.get(url).data)
            self.assertIn(b"Recorded usual pack size: 50.000 each",client.get(url).data)
            with connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],0)
                event=db.execute("SELECT action,delta,purchase_pence FROM hq_workshop_stock_events").fetchone()
                self.assertEqual(tuple(event),("create_catalogue",0,None))
                self.assertEqual(db.execute("SELECT service_group FROM hq_workshop_stock_groups WHERE item_id=?",(item,)).fetchone()[0],"bodywork")
            self.assertEqual(post(url,"purchase",1,receipt,quantity="50",purchase_cost="25",
                                  reference="Synthetic receipt").status_code,303)
            self.assertIn(b"Physical quantity not counted",client.get(url).data)
            self.assertEqual(post(url,"usage",2,uuid.uuid4().hex,quantity="15",reference="Uncounted").status_code,409)
            self.assertEqual(post(url,"count",2,count,quantity="50",reference="Count including received pack").status_code,303)
            self.assertIn(b"Recorded stock: 50.000 each",client.get(url).data)
            self.assertEqual(post(url,"reverse",3,uuid.uuid4().hex,target=count,reference="Count incorrect").status_code,303)
            self.assertIn(b"Physical quantity not counted",client.get(url).data)
            self.assertEqual(finance(),baseline)

    def test_catalogue_usual_pack_http_plan_is_explicit(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-pack-http-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client = app.test_client()
            path = "/hq/workshop-stock"
            shopping = path + "/shopping"
            item = uuid.uuid4().hex
            self.assertEqual(client.get(shopping).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            self.assertEqual(client.post(path,data=dict(csrf="test-csrf",confirm="yes",
                action="create_catalogue",revision="0",operation=item,
                label="Synthetic fluid",unit="ml",service_group="bodywork",
                catalogue_pack="500")).status_code,303)
            def snapshot():
                with connect() as db:
                    return tuple(tuple(tuple(row) for row in db.execute("SELECT * FROM "+table))
                        for table in ("hq_workshop_stock","hq_workshop_stock_events",
                            "finance_transactions","finance_bills","finance_plan"))
            baseline = snapshot()
            def plan(action, revision, **fields):
                return client.post(shopping,data=dict(csrf="test-csrf",item_id=item,
                    action=action,revision=str(revision),**fields))
            self.assertEqual(plan("low",0).status_code,303)
            self.assertEqual(plan("low",0).status_code,303)
            for _ in range(2):
                page = client.get(shopping)
                self.assertEqual(page.status_code,200)
                self.assertIn(b'data-usual-pack="500.000"',page.data)
                self.assertIn(b"Pack and quantity not yet chosen",page.data)
            with connect() as db:
                rows = db.execute("SELECT pack_size,packs,revision FROM hq_workshop_restock").fetchall()
                self.assertEqual([tuple(row) for row in rows],[(None,None,1)])
            self.assertEqual(plan("edit",1,signal="low",priority="needed",
                pack_size="500",packs="").status_code,409)
            self.assertEqual(plan("edit",1,signal="low",priority="needed",
                pack_size="1000",packs="1").status_code,303)
            for _ in range(2):
                page = client.get(shopping)
                self.assertEqual(page.status_code,200)
                self.assertIn(b"1 \xc3\x97 1000.000 ml",page.data)
                self.assertNotIn(b'data-usual-pack="500.000"',page.data)
            self.assertEqual(plan("edit",1,signal="low",priority="needed",
                pack_size="500",packs="1").status_code,409)
            with connect() as db:
                rows = db.execute("SELECT pack_size,packs,revision FROM hq_workshop_restock").fetchall()
                self.assertEqual([tuple(row) for row in rows],[(1000000,1,2)])
            self.assertEqual(snapshot(),baseline)

    def test_receipt_unit_cost_preview_is_exact_owner_only_and_read_only(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-stock-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client = app.test_client()
            path = "/hq/workshop-stock"
            self.assertEqual(client.get(path).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"), csrf="test-csrf",google_sub="test-owner")
            def post(url, action, revision, op, **extra):
                return client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                    action=action,revision=str(revision),operation=op,**extra))
            def material(name, unit, received, cost):
                item, receipt = uuid.uuid4().hex, uuid.uuid4().hex
                self.assertEqual(post(path,"create",0,item,label=name,unit=unit,quantity="0",
                                      reference="Initial count").status_code,303)
                url = path + "/" + item
                self.assertEqual(post(url,"purchase",1,receipt,quantity=received,purchase_cost=cost,
                                      reference="Synthetic receipt").status_code,303)
                return url, receipt
            discs, pack = material("Synthetic P80 discs","each","50","25")
            other, other_pack = material("Synthetic P120 discs","each","50","40")
            fluid, can = material("Synthetic thinner","ml","1.5","0.01")
            free, free_pack = material("Synthetic free pack","each","25","0")
            unknown, unknown_pack = material("Synthetic unknown pack","each","50","")
            def rows():
                with connect() as db:
                    return (db.execute("SELECT * FROM hq_workshop_stock ORDER BY id").fetchall(),
                            db.execute("SELECT * FROM hq_workshop_stock_events ORDER BY operation").fetchall())
            baseline = rows()
            def preview(url, receipt, used):
                response = client.get(url,query_string=dict(preview_receipt=receipt,preview_usage=used))
                self.assertEqual(response.status_code,200)
                self.assertIn("no-store",response.headers["Cache-Control"])
                return response.get_data(as_text=True)
            self.assertIn("Estimated cost used: £7.50",preview(discs,pack,"15"))
            self.assertIn("Open in private Quick Quote",preview(discs,pack,"15"))
            params=dict(page="calculator",quote_stock=discs.rsplit("/",1)[-1],quote_receipt=pack,quote_used="15")
            candidate=client.get("/",query_string=params)
            markup=candidate.get_data(as_text=True)
            self.assertIn('data-amount-pence="750"',markup)
            self.assertIn("Use as materials estimate",markup)
            self.assertIn('id="quoteMaterials" type="number" min="0" step=".01" inputmode="decimal">',markup)
            self.assertIn('id="quoted" type="number"',markup)
            self.assertIn("no-store",candidate.headers["Cache-Control"])
            invalid=client.get("/",query_string=dict(params,quote_receipt=other_pack)).get_data(as_text=True)
            self.assertIn("Receipt estimate is unavailable",invalid)
            self.assertNotIn('data-amount-pence="750"',invalid)
            public=app.test_client().get("/",query_string=params).get_data(as_text=True)
            self.assertNotIn("Use as materials estimate",public)
            self.assertNotIn("Synthetic P80 discs",public)
            self.assertIn("Estimated cost used: £0.00",preview(discs,pack,"0"))
            self.assertIn("Estimated cost used: £0.00",preview(free,free_pack,"15"))
            self.assertIn("Estimated cost used: £0.01",preview(fluid,can,"0.75")) # exactly half a penny
            self.assertIn("Estimated cost used: £0.01",preview(fluid,can,"0.750"))
            self.assertIn("Enter a whole number",preview(discs,pack,"15.5"))
            self.assertIn("exceeds the selected receipt",preview(discs,pack,"51"))
            self.assertIn("Enter a valid exact",preview(discs,pack,""))
            self.assertNotIn("Estimated cost used:",preview(unknown,unknown_pack,"15"))
            self.assertNotIn("Estimated cost used:",preview(discs,other_pack,"15"))
            duplicate = client.get(discs,query_string=[("preview_receipt",pack),("preview_receipt",other_pack),
                                                        ("preview_usage","15")]).get_data(as_text=True)
            self.assertIn("Choose one receipt",duplicate)
            self.assertNotIn("Estimated cost used:",duplicate)
            self.assertEqual(app.test_client().get(discs,query_string=dict(preview_receipt=pack,preview_usage="15")).status_code,302)
            self.assertEqual(rows(),baseline)
            from hq_workshop_stock import reviewed_receipt_estimate_batch
            # Half-penny lines must be summed exactly, not rounded individually.
            fluid2, can2 = material("Synthetic second fluid","ml","1.5","0.01")
            baseline = rows()
            item = lambda url: url.rsplit("/",1)[-1]
            selections = [(item(discs),pack,"15"),(item(other),other_pack,"5"),
                          (item(fluid),can,"0.75"),(item(fluid2),can2,"0.75")]
            with connect() as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                result = reviewed_receipt_estimate_batch(db,selections)
                self.assertEqual(result["total_pence"],1151)
                self.assertEqual([r["total_pence"] for r in result["lines"]],[750,400,1,1])
                self.assertEqual([r["receipt"] for r in result["lines"]],[pack,other_pack,can,can2])
                self.assertEqual(reviewed_receipt_estimate_batch(db,[(item(free),free_pack,"1")])["total_pence"],0)
                for bad in ([], selections * 4, [selections[0],selections[0]],
                            [selections[0],(item(discs),pack,"1")],
                            [selections[0],(item(other),pack,"1")],
                            [selections[0],(item(unknown),unknown_pack,"1")],
                            [(item(discs),pack,"0")],[(item(discs),pack,"1.5")],
                            [(item(discs),pack,"51")],[(item(discs),pack)],
                            [(item(discs),"invalid","1")]):
                    with self.assertRaises(ValueError):
                        reviewed_receipt_estimate_batch(db,bad)
            self.assertEqual(rows(),baseline)
            picker = path + "/estimate"
            self.assertEqual(app.test_client().get(picker).status_code,302)
            page = client.get(picker)
            self.assertEqual(page.status_code,200)
            self.assertIn(b"Review selected estimate",page.data)
            self.assertIn("no-store",page.headers["Cache-Control"])
            self.assertEqual(page.headers["Referrer-Policy"],"no-referrer")
            batch_query = [("page","calculator"),("quote_batch","1")]
            picker_query = []
            for item_id, receipt_id, used in selections:
                picker_query.extend([("receipt_choice",item_id+":"+receipt_id),("used",used)])
                batch_query.extend([("quote_stock",item_id),("quote_receipt",receipt_id),("quote_used",used)])
            page = client.get(picker,query_string=picker_query)
            self.assertEqual(page.status_code,200)
            self.assertIn("Combined estimate: £11.51",page.get_data(as_text=True))
            self.assertIn(b"Open reviewed estimate in private Quick Quote",page.data)
            quote = client.get("/",query_string=batch_query)
            self.assertIn(b'data-amount-pence="1151"',quote.data)
            self.assertIn(b"Use as materials estimate",quote.data)
            self.assertIn(b'id="quoteMaterials" type="number" min="0" step=".01" inputmode="decimal">',quote.data)
            self.assertIn("no-store",quote.headers["Cache-Control"])
            self.assertNotIn(b"Synthetic P80 discs",app.test_client().get("/",query_string=batch_query).data)
            for bad in (picker_query + picker_query[:2], [("receipt_choice",pack),("used","15")],
                        [("receipt_choice",item(discs)+":"+pack),("used","")]):
                response = client.get(picker,query_string=bad)
                self.assertEqual(response.status_code,400)
                self.assertNotIn(b"Open reviewed estimate in private Quick Quote",response.data)
            self.assertNotIn(b'data-amount-pence="1151"',client.get("/",query_string=batch_query+[("quote_batch","1")]).data)
            # Manual mix and explicit overlap; same receipt source is revalidated.
            from hq_workshop_stock import reviewed_paint_mix_estimate
            selected_mix = [selections[0], selections[2]]
            with connect() as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                self.assertEqual(reviewed_paint_mix_estimate(db,selected_mix,"18.00",
                    ["additional","included"])["total_pence"],2550)
                self.assertIsNone(reviewed_paint_mix_estimate(db,selected_mix,"18.00",
                    ["additional",""])["total_pence"])
                self.assertEqual(reviewed_paint_mix_estimate(db,selected_mix,"0",
                    ["included","included"])["total_pence"],0)
                for bad_mix, bad_coverage in (("",["additional","included"]),
                    ("18.001",["additional","included"]),("18",["additional"]),
                    ("18",["additional","maybe"])):
                    with self.assertRaises(ValueError):
                        reviewed_paint_mix_estimate(db,selected_mix,bad_mix,bad_coverage)
            mix_picker = [("paint_mix","18.00")]
            mix_quote = [("page","calculator"),("quote_batch","1"),("quote_paint_mix","18.00")]
            for (stock_id,receipt_id,used), decision in zip(selected_mix,["additional","included"]):
                mix_picker.extend([("receipt_choice",stock_id+":"+receipt_id),("used",used),("mix_coverage",decision)])
                mix_quote.extend([("quote_stock",stock_id),("quote_receipt",receipt_id),
                                  ("quote_used",used),("quote_mix_coverage",decision)])
            mix_page = client.get(picker,query_string=mix_picker)
            self.assertEqual(mix_page.status_code,200)
            self.assertIn("Combined estimate: £25.50",mix_page.get_data(as_text=True))
            self.assertIn(b"already in mix, excluded",mix_page.data)
            self.assertIn(b'data-amount-pence="2550"',client.get("/",query_string=mix_quote).data)
            pending = client.get(picker,query_string=[(k,"" if v=="included" else v) for k,v in mix_picker])
            self.assertIn(b"Combined estimate withheld",pending.data)
            self.assertNotIn(b"Open reviewed estimate in private Quick Quote",pending.data)
            self.assertNotIn(b'data-amount-pence="2550"',client.get("/",query_string=[
                (k,"" if v=="included" else v) for k,v in mix_quote]).data)
            self.assertNotIn(b'data-amount-pence="2550"',client.get("/",query_string=mix_quote+
                [("quote_paint_mix","18")]).data)
            self.assertNotIn(b"Synthetic P80 discs",app.test_client().get("/",query_string=mix_quote).data)
            self.assertEqual(rows(),baseline)
            self.assertEqual(post(discs,"reverse",2,uuid.uuid4().hex,target=pack,reference="Synthetic void").status_code,303)
            self.assertIn(b"Receipt estimate is unavailable",client.get("/",query_string=mix_quote).data)
            with connect() as db:
                with self.assertRaises(ValueError):
                    reviewed_receipt_estimate_batch(db,selections)
            self.assertNotIn("Estimated cost used:",preview(discs,pack,"15"))
            stale_page = client.get(picker,query_string=picker_query)
            self.assertEqual(stale_page.status_code,400)
            self.assertIn(b"Previous receipt unavailable",stale_page.data)
            self.assertIn(('value="'+item(discs)+":"+pack+'" selected').encode(),stale_page.data)
            self.assertNotIn(b"Open reviewed estimate in private Quick Quote",stale_page.data)
            self.assertIn(b"Receipt estimate is unavailable",client.get("/",query_string=batch_query).data)

    def test_receipt_preview_prefills_review_and_posts_only_on_explicit_current_confirmation(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-stock-bridge",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client=app.test_client()
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            path="/hq/workshop-stock"
            item, receipt, usage = (uuid.uuid4().hex for _ in range(3))
            url=path+"/"+item
            def post(where, data):
                return client.post(where,data=dict(csrf="test-csrf",**data)).status_code
            self.assertEqual(post(path,dict(action="create",operation=item,confirm="yes",revision=0,
                label="Synthetic P80 discs",unit="each",quantity="0",reference="Count")),303)
            self.assertEqual(post(url,dict(action="purchase",operation=receipt,confirm="yes",revision=1,
                quantity="50",purchase_cost="25",reference="Receipt 1")),303)
            work=create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Synthetic",
                email="fixture@example.invalid",phone="",make="Ford",model="Focus",model_year="",
                registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
            with connect() as db:
                db.execute("UPDATE hq_work_records SET status='approved',price_pence=50000 WHERE id=?",(work,))
            # The same saved receipt can inform an estimate and, independently,
            # a later actual usage. Neither read nor re-open is a cash movement.
            def financial_rows():
                with connect() as db:
                    return tuple(tuple(tuple(row) for row in db.execute("SELECT * FROM "+table+" ORDER BY id"))
                                 for table in ("finance_transactions","finance_bills","finance_plan"))
            def stock_rows():
                with connect() as db:
                    return (tuple(tuple(row) for row in db.execute("SELECT * FROM hq_workshop_stock WHERE id=?", (item,))),
                            tuple(tuple(row) for row in db.execute("SELECT * FROM hq_workshop_stock_events WHERE item_id=? ORDER BY revision", (item,))))
            finance_before=financial_rows()
            stock_before=stock_rows()
            job_before=read_work_record(work)
            query=dict(page="calculator",quote_stock=item,quote_receipt=receipt,quote_used="15")
            for _ in range(2):
                estimate=client.get("/",query_string=query)
                self.assertEqual(estimate.status_code,200)
                self.assertIn(b'data-amount-pence="750"',estimate.data)
                self.assertIn("no-store",estimate.headers["Cache-Control"])
            self.assertEqual(financial_rows(),finance_before)
            self.assertEqual(stock_rows(),stock_before)
            self.assertEqual(read_work_record(work),job_before)
            self.assertEqual(material_ledger_snapshot(work)["entry_count"],0)
            page=client.get(url,query_string=dict(preview_receipt=receipt,preview_usage="15")).get_data(as_text=True)
            self.assertIn('href="#review-job-material"',page)
            self.assertIn('name="allocation_receipt" value="'+receipt+'"',page)
            self.assertIn('name="quantity" value="15" readonly',page)
            self.assertIn('value="7.50" readonly',page)
            self.assertIn('<option value="">Select job</option>',page)
            self.assertNotIn('name="allocation_receipt"',client.get(url).get_data(as_text=True))
            fields=dict(action="usage",operation=usage,revision=2,quantity="15",actual_cost="7.50",
                        allocation_receipt=receipt,cost_job=work+":0",reference="Measured consumption")
            self.assertEqual(post(url,fields),409)
            self.assertEqual(post(url,dict(fields,confirm="yes")),409)
            self.assertEqual(post(url,dict(fields,confirm="yes",confirm_cost="yes",cost_job="")),409)
            self.assertEqual(post(url,dict(fields,confirm="yes",confirm_cost="yes",actual_cost="7.49")),409)
            self.assertEqual(post(url,dict(fields,confirm="yes",confirm_cost="yes",quantity="16")),409)
            self.assertEqual(material_ledger_snapshot(work)["entry_count"],0)
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",
                                            (item,)).fetchone()[0],50000)
            verified=dict(fields,confirm="yes",confirm_cost="yes")
            self.assertEqual(post(url,verified),303)
            self.assertEqual(post(url,verified),303)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["entry_count"],snap["actual_material_cost_pence"]),(1,750))
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",
                                            (item,)).fetchone()[0],35000)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock_events WHERE item_id=?",
                                            (item,)).fetchone()[0],3)
                payload=db.execute("SELECT payload FROM hq_workshop_stock_events WHERE operation=?",(usage,)).fetchone()[0]
                self.assertIn(receipt,payload)

            # The quote preview remains a non-mutating historical receipt estimate
            # after the actual measured use is saved; it is not an additional cost.
            after_usage=stock_rows()
            after_job=read_work_record(work)
            self.assertIn(b'data-amount-pence="750"',client.get("/",query_string=query).data)
            self.assertEqual(stock_rows(),after_usage)
            self.assertEqual(financial_rows(),finance_before)
            self.assertEqual(read_work_record(work),after_job)
            self.assertEqual(after_job["price_pence"],50000)
            self.assertEqual(material_ledger_snapshot(work)["entry_count"],1)
            self.assertEqual(material_ledger_snapshot(work)["actual_material_cost_pence"],750)

    def test_stock_lifecycle(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-stock-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client=app.test_client()
            path="/hq/workshop-stock"
            self.assertEqual(client.get(path).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            def post(url,action,revision,op=None,**extra):
                return client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                    action=action,revision=str(revision),operation=op or uuid.uuid4().hex,**extra))
            item=uuid.uuid4().hex
            url=path+"/"+item
            opening=dict(label="Synthetic clear",unit="ml",quantity="500",reference="Initial count")
            self.assertEqual(client.post(path,data={"action":"create"}).status_code,403)
            self.assertEqual(post(path,"create",0,item,**opening).status_code,303)
            self.assertEqual(post(path,"create",0,item,**opening).status_code,303)
            self.assertEqual(post(path,"create",0,**opening).status_code,409)
            self.assertIn(path.encode(),client.get("/hq/cost-library").data)
            self.assertEqual(app.test_client().get(url).status_code,302)
            self.assertIn(b"Unallocated",client.get(path).data)
            self.assertEqual(client.post(url,data=dict(action="classify",service_group="bodywork",group_revision="0")).status_code,403)
            self.assertEqual(post(url,"classify",1,service_group="bodywork",group_revision="0").status_code,303)
            self.assertEqual(post(url,"classify",1,service_group="shared",group_revision="0").status_code,409)
            self.assertIn(b"Bodywork &amp; paint",client.get(path).data)
            self.assertIn(b"Service group: Bodywork &amp; paint",client.get(url).data)
            with connect() as db:
                row=db.execute("SELECT revision,quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()
                self.assertEqual(tuple(row),(1,500000))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock_events WHERE item_id=?",
                                            (item,)).fetchone()[0],1)
            purchase=uuid.uuid4().hex
            self.assertEqual(post(url,"purchase",1,purchase,quantity="1000",purchase_cost="20.50",reference="Invoice A line 1").status_code,303)
            self.assertEqual(post(url,"purchase",2,quantity="1000",reference="Invoice A line 1").status_code,409)
            self.assertEqual(post(url,"purchase",1,quantity="10",reference="Stale").status_code,409)
            work=create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Synthetic",
                email="fixture@example.invalid",phone="",make="Ford",model="Focus",model_year="",
                registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
            use=uuid.uuid4().hex
            self.assertEqual(post(url,"usage",2,use,quantity="250.125",reference="Synthetic usage",work_id=work).status_code,303)
            self.assertEqual(post(url,"usage",3,quantity="2000",reference="Too much").status_code,409)
            self.assertEqual(post(url,"usage",3,quantity="1",reference="Unknown job",work_id=uuid.uuid4().hex).status_code,409)
            self.assertEqual(post(url,"reverse",3,target=purchase,reference="Not latest").status_code,409)
            self.assertEqual(post(url,"reverse",3,target=use,reference="Wrong usage").status_code,303)
            self.assertEqual(post(url,"reverse",4,target=use,reference="Repeat").status_code,409)
            self.assertEqual(post(url,"purchase",4,quantity="1",reference="Invoice B",purchase_cost="").status_code,303)
            page=client.get(url)
            self.assertEqual(page.status_code,200)
            self.assertIn("no-store",page.headers["Cache-Control"])
            self.assertIn(b"1501.000",page.data)
            self.assertIn(b"Unknown",page.data)
            self.assertIn(b"20.50",page.data)
            self.assertEqual(post(url,"archive",5).status_code,409)
            self.assertEqual(post(url,"count",5,quantity="0",reference="Physical recount").status_code,303)
            self.assertEqual(post(url,"archive",6).status_code,303)
            self.assertEqual(post(url,"purchase",7,quantity="1",reference="Archived").status_code,409)
            self.assertEqual(post(url,"restore",7).status_code,303)
            self.assertEqual(post(url,"rename",8,label="Synthetic clear renamed").status_code,303)
            self.assertIn(b"Synthetic clear renamed",client.get(path).data)
            with connect() as db:
                row=db.execute("SELECT * FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()
                self.assertEqual((row["quantity"],row["revision"],row["archived"]),(0,9,0))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock_events WHERE item_id=?",(item,)).fetchone()[0],9)
                self.assertEqual(db.execute("SELECT purchase_pence FROM hq_workshop_stock_events WHERE operation=?",(purchase,)).fetchone()[0],2050)
            row=read_work_record(work)
            self.assertEqual((row["revision"],row["status"],row["price_pence"]),(0,"draft",None))


    def test_combined_stock_cost_and_reversal(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-stock-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client=app.test_client()
            path="/hq/workshop-stock"
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            def post(url,action,revision,op=None,**extra):
                return client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                    action=action,revision=str(revision),operation=op or uuid.uuid4().hex,**extra))
            item=uuid.uuid4().hex
            url=path+"/"+item
            self.assertEqual(post(path,"create",0,item,label="Synthetic primer",unit="ml",
                quantity="1000",reference="Count").status_code,303)
            work=create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Synthetic",
                email="fixture@example.invalid",phone="",make="Ford",model="Focus",model_year="",
                registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
            # Explicitly seed an approved synthetic job, never a live record.
            with connect() as db:
                db.execute("UPDATE hq_work_records SET status='approved',price_pence=50000 WHERE id=?",(work,))
            op=uuid.uuid4().hex
            values=dict(quantity="100.125",reference="Measured use",cost_job=work+":0",confirm_cost="yes",actual_cost="4.25")
            self.assertEqual(post(url,"usage",1,op,**values).status_code,303)
            self.assertEqual(post(url,"usage",1,op,**values).status_code,303)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["revision"],snap["entry_count"],snap["actual_material_cost_pence"]),(1,1,425))
            self.assertEqual(post(url,"usage",2,**values).status_code,409)
            entry=snap["entries"][0]["entry_id"]
            with self.assertRaises(ValueError):
                void_work_material(work,entry,1,"test-owner")
            replacement=correct_work_material_cost(work,entry,dict(operation_id=uuid.uuid4().hex,
                reason="Correct invoice allocation",actual_cost_pounds="5.10"),1,"test-owner")
            self.assertEqual(material_ledger_snapshot(work)["actual_material_cost_pence"],510)
            self.assertEqual(post(url,"reverse",2,target=op,reference="Stale job",job_revision="1").status_code,409)
            self.assertEqual(post(url,"reverse",2,target=op,reference="Wrong quantity",job_revision="2").status_code,303)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["revision"],snap["entry_count"],snap["actual_material_cost_pence"]),(3,0,None))
            self.assertEqual(post(url,"usage",3,quantity="1",reference="Unknown cost",
                cost_job=work+":3",confirm_cost="yes",actual_cost="").status_code,303)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["entry_count"],snap["unknown_cost_count"],snap["actual_material_cost_pence"]),(1,1,None))
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],999000)
                self.assertIsNotNone(db.execute("SELECT voided_at FROM hq_work_material_entries WHERE entry_id=?",(replacement,)).fetchone()[0])
            self.assertEqual(read_work_record(work)["price_pence"],50000)
            # Completed-job stock and cost must be amended together, explicitly,
            # without changing status/price or deducting the same usage twice.
            with connect() as db:
                db.execute("UPDATE hq_work_records SET status='completed' WHERE id=?", (work,))
            page=client.get(url)
            self.assertIn(b'For a completed job only', page.data)
            self.assertIn((work+":4").encode(), page.data)
            late=dict(quantity="10",reference="Missed measured consumption",
                      cost_job=work+":4",confirm_cost="yes",actual_cost="2.50")
            self.assertEqual(post(url,"usage",4,**late).status_code,409)
            stale=dict(late,cost_job=work+":3",completed_review="yes")
            self.assertEqual(post(url,"usage",4,**stale).status_code,409)
            # Already posted quantity cannot be deducted again, even with approval.
            self.assertEqual(post(url,"usage",4,**dict(late,quantity="1",completed_review="yes")).status_code,409)
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],999000)
            late["completed_review"]="yes"
            late_op=uuid.uuid4().hex
            self.assertEqual(post(url,"usage",4,late_op,**late).status_code,303)
            self.assertEqual(post(url,"usage",4,late_op,**late).status_code,303)
            self.assertEqual(post(url,"usage",5,**dict(late,cost_job=work+":5")).status_code,409)
            snap=material_ledger_snapshot(work)
            self.assertEqual((snap["revision"],snap["entry_count"],snap["unknown_cost_count"]),(5,2,1))
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],989000)
                linked=db.execute("SELECT entry_id FROM hq_workshop_stock_material_links WHERE stock_operation=?",(late_op,)).fetchone()[0]
                self.assertEqual(db.execute("SELECT actual_cost_pence FROM hq_work_material_entries WHERE entry_id=?",(linked,)).fetchone()[0],250)
            corrected=correct_work_material_cost(work,linked,dict(operation_id=uuid.uuid4().hex,
                reason="Revised invoice evidence",actual_cost_pounds="3.00",completed_review="yes"),5,"test-owner")
            reversal=dict(target=late_op,reference="Erroneous consumption",job_revision="6")
            self.assertEqual(post(url,"reverse",5,**reversal).status_code,409)
            self.assertEqual(post(url,"reverse",5,**dict(reversal,job_revision="5",completed_review="yes")).status_code,409)
            reverse_op=uuid.uuid4().hex
            reversal["completed_review"]="yes"
            self.assertEqual(post(url,"reverse",5,reverse_op,**reversal).status_code,303)
            self.assertEqual(post(url,"reverse",5,reverse_op,**reversal).status_code,303)
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],999000)
                self.assertIsNotNone(db.execute("SELECT voided_at FROM hq_work_material_entries WHERE entry_id=?",(corrected,)).fetchone()[0])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM hq_workshop_stock_events WHERE operation=?",(late_op,)).fetchone()[0],1)
            row=read_work_record(work)
            self.assertEqual((row["revision"],row["status"],row["price_pence"]),(7,"completed",50000))
            self.assertEqual(material_ledger_snapshot(work)["entry_count"],1)
            # A previous stock-only deduction is not permission to deduct again.
            self.assertEqual(post(url,"usage",6,quantity="15",reference="Stock only",work_id=work).status_code,303)
            self.assertEqual(post(url,"usage",7,**dict(late,quantity="15",cost_job=work+":7")).status_code,409)
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],984000)
            self.assertEqual(read_work_record(work)["revision"],7)
            # Cost-only allocation of the exact already deducted movement.
            with connect() as db:
                original=db.execute("SELECT operation FROM hq_workshop_stock_events WHERE item_id=? AND reference='Stock only'",(item,)).fetchone()[0]
            self.assertIn(b"Allocate existing usage without changing stock",client.get(url).data)
            link=dict(target=original,reference="Reviewed invoice",job_revision="7",
                      confirm_cost="yes",actual_cost="3.75")
            self.assertEqual(post(url,"link_cost",7,**link).status_code,409)
            link["completed_review"]="yes"
            self.assertEqual(post(url,"link_cost",7,**dict(link,job_revision="6")).status_code,409)
            self.assertEqual(post(url,"link_cost",7,**dict(link,target=uuid.uuid4().hex)).status_code,409)
            link_op=uuid.uuid4().hex
            self.assertEqual(post(url,"link_cost",7,link_op,**link).status_code,303)
            self.assertEqual(post(url,"link_cost",7,link_op,**link).status_code,303)
            self.assertEqual(post(url,"link_cost",8,**dict(link,job_revision="8")).status_code,409)
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],984000)
                allocated=db.execute("SELECT entry_id FROM hq_workshop_stock_material_links WHERE stock_operation=?",(original,)).fetchone()[0]
                self.assertEqual(db.execute("SELECT quantity_milli,actual_cost_pence FROM hq_work_material_entries WHERE entry_id=?",(allocated,)).fetchone()[:],(15000,375))
            self.assertIn(b"Withdraw cost allocation only",client.get(url).data)
            replacement=correct_work_material_cost(work,allocated,dict(operation_id=uuid.uuid4().hex,
                reason="Updated cost evidence",actual_cost_pounds="4.00",completed_review="yes"),8,"test-owner")
            withdraw=dict(target=link_op,reference="Wrong cost allocation",job_revision="9",completed_review="yes")
            self.assertEqual(post(url,"unlink_cost",8,**dict(withdraw,job_revision="8")).status_code,409)
            withdrawal=uuid.uuid4().hex
            self.assertEqual(post(url,"unlink_cost",8,withdrawal,**withdraw).status_code,303)
            self.assertEqual(post(url,"unlink_cost",8,withdrawal,**withdraw).status_code,303)
            self.assertEqual(material_ledger_snapshot(work)["entry_count"],1)
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],984000)
                self.assertIsNotNone(db.execute("SELECT voided_at FROM hq_work_material_entries WHERE entry_id=?",(replacement,)).fetchone()[0])
            self.assertEqual(post(url,"link_cost",9,**dict(link,job_revision="10",actual_cost="")).status_code,303)
            self.assertEqual(post(url,"unlink_cost",10,**dict(withdraw,job_revision="11")).status_code,409)
            self.assertEqual(post(url,"reverse",10,target=original,reference="Correct physical usage",
                job_revision="11",completed_review="yes").status_code,303)
            self.assertEqual(post(url,"link_cost",11,**dict(link,job_revision="12")).status_code,409)
            with connect() as db:
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],999000)
            self.assertEqual(material_ledger_snapshot(work)["entry_count"],1)
            row=read_work_record(work)
            self.assertEqual((row["revision"],row["status"],row["price_pence"]),(12,"completed",50000))


    def test_purchase_debit_evidence_without_quantity_or_cash_change(self):
        from hq_workshop_stock import purchase_debit, purchase_digest, purchase_links
        from hq_job_expense_evidence import preview, prepare_schema, save, withdraw, active_links
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as tmp, patch.dict(os.environ, {
            "HQ_DATA_DIR":tmp,"HQ_SESSION_SECRET":"synthetic-stock-test",
            "GOOGLE_CLIENT_ID":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic",
            "HQ_ALLOWED_GOOGLE_EMAIL":"owner@example.invalid"}), app.app_context():
            client=app.test_client()
            path="/hq/workshop-stock"
            self.assertEqual(client.get(path).status_code,302)
            with client.session_transaction() as sess, auth_db() as db:
                sess.update(hq_sid=issue_session(db,"test-owner"),csrf="test-csrf",google_sub="test-owner")
            def post(url,action,revision,op=None,**extra):
                return client.post(url,data=dict(csrf="test-csrf",confirm="yes",
                    action=action,revision=str(revision),operation=op or uuid.uuid4().hex,**extra))
            item, purchase, tx = [uuid.uuid4().hex for _ in range(3)]
            url=path+"/"+item
            self.assertEqual(post(path,"create",0,item,label="Synthetic clearcoat",unit="ml",
                quantity="10",reference="Count").status_code,303)
            self.assertEqual(post(url,"purchase",1,purchase,quantity="100",
                purchase_cost="20.50",reference="Synthetic invoice").status_code,303)
            with connect() as db:
                prepare_schema(db)
                db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                    (tx,"2026-11-30","Synthetic supplier",-2050,"materials",1,0))
                choice=tx+":"+purchase_digest(purchase_debit(db,tx))
            self.assertIn(b"Synthetic supplier",client.get(url).data)
            self.assertNotIn(b"Synthetic supplier",app.test_client().get("/book").data)
            form=dict(target=purchase,purchase_debit=choice,reference="Exact invoice evidence")
            self.assertEqual(post(url,"link_purchase",2,**dict(form,purchase_debit=tx+":"+"0"*64)).status_code,409)
            work=create_native_work(dict(operation_id=uuid.uuid4().hex,customer_name="Synthetic",
                email="fixture@example.invalid",phone="",make="Ford",model="Focus",model_year="",
                registration="AB22 AAA",kind="job",service="Bodywork & Paint",customer_tier="trade"))
            entry=uuid.uuid4().hex
            with connect() as db:
                db.execute("INSERT INTO hq_work_expense_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (entry,work,uuid.uuid4().hex,"fingerprint","other","Synthetic expense",2050,
                     "Synthetic invoice","actor","2026-11-30",None,None))
                proposal=preview(db,entry,tx,"Synthetic duplicate")
                save(db,entry,tx,"Synthetic duplicate",proposal["approval"],uuid.uuid4().hex,"actor")
                target=active_links(db)[0]["id"]
            self.assertEqual(post(url,"link_purchase",2,**form).status_code,409)
            with connect() as db:
                withdraw(db,target,"Wrong evidence",uuid.uuid4().hex,"actor")
            op=uuid.uuid4().hex
            self.assertEqual(post(url,"link_purchase",2,op,**form).status_code,303)
            with connect() as db:
                with self.assertRaisesRegex(ValueError,"stock purchase"):
                    preview(db,entry,tx,"Synthetic duplicate")
            self.assertEqual(post(url,"link_purchase",2,op,**form).status_code,303)
            self.assertEqual(post(url,"link_purchase",3,**form).status_code,409)
            self.assertEqual(post(url,"reverse",3,target=purchase,reference="Wrong receipt").status_code,409)
            self.assertIn(b"Current recorded match",client.get(url).data)
            with connect() as db:
                self.assertEqual(len(purchase_links(db)),1)
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],110000)
                self.assertEqual(db.execute("SELECT amount FROM finance_transactions WHERE id=?",(tx,)).fetchone()[0],-2050)
                db.execute("UPDATE finance_transactions SET revision=revision+1 WHERE id=?",(tx,))
            self.assertIn(b"Stale",client.get(url).data)
            withdrawal=uuid.uuid4().hex
            self.assertEqual(post(url,"unlink_purchase",3,withdrawal,target=op,reference="Source changed").status_code,303)
            self.assertEqual(post(url,"unlink_purchase",3,withdrawal,target=op,reference="Source changed").status_code,303)
            self.assertEqual(post(url,"reverse",4,target=purchase,reference="Wrong receipt").status_code,303)
            with connect() as db:
                self.assertEqual(len(purchase_links(db)),0)
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],10000)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],1)

            # One supplier payment, two equal-priced receipts, and a remaining
            # unrelated classified portion. Selection must use numbered lines.
            from hq_finance_splits import save as save_split
            split_tx, p1, p2 = [uuid.uuid4().hex for _ in range(3)]
            self.assertEqual(post(url,"purchase",5,p1,quantity="100",purchase_cost="20.50",
                reference="Invoice line one").status_code,303)
            self.assertEqual(post(url,"purchase",6,p2,quantity="100",purchase_cost="20.50",
                reference="Invoice line two").status_code,303)
            with connect() as db:
                db.execute("INSERT INTO finance_transactions VALUES(?,?,?,?,?,?,?)",
                    (split_tx,"2026-11-30","Synthetic multi-item supplier",-6000,"materials",1,0))
            lines=[dict(category="materials",pence=-2050),dict(category="materials",pence=-2050),
                   dict(category="materials",pence=-1900)]
            save_split(split_tx,0,"save",lines,"actor")
            with connect() as db:
                choices=[split_tx+":"+purchase_digest(purchase_debit(db,split_tx,i))+":"+str(i)
                         for i in (1,2,3)]
            self.assertIn(choices[0].encode(),client.get(url).data)
            first=dict(target=p1,purchase_debit=choices[0],reference="Invoice line one")
            second=dict(target=p2,purchase_debit=choices[1],reference="Invoice line two")
            self.assertEqual(post(url,"link_purchase",7,**dict(first,purchase_debit=choices[2])).status_code,409)
            link1=uuid.uuid4().hex
            self.assertEqual(post(url,"link_purchase",7,link1,**first).status_code,303)
            self.assertEqual(post(url,"link_purchase",8,**dict(second,purchase_debit=choices[0])).status_code,409)
            with connect() as db:
                with self.assertRaisesRegex(ValueError,"stock purchase"):
                    preview(db,entry,split_tx,"Same line",1)
                proposal=preview(db,entry,split_tx,"Distinct line",2)
                save(db,entry,split_tx,"Distinct line",proposal["approval"],uuid.uuid4().hex,"actor",2)
                target=active_links(db)[0]["id"]
            self.assertEqual(post(url,"link_purchase",8,**second).status_code,409)
            with connect() as db:
                withdraw(db,target,"Wrong evidence",uuid.uuid4().hex,"actor")
            link2=uuid.uuid4().hex
            self.assertEqual(post(url,"link_purchase",8,link2,**second).status_code,303)
            self.assertIn(b"split line 2",client.get(url).data)
            from datetime import date
            from hq_monthly_target import current_month_report
            report=current_month_report(date(2026,12,2),"2026-11")
            material=report["materials_cash"]
            self.assertEqual((material["total"],material["stock"],material["job"],material["unmatched"]),(8050,4100,0,3950))
            self.assertEqual(sum(row["amount"] for row in material["rows"]),8050)
            self.assertFalse(report["bank_verified"])
            self.assertIsNone(current_month_report(date(2026,12,2),"2026-10")["materials_cash"]["total"])
            with connect() as db:
                proposal=preview(db,entry,tx,"Independent direct job expense")
                save(db,entry,tx,"Independent direct job expense",proposal["approval"],uuid.uuid4().hex,"actor")
            material=current_month_report(date(2026,12,2),"2026-11")["materials_cash"]
            self.assertEqual((material["stock"],material["job"],material["unmatched"]),(4100,2050,1900))
            with connect() as db:
                self.assertEqual(len(purchase_links(db)),2)
                self.assertEqual(db.execute("SELECT quantity FROM hq_workshop_stock WHERE id=?",(item,)).fetchone()[0],210000)
                self.assertEqual(db.execute("SELECT amount FROM finance_transactions WHERE id=?",(split_tx,)).fetchone()[0],-6000)
            save_split(split_tx,1,"save",lines,"actor")
            self.assertIn(b"Stale",client.get(url).data)
            material=current_month_report(date(2026,12,2),"2026-11")["materials_cash"]
            self.assertEqual((material["stock"],material["job"],material["unmatched"],material["stale_stock"]),(0,2050,6000,2))
            with connect() as db:
                withdraw(db,active_links(db)[0]["id"],"Synthetic withdrawal",uuid.uuid4().hex,"actor")
            self.assertEqual(post(url,"unlink_purchase",9,target=link2,reference="Revised invoice split").status_code,303)
            with connect() as db:
                with self.assertRaisesRegex(ValueError,"stock purchase"):
                    preview(db,entry,split_tx,"Stale sibling blocks reuse",2)
            self.assertEqual(post(url,"unlink_purchase",10,target=link1,reference="Revised invoice split").status_code,303)
            with connect() as db:
                self.assertEqual(len(purchase_links(db)),0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM finance_transactions").fetchone()[0],2)
