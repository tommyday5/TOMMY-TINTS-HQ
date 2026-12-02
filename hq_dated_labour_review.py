"""Attribute saved labour to the actual dated work evidence, never the posting date."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")


def _boundary(day):
    return int(datetime.combine(day, time.min, UK).timestamp())


def _timer_intervals(db, session):
    """Reconstruct only a complete, consistent saved server timer history."""
    events = db.execute("""SELECT action,expected_revision,occurred_at,work_id
        FROM hq_timer_events WHERE session_id=?
        AND action!='review_correction' ORDER BY expected_revision""", (session["id"],)).fetchall()
    if not events or events[0]["action"] != "start" or events[-1]["action"] != "finish":
        return None
    state, previous, active, breaks = None, None, 0, 0
    spans = []
    for index, event in enumerate(events):
        action, stamp = event["action"], event["occurred_at"]
        if (event["expected_revision"] != index-1 or event["work_id"] != session["work_id"]
                or type(stamp) is not int or (previous is not None and stamp < previous)):
            return None
        if index == 0:
            state, previous = "running", stamp
            continue
        if action in ("allowance", "clear_allowance") and state in ("running", "paused"):
            continue
        if state == "running" and action in ("pause", "finish"):
            active += stamp-previous
            if stamp > previous:
                spans.append((previous,stamp))
        elif state == "paused" and action in ("resume", "finish"):
            breaks += stamp-previous
        else:
            return None
        state = {"pause":"paused","resume":"running","finish":"review"}[action]
        previous = stamp
    if (state != "review" or previous != session["changed_at"]
            or active != session["active_seconds"] or breaks != session["break_seconds"]):
        return None
    return spans or None


def review(db, start, through):
    """Current non-voided entries; periods are UK calendar dates, not posting dates.

    A multi-month entry is unresolved rather than spreading an approved rounded
    cost arbitrarily. Undated entries never become zero or monthly labour.
    """
    lo, hi = _boundary(date.fromisoformat(start)), _boundary(date.fromisoformat(through)+timedelta(days=1))
    names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    parents = {}
    for table in ("hq_work_time_rate_corrections","hq_work_time_minute_corrections"):
        for row in db.execute(f"SELECT replacement_entry_id,original_entry_id FROM {table}"):
            parents.setdefault(row[0], []).append(row[1])
    timers = {}
    if {"hq_timer_sessions","hq_timer_events"} <= names:
        for s in db.execute("SELECT * FROM hq_timer_sessions WHERE state='saved' AND entry_id IS NOT NULL"):
            timers.setdefault(s["entry_id"], []).append(s)
    result = dict(dated=0, minutes=None, known=None, unknown=0, undated=0,
                  boundary=0, outside=0, rows=[], review_rows=[], final_cost=None)
    for row in db.execute("""SELECT e.entry_id,e.work_id,e.minutes,e.hourly_cost_pence,
        i.started_at,i.ended_at FROM hq_work_time_entries e
        JOIN hq_work_records w ON w.id=e.work_id AND w.kind='job'
        LEFT JOIN hq_work_time_intervals i ON i.entry_id=e.entry_id
        WHERE e.voided_at IS NULL ORDER BY e.work_id,e.entry_id"""):
        entry = row["entry_id"]
        root, seen = entry, set()
        while root in parents:
            if root in seen or len(parents[root]) != 1:
                root = None
                break
            seen.add(root)
            root = parents[root][0]
        rate, minutes = row["hourly_cost_pence"], row["minutes"]
        if type(minutes) is not int or minutes <= 0 or (rate is not None and (type(rate) is not int or rate < 0)):
            raise ValueError("Invalid saved labour cost.")
        cost = None if rate is None else (minutes*rate+30)//60
        spans, source = None, None
        matches = timers.get(root, [])
        if root is not None and row["started_at"] is not None and row["ended_at"] is not None and not matches:
            a,b = row["started_at"],row["ended_at"]
            if type(a) is int and type(b) is int and a < b:
                spans, source = [(a,b)], "Explicit work interval"
        elif root is not None and len(matches)==1 and row["started_at"] is None and row["ended_at"] is None:
            timer = matches[0]
            if timer["work_id"]==row["work_id"]:
                spans, source = _timer_intervals(db,timer), "Saved server timer"
        details = dict(work=row["work_id"],entry=entry,minutes=minutes,cost=cost,source=source)
        if not spans:
            result["undated"] += 1
            result["review_rows"].append(dict(details,reason="No reliable actual work date"))
        elif not any(a < hi and b > lo for a,b in spans):
            result["outside"] += 1
        elif not all(lo <= a < b <= hi for a,b in spans):
            result["boundary"] += 1
            result["review_rows"].append(dict(details,reason="Work spans the reporting boundary"))
        else:
            result["dated"] += 1
            result["minutes"] = (result["minutes"] or 0)+minutes
            if cost is None:
                result["unknown"] += 1
            else:
                result["known"] = (result["known"] or 0)+cost
            result["rows"].append(details)
    return result
