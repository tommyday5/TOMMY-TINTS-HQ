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


def refund_period(db, ledger):
    """Attribute actual refund-period cash only if every original invoice has one service.

    A multi-service receipt does not identify which service was refunded.
    Never prorate, alter invoice balances or move cash to the receipt month.
    """
    from hq_refund_receipt_links import report as refund_report

    movements = {}
    for entry in ledger["entries"]:
        if not (entry["reviewed"] or entry["split"]):
            continue
        pence = -sum(line["pence"] for line in entry["lines"]
                     if line["category"] == "customer_refund" and line["pence"] < 0)
        if pence:
            movements[entry["id"]] = pence
    groups = defaultdict(int)
    seen = set()
    matched = unknown = stale = 0
    for link in refund_report(db):
        ref = link["row"]["refund_id"]
        if ref not in movements:
            continue
        if not link["current"]:
            stale += 1
            continue
        data = link["data"]
        amount = movements[ref]
        if ref in seen or data["refund"]["amount"] != -amount:
            raise ValueError("Refund attribution evidence overlaps or does not conserve cash.")
        seen.add(ref)
        matched += amount
        receipt = data["receipt"]
        allocations = receipt["allocations"] if "allocations" in receipt else [receipt["allocation"]]
        services = set()
        for allocation in allocations:
            job = db.execute("""SELECT service FROM hq_work_records
                WHERE id=? AND customer_id=? AND kind='job'""",
                (allocation["work_id"], allocation["customer_id"])).fetchone()
            services.add(job["service"].strip() if job and isinstance(job["service"], str) else "")
        if len(services) == 1 and "" not in services:
            groups[next(iter(services))] += amount
        else:
            unknown += amount
    total = sum(movements.values())
    attributed = sum(groups.values())
    if attributed + unknown != matched or matched > total:
        raise ValueError("Refund attribution totals inconsistent.")
    return dict(total=total if movements else None, attributed=attributed if movements else None,
                ambiguous_service=unknown if movements else None,
                unmatched=total-matched if movements else None,
                groups=sorted(groups.items(), key=lambda item: (-item[1], item[0])),
                matched_count=len(seen), count=len(movements), stale=stale, bank_verified=False)


def settlement_service_period(db, matches):
    """Separate gross payout evidence by service, never extra cash or sales.

    Matches already passed retained statement, proposal and native deposit
    comparison. Revalidate Square member observations and allocation revisions.
    DNA without invoice members, stale members and overlapping payments remain
    unattributed. Fees are attributed only by exact evidence, never prorated.
    """
    import json
    from collections import Counter
    from hq_settlement_review import payment_member, provider_fee_comparison

    total = sum(amounts["gross"] for _, amounts in matches)
    candidates = []
    allocation_counts, payment_counts = Counter(), Counter()
    for preview, amounts in matches:
        evidence = preview["evidence"]
        kind = evidence["proposal_kind"]
        table = {"Square payment": "hq_square_settlement_reviews",
                 "Square combined payout": "hq_square_batch_reviews"}.get(kind)
        if not table:
            continue
        try:
            row = db.execute(f"SELECT * FROM {table} WHERE id=? AND state='proposed' AND manifest=?",
                             (evidence["proposal_id"], evidence["proposal_manifest"])).fetchone()
            if not row:
                raise ValueError("Missing proposal.")
            data = json.loads(row["evidence"])
            members = data["members"] if kind == "Square combined payout" else [data]
            if not members or len(members) > 20:
                raise ValueError("Missing or oversized membership.")
            current = []
            for member in members:
                actual = payment_member(db, member["allocation_id"],
                                        {"ref": evidence["source"], "day": data["source_date"]})
                if any(member.get(key) != value for key, value in actual.items()):
                    raise ValueError("Retained payment member changed.")
                if type(actual["gross"]) is not int or actual["gross"] <= 0:
                    raise ValueError("Invalid member amount.")
                current.append(actual)
            if (sum(m["gross"] for m in current) != amounts["gross"]
                    or len({m["allocation_id"] for m in current}) != len(current)
                    or len({m["payment_id"] for m in current}) != len(current)):
                raise ValueError("Payout membership does not conserve gross.")
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
        allocation_counts.update(m["allocation_id"] for m in current)
        payment_counts.update(m["payment_id"] for m in current)
        candidates.append((current, data, amounts["fee"]))
    groups = defaultdict(int)
    fee_groups = defaultdict(int)
    total_fees = sum(amounts["fee"] for _, amounts in matches)
    missing_job = matched = 0
    for members, data, documented_fee in candidates:
        if any(allocation_counts[m["allocation_id"]] != 1
               or payment_counts[m["payment_id"]] != 1 for m in members):
            continue
        services = {}
        for member in members:
            amount = member["gross"]
            matched += amount
            job = db.execute("""SELECT w.service FROM hq_receivable_allocations a
                JOIN hq_receivables r ON a.invoice_id=r.id
                JOIN hq_work_records w ON w.id=r.work_id AND w.customer_id=r.customer_id
                AND w.kind='job' WHERE a.id=?""", (member["allocation_id"],)).fetchone()
            service = job["service"].strip() if job and isinstance(job["service"], str) else ""
            services[member["allocation_id"]] = service
            if service:
                groups[service] += amount
            else:
                missing_job += amount
        # A payout whose entire current membership belongs to one service
        # needs no proration. Mixed-service payouts use only exact, current
        # per-payment fee reviews retained in the proposal.
        distinct = set(services.values())
        if len(distinct) == 1 and "" not in distinct:
            fee_groups[next(iter(distinct))] += documented_fee
        elif data.get("provider_fees") is not None:
            try:
                comparison = provider_fee_comparison(db, members, documented_fee)
                if comparison != data["provider_fees"]:
                    raise ValueError("Retained provider fee review changed.")
            except (ValueError, TypeError, KeyError, OverflowError):
                continue
            for fee in comparison["known"]:
                service = services.get(fee["allocation_id"])
                if service:
                    fee_groups[service] += fee["fee_pence"]
    attributed = sum(groups.values())
    if attributed + missing_job != matched or matched > total:
        raise ValueError("Settlement service totals inconsistent.")
    attributed_fees = sum(fee_groups.values())
    if not 0 <= attributed_fees <= total_fees:
        raise ValueError("Settlement fee attribution totals inconsistent.")
    return dict(gross=total if matches else None, attributed=attributed if matches else None,
                withheld_fees=total_fees if matches else None,
                attributed_fees=attributed_fees if matches else None,
                unattributed_fees=total_fees-attributed_fees if matches else None,
                fee_groups=sorted(fee_groups.items(), key=lambda item: (-item[1], item[0])),
                without_job=missing_job if matches else None,
                unmatched=total-matched if matches else None,
                groups=sorted(groups.items(), key=lambda item: (-item[1], item[0])),
                bank_verified=False)
