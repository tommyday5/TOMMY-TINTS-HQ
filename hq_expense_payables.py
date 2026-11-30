"""Current recorded commitments and classified expense cash review, not accounting."""
from datetime import date

EXPENSE_CATEGORIES = ("materials", "fuel", "insurance", "rent_utilities",
                      "equipment", "subscriptions", "vehicle", "processor_fee")


def expense_review(ledger):
    """Use the classified cash ledger once; never infer accrued costs or refunds."""
    categories = {}
    unresolved = other = count = 0
    for entry in ledger["entries"]:
        for line in entry["lines"]:
            amount, category = line["pence"], line["category"]
            if amount >= 0:
                continue
            if not (entry["reviewed"] or entry["split"]) or category in (
                    "unclassified", "other", "loan", "director_repayment", "customer_income"):
                unresolved -= amount
            elif category in EXPENSE_CATEGORIES:
                categories[category] = categories.get(category, 0) - amount
                count += 1
            else:
                other -= amount
    total = sum(categories.values())
    if total + unresolved + other != ledger["outgoing"]:
        raise ValueError("Expense review does not reconcile to recorded outflows.")
    return dict(categories=sorted(categories.items()), total=total if count else None,
                unresolved=unresolved if ledger["entries"] else None,
                other=other if ledger["entries"] else None, count=count)


def commitment_review(db, today):
    """Current recorded bill state, not a historical payable balance or bank proof."""
    from hq_bill_allocations import active_by_bill
    allocated = active_by_bill(db)
    start = today.replace(day=1)
    groups = {}
    details = []
    for row in db.execute("SELECT * FROM finance_bills ORDER BY due,id"):
        due = date.fromisoformat(row["due"])
        amount = row["amount"]
        if type(amount) is not int or amount < 0:
            raise ValueError("Invalid recorded commitment amount.")
        state = row["status"]
        paid = allocated.get(row['id'],{}).get('amount',0)
        remaining = amount-paid if state=='planned' else None
        if state == "planned":
            group = ("archived_unpaid" if row["archived"] else
                     "overdue" if due < today else "due_today" if due == today
                     else "future")
        elif state == "reported_paid":
            try:
                stamp = date.fromisoformat(row["status_date"] or "")
            except ValueError:
                stamp = None
            if not stamp or stamp > today:
                group = "paid_date_review"
            elif stamp >= start:
                group = "paid_this_month"
            else:
                group = "paid_earlier"
        elif state == "cancelled":
            group = "cancelled"
        else:
            group = "unknown_state"
        bucket = groups.setdefault(group, dict(count=0, amount=0))
        bucket["count"] += 1
        bucket["amount"] += amount
        if remaining is not None:
            bucket['remaining'] = bucket.get('remaining',0)+remaining
        details.append(dict(id=row["id"], name=row["name"], amount=amount,
                            allocated=paid, remaining=remaining, due=row["due"], paid_date=row["status_date"],
                            archived=bool(row["archived"]), group=group))
    # Show actionable records first; aggregates always cover all recorded rows.
    order = ("overdue", "due_today", "archived_unpaid", "paid_date_review",
             "unknown_state", "future", "paid_this_month", "paid_earlier", "cancelled")
    details.sort(key=lambda row: (order.index(row["group"]), row["due"], row["id"]))
    return dict(groups=groups, rows=details[:100], count=len(details))
