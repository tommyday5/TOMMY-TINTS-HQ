"""Private current completed-job contribution review, not monthly or final profit."""
from hq_work_cost_overview import cost_overview_in_snapshot

def exposure(db):
    groups = {}
    rows = []
    for job in db.execute("""SELECT w.id, COALESCE(a.is_archived,0) AS archived
        FROM hq_work_records w LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE w.kind='job' AND w.status='completed'
        ORDER BY w.created_at DESC,w.id""").fetchall():
        cost = cost_overview_in_snapshot(db, job["id"])
        group = groups.setdefault("Archived" if job["archived"] else "Active", dict(
            count=0, comparable=0, missing=0, price=None, costs=None, difference=None))
        group["count"] += 1
        price = cost["approved_sale_price"]
        recorded = cost["recorded_three_ledger_total_pence"]
        if price is not None and (type(price) is not int or price < 0):
            raise ValueError("Invalid recorded job price.")
        # A retained historical baseline may overlap detailed records; do not
        # include it or treat the recorded detail as reconciled historical costs.
        reasons = []
        if price is None:
            reasons.append("Selling price missing")
        for prefix, label in (("labour","Labour"),("material","Materials"),("expense","Expenses")):
            if not cost[prefix+"_entry_count"]:
                reasons.append(label+" not recorded")
            elif cost[prefix+"_unknown_count"]:
                reasons.append(label+" cost missing")
        if cost["historical_cost_baseline"] is not None:
            reasons.append("Historical baseline requires separate review")
        difference = None
        if not reasons and recorded is not None:
            if type(recorded) is not int or recorded < 0:
                raise ValueError("Invalid recorded job cost.")
            difference = price - recorded
            group["comparable"] += 1
            for key, value in (("price",price),("costs",recorded),("difference",difference)):
                group[key] = (group[key] or 0) + value
        else:
            group["missing"] += 1
        if len(rows) < 100:
            rows.append(dict(id=job["id"], service=cost["service"], archived=bool(job["archived"]),
                price=price, known=cost["partial_known_three_ledger_pence"],
                difference=difference, reasons=reasons))
    return dict(groups=groups, rows=rows, count=sum(g["count"] for g in groups.values()),
                final_profit=None, reconciled=False)
