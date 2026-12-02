"""Owner-only bodywork planning helpers; no prices or customer records are written."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from statistics import median


def actual_hour_reference(jobs, reference_counts, service):
    """Compare exact single-service jobs with unique references and recorded time."""
    if not isinstance(reference_counts, dict):
        raise ValueError("Can't verify unique job references in the worksheet")
    stages = []
    for job in jobs.values():
        if (reference_counts.get(job["job_id"]) != 1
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
