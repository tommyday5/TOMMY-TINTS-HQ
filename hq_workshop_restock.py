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
from hq_workshop_supplier_prices import decorate, load_prices, paint_total, price_label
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
                if request.method == "POST":
                    if request.content_length is None or request.content_length > 4096:
                        abort(413)
                    if not secrets.compare_digest(request.form.get("csrf",""),csrf):
                        abort(403)
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        if flag_view:
                            if request.form.get("action") not in ("low", "out"):
                                raise ValueError("Use the shopping checklist to edit an existing plan")
                            if request.form.get("item_id") not in {
                                row["id"] for row in flag_matches(rows(db), query)
                            }:
                                raise ValueError("Select a matching saved material")
                        apply(db, request.form)
                    except ValueError as exc:
                        db.rollback()
                        error, status = str(exc), 409
                    else:
                        db.commit()
                        if flag_view:
                            item_id = request.form["item_id"]
                            session["workshop_flag_saved"] = item_id
                            return redirect(flag_url(query, item_id),303)
                        return redirect("/hq/workshop-stock/shopping",303)
                all_rows = rows(db)
                price_month, prices = load_prices()
                decorate(all_rows, prices)
                saved = session.pop("workshop_flag_saved", None) if flag_view else None
                return render_template("hq_workshop_restock.html",rows=all_rows,csrf=csrf,error=error,
                    flag_view=flag_view,query=query,matches=flag_matches(all_rows,query) if flag_view else [],
                    saved=saved, price_month=price_month, paint_estimate=paint_total(all_rows) if not flag_view and prices else None,
                    price_reference=[price_label(code, size, net) for (code, size), net in prices.items()]),status,{"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow"}
        except (sqlite3.Error,OSError):
            abort(503)
