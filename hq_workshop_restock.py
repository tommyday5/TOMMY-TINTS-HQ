"""Owner-only restock intentions linked to existing workshop stock IDs.

No supplier order, quantity movement, price change, expense or payment.
One editable pack choice per existing material in this first slice.
"""
from contextlib import closing
from datetime import datetime, timezone
import re
import secrets
import sqlite3
from urllib.parse import urlencode

from flask import abort, redirect, render_template, request, session
from customer_request_store import connect, storage_ready
from hq_auth import required
from hq_workshop_supplier_prices import CODE, decorate, load_prices, paint_total, pounds, price_label, with_vat
from hq_workshop_groups import LABELS, schema as groups_schema


def schema(db):
    groups_schema(db)
    db.execute("""CREATE TABLE IF NOT EXISTS hq_workshop_restock (
        item_id TEXT PRIMARY KEY REFERENCES hq_workshop_stock(id),
        signal TEXT NOT NULL CHECK(signal IN ('low','out')),
        priority TEXT NOT NULL CHECK(priority IN ('review','needed','wait')),
        pack_size INTEGER CHECK(pack_size>0),
        packs INTEGER CHECK(packs>0),
        checked INTEGER NOT NULL CHECK(checked IN (0,1)),
        active INTEGER NOT NULL CHECK(active IN (0,1)),
        revision INTEGER NOT NULL CHECK(revision>0),
        updated_at TEXT NOT NULL)""")

    db.execute("""CREATE TABLE IF NOT EXISTS hq_workshop_paint_plan (
        code TEXT NOT NULL,
        size_ml INTEGER NOT NULL CHECK(size_ml BETWEEN 1 AND 25000),
        packs INTEGER NOT NULL CHECK(packs BETWEEN 1 AND 9999),
        checked INTEGER NOT NULL CHECK(checked IN (0,1)),
        active INTEGER NOT NULL CHECK(active IN (0,1)),
        revision INTEGER NOT NULL CHECK(revision>0),
        PRIMARY KEY(code,size_ml))""")


    db.execute("""CREATE TABLE IF NOT EXISTS hq_workshop_supply_plan (
        id TEXT PRIMARY KEY,
        label TEXT NOT NULL,
        label_key TEXT NOT NULL UNIQUE,
        packs INTEGER NOT NULL CHECK(packs BETWEEN 1 AND 9999),
        price_pence INTEGER CHECK(price_pence BETWEEN 1 AND 10000000),
        price_basis TEXT NOT NULL CHECK(price_basis IN ('net','gross')),
        checked INTEGER NOT NULL CHECK(checked IN (0,1)),
        active INTEGER NOT NULL CHECK(active IN (0,1)),
        revision INTEGER NOT NULL CHECK(revision>0))""")


def supply_values(form):
    packs = form.get("packs", "")
    price = form.get("price", "").strip()
    basis = form.get("price_basis")
    if not re.fullmatch(r"[1-9][0-9]{0,3}", packs):
        raise ValueError("Enter a whole pack quantity from 1 to 9999")
    if basis not in ("net", "gross"):
        raise ValueError("Choose whether your pack price includes VAT")
    if not price:
        return int(packs), None, basis
    if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,2})?", price):
        raise ValueError("Enter the price per pack in pounds, like 12.50, or leave it blank")
    whole, _, fractional = price.partition(".")
    pence = int(whole) * 100 + int(fractional.ljust(2, "0"))
    if not 1 <= pence <= 10000000:
        raise ValueError("Enter a positive pack price up to £100,000 or leave it blank")
    return int(packs), pence, basis


def apply_supply(db, form, flag_view):
    action = form.get("action")
    if action == "supply-add":
        label = " ".join(form.get("label", "").split())
        if not label or len(label) > 100 or not label.isprintable():
            raise ValueError("Enter a supply name up to 100 characters")
        values = supply_values(form)
        key = label.casefold()
        old = db.execute("SELECT * FROM hq_workshop_supply_plan WHERE label_key=?", (key,)).fetchone()
        if old and old["active"]:
            if values == tuple(old[k] for k in ("packs", "price_pence", "price_basis")):
                return  # Retry or double-tap must not touch the existing line.
            raise ValueError("That supply is already on the list. Edit its price or quantity there.")
        if old:
            db.execute("""UPDATE hq_workshop_supply_plan SET label=?,packs=?,price_pence=?,
                price_basis=?,checked=0,active=1,revision=revision+1 WHERE id=?""",
                (label, *values, old["id"]))
        else:
            db.execute("INSERT INTO hq_workshop_supply_plan VALUES (?,?,?,?,?,?,0,1,1)",
                       (secrets.token_hex(16), label, key, *values))
        return
    item = re.fullmatch(r"supply:([a-f0-9]{32})", form.get("item_id", ""))
    if flag_view or not item:
        raise ValueError("Select an existing custom supply from the shopping list")
    old = db.execute("SELECT * FROM hq_workshop_supply_plan WHERE id=? AND active=1", (item[1],)).fetchone()
    if not old or form.get("revision") != str(old["revision"]):
        raise ValueError("Shopping list changed; review the latest row")
    packs, price, basis, checked = (old[k] for k in ("packs", "price_pence", "price_basis", "checked"))
    active = 1
    if action == "supply-edit":
        values = supply_values(form)
        if values != (packs, price, basis):
            checked = 0
        packs, price, basis = values
    elif action == "supply-remove":
        active = 0
    elif action in ("supply-check", "supply-uncheck"):
        checked = int(action == "supply-check")
    else:
        raise ValueError("Select a valid supply checklist action")
    db.execute("""UPDATE hq_workshop_supply_plan SET packs=?,price_pence=?,price_basis=?,
        checked=?,active=?,revision=revision+1 WHERE id=?""", (packs, price, basis, checked, active, item[1]))


def supply_rows(db):
    output = []
    for row in db.execute("SELECT * FROM hq_workshop_supply_plan WHERE active=1 ORDER BY label_key"):
        unit_price = row["price_pence"]
        gross = None if unit_price is None else row["packs"] * unit_price
        if gross is not None and row["price_basis"] == "net":
            gross = with_vat(gross)
        output.append(dict(row, id="supply:" + row["id"], custom_supply=True, archived=0,
            group_label="Workshop supplies", priority="review", signal="buy",
            price_value=f"{unit_price // 100}.{unit_price % 100:02d}" if unit_price is not None else "",
            line_label=pounds(gross) + " incl. VAT" if gross is not None else "Price not entered",
            supply_gross_pence=gross))
    return output


def shopping_estimate(all_rows):
    lines = [r for r in all_rows if r.get("active") and not r.get("archived")]
    priced = [gross for r in lines if (gross := r.get("supplier_gross_pence", r.get("supply_gross_pence"))) is not None]
    return dict(gross=pounds(sum(priced)) if priced else None, missing=len(lines) - len(priced))


def paint_id(code, size):
    return f"paint:{code}:{size}"


def paint_rows(db, prices):
    result = []
    for row in db.execute("SELECT * FROM hq_workshop_paint_plan WHERE active=1 ORDER BY code,size_ml"):
        code, size = row["code"], row["size_ml"]
        result.append(dict(row, id=paint_id(code, size), label=f"Octobase {code}", unit="ml",
            pack_size=size*1000, archived=0, group_label="Bodywork / Paint", priority="needed",
            signal="buy", catalogue_paint=True, octobase_paint=True,
            supplier_options=[price_label(code, size, prices.get((code, size)))]))
    return result


def supplier_matches(prices, query, active_keys=()):
    # Supplier codes and sizes are distinct from the owner's saved stock names.
    terms = query.casefold().split()
    return [dict(code=code, size=size, price=price_label(code, size, net),
                 active=(code,size) in active_keys)
            for (code,size),net in sorted(prices.items())
            if all(term in f"octobase octoral {price_label(code,size,None).split(' · price')[0].casefold()}"
                   for term in terms)]


def stock_paint_keys(active_rows, prices):
    return {(row["supplier_code"], row["pack_size"] // 1000)
            for row in active_rows if not row.get("catalogue_paint") and row.get("active")
            and not row["archived"] and row.get("supplier_code") and row.get("pack_size")
            and row.get("packs") and row["pack_size"] % 1000 == 0
            and (row["supplier_code"],row["pack_size"] // 1000) in prices}


def apply_paint(db, form, prices, query, flag_view):
    item = form.get("item_id", "")
    match = re.fullmatch(rf"paint:({CODE}):([1-9][0-9]{{0,4}})", item)
    if not match or int(match[2]) > 25000:
        raise ValueError("Select a supplier paint and exact tin size")
    key = (match[1], int(match[2]))
    action = form.get("action")
    old = db.execute("SELECT * FROM hq_workshop_paint_plan WHERE code=? AND size_ml=?", key).fetchone()
    if action == "paint-add" and flag_view:
        if key not in {(r["code"], r["size"]) for r in supplier_matches(prices, query)}:
            raise ValueError("Select a matching paint from the supplier list")
        stock = rows(db)
        decorate(stock, prices)
        if key in stock_paint_keys(stock, prices):
            raise ValueError("This exact paint and tin size is already on your shopping list")
        if old and old["active"]:
            return  # Double taps do not add a second tin or reset a checked line.
        count, checked, active = 1, 0, 1
    elif not flag_view and old and old["active"]:
        if form.get("revision") != str(old["revision"]):
            raise ValueError("Shopping list changed; review the latest row")
        count, checked, active = old["packs"], old["checked"], 1
        if action == "paint-edit":
            value = form.get("packs", "")
            if not re.fullmatch(r"[1-9][0-9]{0,3}", value):
                raise ValueError("Enter a whole positive tin quantity (up to 9999)")
            count = int(value)
            if count != old["packs"]:
                checked = 0
        elif action in ("paint-check", "paint-uncheck"):
            checked = int(action == "paint-check")
        elif action == "paint-remove":
            active = 0
        else:
            raise ValueError("Select a valid paint checklist action")
    else:
        raise ValueError("Select an active paint checklist item")
    db.execute("""INSERT INTO hq_workshop_paint_plan(code,size_ml,packs,checked,active,revision)
       VALUES(?,?,?,?,?,?) ON CONFLICT(code,size_ml) DO UPDATE SET packs=excluded.packs,
       checked=excluded.checked,active=excluded.active,revision=excluded.revision""",
       (*key,count,checked,active,old["revision"]+1 if old else 1))


def rows(db):
    return [dict(r, group_label=LABELS[r["service_group"]]) for r in db.execute("""SELECT s.id,s.label,s.unit,s.archived,
        COALESCE(g.service_group,'unallocated') AS service_group,
        (SELECT json_extract(e.payload,'$.catalogue_pack')
           FROM hq_workshop_stock_events e
           WHERE e.item_id=s.id AND e.action='create_catalogue'
           LIMIT 1) AS usual_pack,r.signal,r.priority,r.pack_size,r.packs,
        r.checked,r.active,r.revision,r.updated_at
        FROM hq_workshop_stock s LEFT JOIN hq_workshop_restock r ON r.item_id=s.id
        LEFT JOIN hq_workshop_stock_groups g ON g.item_id=s.id
        WHERE s.archived=0 OR r.active=1
        ORDER BY s.archived,service_group,s.label_key""")]


def flag_matches(all_rows, query):
    """Search saved labels only; codes embedded in labels are not inferred."""
    terms = query.casefold().split()
    return [row for row in all_rows if not row["archived"] and terms
            and all(term in row["label"].casefold() for term in terms)]


def flag_url(query, item_id=None):
    return "/hq/workshop-stock/shopping?" + urlencode({"view": "flag", "q": query}) + (
        "#flag-" + item_id if item_id else "")


def apply(db, form):
    from hq_workshop_stock import ref, number, MAX_Q
    item_id = ref(form.get("item_id"))
    item = db.execute("SELECT * FROM hq_workshop_stock WHERE id=?", (item_id,)).fetchone()
    if not item:
        raise ValueError("Select an existing workshop material")
    old = db.execute("SELECT * FROM hq_workshop_restock WHERE item_id=?", (item_id,)).fetchone()
    revision = form.get("revision", "")
    if not isinstance(revision,str) or not re.fullmatch(r"[0-9]{1,10}",revision):
        raise ValueError("Invalid shopping-list revision")
    revision = int(revision)
    action = form.get("action")
    current = old["revision"] if old else 0
    if action in ("low","out") and not item["archived"]:
        # Repeated initial tap is safe; never overwrite an existing active plan.
        if old and old["active"] and old["signal"] == action and revision in (current,current-1):
            return
    if revision != current:
        raise ValueError("Shopping list changed; review the latest row")
    if item["archived"] and action != "remove":
        raise ValueError("Archived material cannot be planned for restock")
    if action in ("low","out"):
        if old and old["active"]:
            raise ValueError("Edit or remove the existing shopping row first")
        values = (action,"review",None,None,0,1)
    elif action in ("edit","check","uncheck","remove") and old and old["active"]:
        values = [old[k] for k in ("signal","priority","pack_size","packs","checked","active")]
        if action == "edit":
            signal, priority = form.get("signal"), form.get("priority")
            if signal not in ("low","out") or priority not in ("review","needed","wait"):
                raise ValueError("Select a valid stock signal and priority")
            size_text, packs_text = form.get("pack_size",""), form.get("packs","")
            size = number(size_text,3,MAX_Q) if size_text else None
            if packs_text and not re.fullmatch(r"[1-9][0-9]{0,3}",packs_text):
                raise ValueError("Enter a whole positive pack count (up to 9999)")
            packs = int(packs_text) if packs_text else None
            if size == 0 or (size is not None and item["unit"] == "each" and size % 1000):
                raise ValueError("Pack size must be positive, whole for each, or blank")
            if (size is None) != (packs is None):
                raise ValueError("Enter both pack size and count, or leave both unknown")
            # Changed purchase intentions need a new shopping check.
            if (size,packs) != (old["pack_size"],old["packs"]):
                values[4] = 0
            values[:4] = (signal,priority,size,packs)
        elif action == "remove":
            values[5] = 0
        else:
            values[4] = int(action == "check")
    else:
        raise ValueError("Select an active shopping-list action")
    values = tuple(values)
    if old and values == tuple(old[k] for k in ("signal","priority","pack_size","packs","checked","active")):
        return
    db.execute("""INSERT INTO hq_workshop_restock
        (item_id,signal,priority,pack_size,packs,checked,active,revision,updated_at)
        VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET
        signal=excluded.signal,priority=excluded.priority,pack_size=excluded.pack_size,
        packs=excluded.packs,checked=excluded.checked,active=excluded.active,
        revision=excluded.revision,updated_at=excluded.updated_at""",
        (item_id,*values,current+1,datetime.now(timezone.utc).isoformat()))


def register(bp):
    @bp.route("/hq/workshop-stock/shopping",methods=["GET","POST"])
    @required
    def workshop_restock():
        if not storage_ready():
            abort(503)
        csrf = session.get("csrf")
        if not csrf or not session.get("google_sub"):
            abort(403)
        flag_view = request.args.get("view") == "flag"
        query = request.args.get("q", "")[:100].strip()
        error, status = None, 200
        try:
            with closing(connect()) as db, db:
                from hq_workshop_stock import tables
                tables(db)
                schema(db)
                db.commit()
                price_month, prices = load_prices()
                if request.method == "POST":
                    if request.content_length is None or request.content_length > 4096:
                        abort(413)
                    if not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        action = request.form.get("action", "")
                        if action.startswith("supply-"):
                            apply_supply(db, request.form, flag_view)
                        elif action.startswith("paint-"):
                            apply_paint(db, request.form, prices, query, flag_view)
                        else:
                            if flag_view:
                                if request.form.get("action") not in ("low", "out"):
                                    raise ValueError("Use the shopping checklist to edit an existing plan")
                                if request.form.get("item_id") not in {
                                    row["id"] for row in flag_matches(rows(db), query)
                                }:
                                    raise ValueError("Select a matching saved material")
                            apply(db, request.form)
                            if request.form.get("action") == "edit" and prices:
                                affected = [r for r in rows(db) if r["id"] == request.form.get("item_id")]
                                decorate(affected, prices)
                                active_paint = {(r["code"],r["size_ml"]) for r in paint_rows(db, prices)}
                                if stock_paint_keys(affected, prices) & active_paint:
                                    raise ValueError("This exact supplier tin is already on the list; edit its quantity there")
                    except ValueError as exc:
                        db.rollback()
                        error, status = str(exc), 409
                    else:
                        db.commit()
                        if flag_view and action in ("low", "out"):
                            item_id = request.form["item_id"]
                            session["workshop_flag_saved"] = item_id
                            return redirect(flag_url(query, item_id),303)
                        return redirect("/hq/workshop-stock/shopping",303)
                stock_rows = rows(db)
                catalogue_rows = paint_rows(db, prices)
                all_rows = stock_rows + catalogue_rows
                decorate(all_rows, prices)
                custom = supply_rows(db)
                all_rows += custom
                active_keys = stock_paint_keys(stock_rows, prices) | {
                    (r["code"],r["size_ml"]) for r in catalogue_rows
                }
                saved = session.pop("workshop_flag_saved", None) if flag_view else None
                return render_template("hq_workshop_restock.html",rows=all_rows,csrf=csrf,error=error,
                    flag_view=flag_view,query=query,matches=flag_matches(stock_rows,query) if flag_view else [],
                    paint_matches=supplier_matches(prices,query,active_keys) if flag_view else [],
                    saved=saved, price_month=price_month, supply_form=request.form if error and request.form.get("action") == "supply-add" else {},
                    shopping_estimate=shopping_estimate(all_rows) if custom and not flag_view else None, paint_estimate=paint_total(all_rows) if not flag_view and (prices or catalogue_rows) else None,
                    price_reference=[price_label(code, size, net) for (code, size), net in prices.items()]),status,{"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow"}
        except (sqlite3.Error,OSError):
            abort(503)
