"""Private current completed-job contribution review, not monthly or final profit."""
from hq_work_cost_overview import cost_overview_in_snapshot

def exposure(db):
    groups = {}
    services = {}
    rows = []
    for job in db.execute("""SELECT w.id, COALESCE(a.is_archived,0) AS archived
        FROM hq_work_records w LEFT JOIN hq_work_archive_state a ON a.work_id=w.id
        WHERE w.kind='job' AND w.status='completed'
        ORDER BY w.created_at DESC,w.id""").fetchall():
        cost = cost_overview_in_snapshot(db, job["id"])
        group = groups.setdefault("Archived" if job["archived"] else "Active", dict(
            count=0, comparable=0, missing=0, price=None, costs=None, difference=None))
        service = cost["service"].strip() if isinstance(cost["service"], str) else ""
        service_group = services.setdefault((bool(job["archived"]), service), dict(
            service=service or None, archived=bool(job["archived"]), count=0,
            comparable=0, missing=0, price=None, costs=None, difference=None,
            labour=None, materials=None, expenses=None))
        group["count"] += 1
        service_group["count"] += 1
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
            for bucket in (group, service_group):
                bucket["comparable"] += 1
                for key, value in (("price",price),("costs",recorded),("difference",difference)):
                    bucket[key] = (bucket[key] or 0) + value
            components = (("labour", cost["labour_recorded_total_pence"]),
                          ("materials", cost["material_recorded_total_pence"]),
                          ("expenses", cost["expense_recorded_total_pence"]))
            if any(type(value) is not int or value < 0 for _, value in components):
                raise ValueError("Invalid recorded cost component.")
            if sum(value for _, value in components) != recorded:
                raise ValueError("Recorded cost components do not reconcile.")
            for key, value in components:
                service_group[key] = (service_group[key] or 0) + value
        else:
            group["missing"] += 1
            service_group["missing"] += 1
        if len(rows) < 100:
            rows.append(dict(id=job["id"], service=cost["service"], archived=bool(job["archived"]),
                price=price, known=cost["partial_known_three_ledger_pence"],
                difference=difference, reasons=reasons))
    service_rows = [services[key] for key in sorted(services,
                    key=lambda key: (key[0], not bool(key[1]), key[1].casefold(), key[1]))]
    return dict(groups=groups, services=service_rows, rows=rows, count=sum(g["count"] for g in groups.values()),
                final_profit=None, reconciled=False)
