"""Owner-only catalogue plans with synthetic prices, never inventory or orders."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from flask import Blueprint, Flask
from hq_workshop_restock import register, schema, supplier_matches, paint_id
from hq_workshop_supplier_prices import load_prices

# Code/pack identifiers from the two supplier pages. Pricing in tests is synthetic.
LARGE = 'B00 B10 B12 B16 B17 B19 B20 B23 B548 B81 B88 B89 B94 B95'.split()
SMALL = ('B15 B18 B21 B22 B26 B27 B28 B29 B298 B31 B33 B34 B35 B36 B37 B38 B39 '
         'B40 B41 B42 B43 B44 B45 B46 B47 B48 B49 B52 B529F B539 B54 B56 B57 B58 '
         'B60 B63 B70 B72 B77 B78 B79 B73 B909 B969 B97 B98 B99 B885').split()
EFFECT = 'BW78 BW79 BW86 BW87 BW88 BW89'.split()
UNPRICED = {'B12', 'B15', 'B23'}
CATALOGUE = {(code,size):None if code in UNPRICED else 1000
             for codes,size in ((LARGE,3500),(SMALL,1000),(EFFECT,110)) for code in codes}
URL = '/hq/workshop-stock/shopping'

class PaintCatalogueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.db"
        with closing(self.conn()) as db, db:
            db.execute('CREATE TABLE hq_workshop_stock (id TEXT PRIMARY KEY,label TEXT,label_key TEXT,unit TEXT,quantity INTEGER,revision INTEGER,archived INTEGER)')
            db.execute('CREATE TABLE hq_workshop_stock_events (item_id TEXT,action TEXT,payload TEXT)')
            db.execute('INSERT INTO hq_workshop_stock VALUES (?,?,?,?,?,?,?)',('a'*32,'Masking tape','masking','each',7,1,0))
            schema(db)
        app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        app.testing = True
        app.secret_key = 'fixture'
        bp = Blueprint('restock_test', __name__)
        register(bp)
        app.register_blueprint(bp)
        self.client = app.test_client()
        env = json.dumps({'month':'2026-11','rows':[[code,size,net] for (code,size),net in CATALOGUE.items()]})
        for p in [patch.dict('os.environ', {'HQ_OCTOBASE_SHOPPING_PRICES':env}),
                  patch('hq_auth.configured',return_value=True),
                  patch('hq_auth.active_session',return_value={'owner':True}),
                  patch('hq_workshop_restock.storage_ready',return_value=True),
                  patch('hq_workshop_restock.connect',side_effect=self.conn),
                  patch('hq_workshop_stock.tables')]:
            p.start()
            self.addCleanup(p.stop)
        with self.client.session_transaction() as session:
            session['csrf'], session['google_sub'] = 'csrf', 'fixture-owner'

    def conn(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def add(self, code, size, q=None, csrf='csrf'):
        return self.client.post(URL,query_string={'view':'flag','q':q or code},
             data={'action':'paint-add','item_id':paint_id(code,size),'csrf':csrf})

    def test_every_supplier_code_searches_without_any_paint_stock_rows(self):
        self.assertEqual(len(CATALOGUE),68)
        self.assertEqual(sum(net is not None for net in CATALOGUE.values()),65)
        browse = self.client.get(URL,query_string={'view':'flag'}).get_data(as_text=True)
        self.assertIn('Octobase supplier paint (68)',browse)
        for code,size in CATALOGUE:
            with self.subTest(code=code,size=size):
                self.assertIn((code,size),[(r['code'],r['size']) for r in supplier_matches(CATALOGUE,code.lower())])
                html = self.client.get(URL,query_string={'view':'flag','q':code.lower()}).get_data(as_text=True)
                self.assertIn(f'value="{paint_id(code,size)}"',html)
                self.assertEqual(self.add(code,size).status_code,303)
        with closing(self.conn()) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM hq_workshop_paint_plan WHERE active=1').fetchone()[0],68)
            self.assertEqual(db.execute('SELECT count(*) FROM hq_workshop_stock').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM hq_workshop_stock_events').fetchone()[0],0)

    def test_vat_unknown_quantities_idempotence_and_remove(self):
        for key in [('B00',3500),('B12',3500),('B00',3500)]:
            self.assertEqual(self.add(*key).status_code,303)
        self.assertEqual(self.add('B00',1000).status_code,409)
        self.assertEqual(self.add('B00',3500,q='B12').status_code,409)
        self.assertEqual(self.add('B00',3500,csrf='wrong').status_code,403)
        response = self.client.get(URL)
        self.assertIn('£12.00 including VAT',response.get_data(as_text=True))
        self.assertIn('1 paint line is missing',response.get_data(as_text=True))
        args={'item_id':paint_id('B00',3500),'csrf':'csrf','revision':'1','action':'paint-edit','packs':'2'}
        self.assertEqual(self.client.post(URL,data=args).status_code,303)
        self.assertEqual(self.client.post(URL,data=args).status_code,409)
        self.assertIn('£24.00 including VAT', self.client.get(URL).get_data(as_text=True))
        self.assertEqual(self.client.post(URL,data={**args,'revision':'2','action':'paint-remove'}).status_code,303)
        html=self.client.get(URL).get_data(as_text=True)
        self.assertNotIn('£24.00 including VAT',html)
        self.assertIn('No paint total yet.',html)

    def test_catalogue_hidden_to_guest_and_current_stock_plan_not_duplicated(self):
        with patch('hq_auth.active_session',return_value=None):
            self.assertEqual(self.client.get(URL,query_string={'view':'flag','q':'B00'}).status_code,302)
        with closing(self.conn()) as db, db:
            db.execute('UPDATE hq_workshop_stock SET label=?,unit=? WHERE id=?', ('Octobase B00 White','ml','a'*32))
            db.execute("INSERT INTO hq_workshop_restock VALUES (?,?,?,?,?,?,?,?,?)",
                       ('a'*32,'low','needed',3500000,1,0,1,1,'now'))
        self.assertEqual(self.add('B00',3500).status_code,409)
        self.assertIn('£12.00 including VAT',self.client.get(URL).get_data(as_text=True))

    def test_custom_supplies_preserve_existing_paint_and_stock_and_total(self):
        self.assertEqual(self.add('B00',3500).status_code,303)
        self.assertEqual(self.client.post(URL,data=dict(action='paint-check',
            item_id=paint_id('B00',3500),revision='1',csrf='csrf')).status_code,303)

        def add_supply(label, packs='1', price='', basis='net', csrf='csrf', flag=False):
            return self.client.post(URL,query_string={'view':'flag','q':label} if flag else {},
                data=dict(action='supply-add',label=label,packs=packs,price=price,price_basis=basis,csrf=csrf))

        with closing(self.conn()) as db:
            saved_paint = tuple(db.execute('SELECT * FROM hq_workshop_paint_plan').fetchone())
        self.assertEqual(add_supply('5 L thinners','2','12.50').status_code,303)
        self.assertEqual(add_supply('5 L  THINNERS','2','12.50').status_code,303)
        self.assertEqual(add_supply('5 L thinners','3','12.50').status_code,409)
        self.assertEqual(add_supply('Clear coat / lacquer',price='18.25',basis='gross',flag=True).status_code,303)
        self.assertEqual(add_supply('Body filler').status_code,303)
        self.assertEqual(add_supply('Masking paper',price='0').status_code,409)
        self.assertEqual(add_supply('Masking paper',price='-12').status_code,409)
        self.assertEqual(add_supply('Masking tape',csrf='wrong').status_code,403)
        with patch('hq_auth.active_session',return_value=None):
            self.assertEqual(add_supply('Masking tape').status_code,302)
        with closing(self.conn()) as db:
            supply = db.execute("SELECT * FROM hq_workshop_supply_plan WHERE label='5 L thinners'").fetchone()
        edit=dict(item_id='supply:'+supply['id'],csrf='csrf',revision='1',action='supply-edit',
                  packs='1',price='12.50',price_basis='net')
        html=self.client.get(URL).get_data(as_text=True)
        self.assertIn('£60.25 including VAT',html)  # £12 paint, £30 thinners and £18.25 lacquer
        self.assertIn('£12.00 including VAT',html)
        self.assertIn('1 line is missing a price or quantity',html)
        self.assertIn('Body filler',html)
        self.assertEqual(self.client.post(URL,data=edit).status_code,303)
        self.assertEqual(self.client.post(URL,data=edit).status_code,409)
        self.assertEqual(self.client.post(URL,data={**edit,'action':'supply-check','revision':'2'}).status_code,303)
        self.assertIn('£45.25 including VAT',self.client.get(URL).get_data(as_text=True))
        self.assertEqual(self.client.post(URL,data={**edit,'action':'supply-remove','revision':'3'}).status_code,303)
        self.assertIn('£30.25 including VAT',self.client.get(URL).get_data(as_text=True))
        with closing(self.conn()) as db:
            self.assertEqual(tuple(db.execute('SELECT * FROM hq_workshop_paint_plan').fetchone()),saved_paint)
            self.assertEqual(tuple(db.execute('SELECT id,quantity,revision FROM hq_workshop_stock').fetchone()),('a'*32,7,1))
            self.assertEqual(db.execute('SELECT count(*) FROM hq_workshop_stock_events').fetchone()[0],0)
