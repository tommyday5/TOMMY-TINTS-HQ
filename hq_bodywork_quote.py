"""Owner-only bodywork planning helpers; no prices or customer records are written."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from statistics import median
from collections import Counter


def actual_hour_reference(jobs, reference_counts, service):
    """Compare exact single-service jobs with unique references and recorded time."""
    if not isinstance(reference_counts, dict):
        raise ValueError("Can't verify unique job references in the worksheet")
    # Count the supplied detailed rows too: a stale or inconsistent full-sheet
    # count must not allow a second representation of the same job into guidance.
    detailed_counts = Counter(job["job_id"] for job in jobs.values())
    stages = []
    for job in jobs.values():
        count = reference_counts.get(job["job_id"])
        if (type(count) is not int or count != 1 or detailed_counts[job["job_id"]] != 1
                or job.get("services") != [service]
                or job.get("status", "").casefold() not in {"paid", "completed", "awaiting payment"}):
            continue
        value = (job.get("worksheet") or {}).get("actual_hours")
        if not value:
            continue
        try:
            hours = Decimal(value)
        except (InvalidOperation, TypeError, ValueError):
            continue
        if hours.is_finite() and Decimal(0) < hours <= 500:
            stages.append(hours)
    def rounded(hours):
        return float((hours * 4).to_integral_value(rounding=ROUND_CEILING) / 4)
    result = {"sample_count": len(stages), "median_hours": None, "upper_hours": None}
    if len(stages) >= 3:
        result.update(median_hours=rounded(median(stages)), upper_hours=rounded(max(stages)))
    return result
