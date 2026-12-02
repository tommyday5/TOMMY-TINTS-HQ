"""Current material cash attribution, not inventory valuation or COGS."""
import json

from hq_workshop_stock import purchase_links, purchase_current, purchase_debit, purchase_amount
from hq_job_expense_evidence import active_links, current


def material_cash_review(db, ledger):
    """Partition reviewed material cash once, by exact current evidence identity.

    Cash period uses transaction dates, not receipt/usage timestamps. Never
    infer that unallocated cash is overhead or that stock purchases are job costs.
    """
    entries = {entry["id"]: entry for entry in ledger["entries"]}
    cash = {}
    for entry in entries.values():
        if not (entry["reviewed"] or entry["split"]):
            continue
        for number, line in enumerate(entry["lines"], 1):
            if line["category"] == "materials" and line["pence"] < 0:
                cash[(entry["id"], number if entry["split"] else None)] = -line["pence"]
    used = set()
    rows = []
    stock = job = stale_stock = stale_job = 0

    def allocate(key, amount, kind, **details):
        if key in used or cash.get(key) != amount:
            raise ValueError("Material cash evidence does not conserve classified debits.")
        used.add(key)
        rows.append(dict(transaction=key[0], split_line=key[1], amount=amount,
                         kind=kind, **details))

    for link in purchase_links(db):
        fields = json.loads(link["payload"])
        ref, line = fields["transaction"], fields.get("split_line")
        if ref not in entries:
            continue
        if not purchase_current(db, link):
            stale_stock += 1
            continue
        amount = purchase_amount(purchase_debit(db, ref, line))
        target = db.execute("""SELECT purchase_pence FROM hq_workshop_stock_events
            WHERE operation=? AND item_id=? AND action='purchase'
            AND NOT EXISTS (SELECT 1 FROM hq_workshop_stock_events x
                WHERE x.reverses=hq_workshop_stock_events.operation)""",
            (fields["target"], link["item_id"])).fetchone()
        if not target or target["purchase_pence"] != amount:
            raise ValueError("Stock purchase evidence no longer matches its receipt.")
        allocate((ref, line), amount, "stock", item=link["item_id"])
        stock += amount

    for link in active_links(db):
        ref = link["transaction_id"]
        data = json.loads(link["payload"])["data"]
        key = (ref, data.get("split_line"))
        if key not in cash:
            continue
        if not current(db, link):
            stale_job += 1
            continue
        amount = data["expense"]["allocated_cost_pence"]
        allocate(key, amount, "job", work=data["expense"]["work_id"])
        job += amount

    for key, amount in cash.items():
        if key not in used:
            rows.append(dict(transaction=key[0], split_line=key[1],
                             amount=amount, kind="unmatched"))
    total = sum(cash.values())
    residual = total - stock - job
    if residual < 0 or sum(row["amount"] for row in rows) != total:
        raise ValueError("Material cash reconciliation is inconsistent.")
    return dict(total=total if cash else None, stock=stock if cash else None,
                job=job if cash else None, unmatched=residual if cash else None,
                stale_stock=stale_stock, stale_job=stale_job, rows=rows)
