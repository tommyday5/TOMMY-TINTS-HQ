"""Private current completed-job contribution review, not monthly or final profit."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from hq_work_cost_overview import cost_overview_in_snapshot

def recorded_completion_day(db, work_id, revision):
    """Only an unambiguous canonical status audit establishes a recording day."""
    events = db.execute("""SELECT revision,before_value,after_value,created_at
        FROM hq_work_audit WHERE work_id=? AND action='status'
        ORDER BY revision DESC,id""", (work_id,)).fetchall()
    if not events or len({e["revision"] for e in events}) != len(events):
        return None
    event = events[0]
    if not 0 < event["revision"] <= revision:
        return None
    try:
        before = json.loads(event["before_value"])
        after = json.loads(event["after_value"])
        if before != {"status":"in_progress","kind":"job"} or after != {"status":"completed","kind":"job"}:
            return None
        when = datetime.fromisoformat(event["created_at"])
        if when.utcoffset() is None:
            return None
        return when.astimezone(ZoneInfo("Europe/London")).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def exposure(db, start=None, through=None):
    groups = {}
    services = {}
    period_services = {}
    period_review = []
    rows = []
    period = dict(count=0, comparable=0, missing=0, undated=0, outside=0,
                  price=None, costs=None, difference=None)
    for job in db.execute("""SELECT w.id, w.revision, COALESCE(a.is_archived,0) AS archived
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
        if start is not None and through is not None:
            day = recorded_completion_day(db, job["id"], job["revision"])
            if day is None:
                period["undated"] += 1
            elif not start <= day <= through:
                period["outside"] += 1
            else:
                period["count"] += 1
                month_group = period_services.setdefault((bool(job["archived"]), service), dict(
                    service=service or None, archived=bool(job["archived"]), count=0,
                    comparable=0, missing=0, price=None, costs=None, difference=None,
                    labour=None, materials=None, expenses=None))
                month_group["count"] += 1
                if difference is None:
                    period["missing"] += 1
                    month_group["missing"] += 1
                    if len(period_review) < 100:
                        period_review.append(dict(id=job["id"], service=service or None,
                            archived=bool(job["archived"]), day=day, reasons=reasons))
                else:
                    for bucket in (period, month_group):
                        bucket["comparable"] += 1
                        for key, value in (("price",price),("costs",recorded),("difference",difference)):
                            bucket[key] = (bucket[key] or 0) + value
                    for key, value in components:
                        month_group[key] = (month_group[key] or 0) + value
        if len(rows) < 100:
            rows.append(dict(id=job["id"], service=cost["service"], archived=bool(job["archived"]),
                price=price, known=cost["partial_known_three_ledger_pence"],
                difference=difference, reasons=reasons))
    service_rows = [services[key] for key in sorted(services,
                    key=lambda key: (key[0], not bool(key[1]), key[1].casefold(), key[1]))]
    month_rows = [period_services[key] for key in sorted(period_services,
                  key=lambda key: (key[0], not bool(key[1]), key[1].casefold(), key[1]))]
    for key in ("count", "comparable", "missing"):
        if sum(g[key] for g in month_rows) != period[key]:
            raise ValueError("Monthly service counts do not reconcile.")
    for key in ("price", "costs", "difference"):
        values = [g[key] for g in month_rows if g[key] is not None]
        if (sum(values) if values else None) != period[key]:
            raise ValueError("Monthly service amounts do not reconcile.")
    return dict(groups=groups, services=service_rows, rows=rows, count=sum(g["count"] for g in groups.values()),
                period=period, period_services=month_rows, period_review=period_review,
                final_profit=None, reconciled=False)
