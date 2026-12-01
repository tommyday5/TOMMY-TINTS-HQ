"""Current owner-reviewed receipt attribution, never independent bank verification."""
from collections import defaultdict
from hq_receipt_statement_links import report, group_report


def service_period(db, ledger):
    """Conserve positive recorded customer-income lines; never add receipt links to cash.

    Only exact current single/grouped receipt links qualify. Invoice allocation
    pennies are attributed to the current linked canonical job service, not
    inferred from description, price, quote, or job completion. Refunds and
    processor settlements are outside this gross direct receipt view.
    """
    direct = {}
    for entry in ledger["entries"]:
        if not (entry["reviewed"] or entry["split"]):
            continue
        pence = sum(line["pence"] for line in entry["lines"]
                    if line["category"] == "customer_income" and line["pence"] > 0)
        if pence:
            direct[entry["id"]] = pence
    groups = defaultdict(int)
    seen_tx, seen_alloc = set(), set()
    missing_job = matched = stale = 0
    for link in report(db) + group_report(db):
        ref = link["row"]["transaction_id"]
        if ref not in direct:
            continue
        if not link["current"]:
            stale += 1
            continue
        data = link["data"]
        allocations = data["allocations"] if "allocations" in data else [data["allocation"]]
        if (ref in seen_tx or any(a["id"] in seen_alloc for a in allocations)
                or len({a["id"] for a in allocations}) != len(allocations)
                or any(type(a["amount_pence"]) is not int or a["amount_pence"] <= 0
                       for a in allocations)
                or sum(a["amount_pence"] for a in allocations) != direct[ref]):
            raise ValueError("Receipt attribution evidence overlaps or does not conserve cash.")
        seen_tx.add(ref)
        matched += direct[ref]
        for allocation in allocations:
            seen_alloc.add(allocation["id"])
            job = db.execute("""SELECT service FROM hq_work_records
                WHERE id=? AND customer_id=? AND kind='job'""",
                (allocation["work_id"], allocation["customer_id"])).fetchone()
            service = job["service"].strip() if job and isinstance(job["service"], str) else ""
            if service:
                groups[service] += allocation["amount_pence"]
            else:
                missing_job += allocation["amount_pence"]
    total = sum(direct.values())
    attributed = sum(groups.values())
    if attributed + missing_job != matched or matched > total:
        raise ValueError("Receipt attribution totals inconsistent.")
    return dict(total=total if direct else None, attributed=attributed if direct else None,
                without_job=missing_job if direct else None, unmatched=total-matched if direct else None,
                groups=sorted(groups.items(), key=lambda item: (-item[1], item[0])),
                matched_count=len(seen_tx), count=len(direct), stale=stale, bank_verified=False)
