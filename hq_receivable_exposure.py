"""Current native invoice exposure, not historical accruals or verified bank cash."""
from datetime import date


def exposure(db, today):
    """Read all current invoice records, using current reported allocations through today.

    Archive is a display state, not evidence that a debt is extinguished.
    Disputed and archived open balances remain separate from ordinary issued debt.
    Current lifecycle/revisions cannot reconstruct a historical as-of report.
    """
    through = today.isoformat()
    rows = db.execute("""SELECT r.id,r.invoice_ref,r.issue_date,r.due_date,r.amount_pence,
        r.status,r.archived,c.name AS customer_name,
        COALESCE(SUM(CASE WHEN a.status='reported' AND a.received_on<=?
            THEN a.amount_pence ELSE 0 END),0) AS allocated,
        COALESCE(SUM(CASE WHEN a.status='reported' AND a.received_on>?
            THEN a.amount_pence ELSE 0 END),0) AS future
        FROM hq_receivables r JOIN hq_customers c ON c.id=r.customer_id
        LEFT JOIN hq_receivable_allocations a ON a.invoice_id=r.id
        WHERE r.status IN ('issued','disputed')
        GROUP BY r.id ORDER BY r.due_date,r.invoice_ref,r.id""",(through,through))
    bands = dict(not_due=0, days_1_30=0, days_31_60=0, days_61_90=0, days_91_plus=0)
    ordinary = disputed = archived = invoiced = allocated = future = overdue = 0
    count = future_invoices = 0
    open_rows = []
    open_count = 0
    for row in rows:
        issue = date.fromisoformat(row["issue_date"])
        due = date.fromisoformat(row["due_date"])
        amount, paid, later = row["amount_pence"], row["allocated"], row["future"]
        if (any(type(v) is not int for v in (amount,paid,later))
                or amount <= 0 or min(paid,later)<0 or paid+later>amount or due<issue):
            raise ValueError("Invalid invoice or allocation arithmetic.")
        if issue>today:
            future_invoices += 1
            continue
        count += 1
        invoiced += amount
        allocated += paid
        future += later
        remaining = amount-paid
        days = max(0,(today-due).days)
        if row["archived"]:
            archived += remaining
            kind = "Archived — review"
        elif row["status"]=="disputed":
            disputed += remaining
            kind = "Disputed — review"
        else:
            ordinary += remaining
            kind = "Issued"
            if days:
                overdue += remaining
            band = ("not_due" if days==0 else "days_1_30" if days<=30 else
                    "days_31_60" if days<=60 else "days_61_90" if days<=90 else "days_91_plus")
            bands[band] += remaining
        if remaining:
            open_count += 1
        if remaining and len(open_rows)<100:
            open_rows.append(dict(id=row["id"],ref=row["invoice_ref"],customer=row["customer_name"],
                due=row["due_date"],days=days,remaining=remaining,kind=kind))
    # Totals cover the complete ledger; the review queue is a bounded display.
    return dict(count=count,invoiced=invoiced if count else None,
                allocated=allocated if count else None,ordinary=ordinary if count else None,
                overdue=overdue if count else None,disputed=disputed if count else None,
                archived=archived if count else None,bands=bands if count else None,
                future=future,future_invoices=future_invoices,open_count=open_count,
                rows=open_rows,bank_verified=False)
