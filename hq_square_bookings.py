"""Read existing Square bookings into an internal, versioned snapshot."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
import json
from pathlib import Path
import sqlite3

import requests

from customer_request_store import storage_ready
from hq_integration_health import PersistedSyncError
from maintenance_calendar import timestamp


def configured():
    return bool(os.environ.get("HQ_SQUARE_READ_TOKEN") and os.environ.get("HQ_SQUARE_LOCATION_ID"))


def _path():
    return Path(os.environ["HQ_DATA_DIR"]).resolve() / "square_bookings.sqlite3"


def _service_lines(item):
    # The source may omit segment evidence. Never equate unknown with zero.
    segments = item.get("appointment_segments")
    if not isinstance(segments, list) or not 1 <= len(segments) <= 50:
        return None
    lines = []
    for segment in segments:
        if not isinstance(segment, dict):
            return None
        ref = segment.get("service_variation_id")
        version = segment.get("service_variation_version")
        minutes = segment.get("duration_minutes")
        if (not isinstance(ref, str) or not 1 <= len(ref) <= 36
                or not ref.isascii() or not ref.isprintable()
                or any(ch.isspace() for ch in ref)
                or type(version) is not int or not 0 <= version <= 2**63 - 1
                or type(minutes) is not int or not 0 <= minutes <= 1500):
            return None
        lines.append({"service_variation_id": ref, "version": version,
                      "scheduled_minutes": minutes})
    # Do not collect customer, staff, address, notes, or payment fields.
    return json.dumps(lines, sort_keys=True, separators=(",", ":"))


def refresh_bookings():
    if not configured():
        raise RuntimeError("Square credentials unavailable")
    if not storage_ready():
        raise PersistedSyncError("Square booking snapshot storage unavailable")
    location = os.environ["HQ_SQUARE_LOCATION_ID"]
    now = datetime.now(timezone.utc)
    params = {"location_id": location, "limit": 100,
              "start_at_min": (now - timedelta(days=1)).isoformat(timespec="seconds"),
              "start_at_max": (now + timedelta(days=28)).isoformat(timespec="seconds")}
    window_start = timestamp(params["start_at_min"])
    window_end = timestamp(params["start_at_max"])
    observed_at = now.isoformat()
    coverage_verified = True
    headers = {"Authorization": "Bearer " + os.environ["HQ_SQUARE_READ_TOKEN"],
               "Square-Version": "2026-09-16"}
    rows = []
    service_evidence = {}
    cursors = set()
    seen_ids = set()
    for _ in range(10):
        response = requests.get("https://connect.squareup.com/v2/bookings",
                                headers=headers, params=params, timeout=(3, 5))
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("errors"):
            raise RuntimeError("Square did not return booking data")
        # The requested provider page is limited to 100 bookings. A malformed
        # list or an ambiguous repeated ID is not a complete, reliable source
        # snapshot, even if individual booking versions look plausible.
        # Do not infer absence from a response lacking an explicit list.
        # Preserve the prior ingestion behaviour, but withhold coverage.
        if "bookings" not in payload:
            coverage_verified = False
        bookings = payload.get("bookings", [])
        if not isinstance(bookings, list) or len(bookings) > 100:
            raise RuntimeError("Square booking page cannot be verified")
        for item in bookings:
            if not isinstance(item, dict):
                raise RuntimeError("Square returned an invalid booking")
            ref, version, status = (item.get("id"), item.get("version"),
                                    item.get("status"))
            if (item.get("location_id") != location or not isinstance(ref, str)
                    or not 1 <= len(ref) <= 192 or not ref.isascii()
                    or not ref.isprintable() or any(ch.isspace() for ch in ref)
                    or type(version) is not int or version < 0
                    or not isinstance(status, str) or not 1 <= len(status) <= 64
                    or not status.isascii() or not status.isprintable()):
                raise RuntimeError("Square returned an invalid booking")
            if ref in seen_ids:
                raise RuntimeError("Square returned duplicate booking identifiers")
            seen_ids.add(ref)
            start = timestamp(item.get("start_at")).astimezone(timezone.utc)
            if not window_start <= start <= window_end:
                coverage_verified = False
            rows.append((location, ref, version, status, start.isoformat()))
            service_evidence[ref] = _service_lines(item)
        # An omitted cursor is the only unambiguous end-of-pages signal.
        # Empty, non-string and repeated cursors must not be mistaken for
        # a successfully complete read-and-persist operation.
        cursor = payload.get("cursor")
        if cursor is None:
            break
        if (not isinstance(cursor, str) or not 1 <= len(cursor) <= 2000
                or not cursor.isascii() or not cursor.isprintable()
                or any(ch.isspace() for ch in cursor) or cursor in cursors):
            raise RuntimeError("Square returned an invalid pagination cursor")
        cursors.add(cursor)
        params["cursor"] = cursor
    else:
        raise RuntimeError("Square booking window exceeds the page limit")

    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            # Keep the version check and UPSERT in one writer transaction.
            # A provider replay with the SAME version but different booking
            # status/time is contradictory evidence, not a new appointment.
            # Abort the whole refresh before applying any other rows.
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS bookings (
                location TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
                status TEXT NOT NULL, start_at TEXT NOT NULL, PRIMARY KEY(location, id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS booking_service_evidence (
                location TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
                lines_json TEXT NOT NULL, PRIMARY KEY(location,id,version))""")
            db.execute("""CREATE TABLE IF NOT EXISTS booking_presence (
                location TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
                start_at TEXT NOT NULL, last_seen_at TEXT, missing_at TEXT,
                PRIMARY KEY(location,id,version,start_at))""")
            db.execute("""CREATE TABLE IF NOT EXISTS booking_refresh_order (
                location TEXT PRIMARY KEY, requested_at TEXT NOT NULL)""")
            previous_refresh = db.execute(
                "SELECT requested_at FROM booking_refresh_order WHERE location=?",
                (location,)).fetchone()
            if previous_refresh and previous_refresh[0] > observed_at:
                raise RuntimeError("A newer Square refresh already committed")
            for scoped_location, ref, version, status, start_at in rows:
                previous = db.execute(
                    "SELECT version,status,start_at FROM bookings WHERE location=? AND id=?",
                    (scoped_location, ref)).fetchone()
                if (previous is not None and previous[0] == version
                        and (previous[1] != status or previous[2] != start_at)):
                    raise RuntimeError(
                        "Square returned conflicting evidence for an unchanged booking version")
                lines = service_evidence[ref]
                if lines is None or (previous is not None and previous[0] > version):
                    continue
                existing = db.execute(
                    "SELECT lines_json FROM booking_service_evidence WHERE location=? AND id=? AND version=?",
                    (scoped_location, ref, version)).fetchone()
                if existing is not None and existing[0] != lines:
                    raise RuntimeError("Square returned conflicting service evidence for an unchanged booking version")
                db.execute("INSERT OR IGNORE INTO booking_service_evidence VALUES (?,?,?,?)",
                           (scoped_location, ref, version, lines))
            changed = db.executemany("""INSERT INTO bookings VALUES (?,?,?,?,?)
                ON CONFLICT(location,id) DO UPDATE SET
                version=excluded.version, status=excluded.status, start_at=excluded.start_at
                WHERE excluded.version > bookings.version""", rows).rowcount
            # Retain only evidence matching the current booking revision.
            db.execute("""DELETE FROM booking_service_evidence WHERE EXISTS (
                SELECT 1 FROM bookings b WHERE b.location=booking_service_evidence.location
                AND b.id=booking_service_evidence.id AND b.version!=booking_service_evidence.version)""")
            # Only a complete, explicitly scoped, paginated read establishes
            # absence. Keep observations attached to the exact retained version
            # and occurrence; a stale provider version cannot clear a flag.
            if coverage_verified:
                for scoped_location, ref, version, status, start_at in rows:
                    current = db.execute(
                        "SELECT version,start_at FROM bookings WHERE location=? AND id=?",
                        (scoped_location, ref)).fetchone()
                    if current != (version, start_at):
                        continue
                    db.execute("""INSERT INTO booking_presence VALUES (?,?,?,?,?,NULL)
                        ON CONFLICT(location,id,version,start_at) DO UPDATE SET
                        last_seen_at=excluded.last_seen_at,missing_at=NULL""",
                        (scoped_location, ref, version, start_at, observed_at))
                for ref, version, start_at in db.execute(
                        """SELECT id,version,start_at FROM bookings
                        WHERE location=? AND status='ACCEPTED' AND start_at>=?
                        AND start_at<?""",
                        (location, now.isoformat(), window_end.isoformat())).fetchall():
                    if ref in seen_ids:
                        continue
                    # Legacy snapshots may not have an observation timestamp.
                    # Retain NULL rather than inventing their last-seen time.
                    db.execute("""INSERT INTO booking_presence VALUES (?,?,?,?,NULL,?)
                        ON CONFLICT(location,id,version,start_at) DO UPDATE SET
                        missing_at=excluded.missing_at""",
                        (location, ref, version, start_at, observed_at))
            db.execute("""DELETE FROM booking_presence WHERE location=? AND NOT EXISTS (
                SELECT 1 FROM bookings b WHERE b.location=booking_presence.location
                AND b.id=booking_presence.id AND b.version=booking_presence.version
                AND b.start_at=booking_presence.start_at)""", (location,))
            db.execute("""INSERT INTO booking_refresh_order VALUES (?,?)
                ON CONFLICT(location) DO UPDATE SET requested_at=excluded.requested_at""",
                (location, observed_at))
        return changed
    except (OSError, sqlite3.Error) as exc:
        raise PersistedSyncError("Square booking snapshot commit failed") from exc


def upcoming_bookings():
    if not storage_ready() or not configured() or not _path().exists():
        return []
    now = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(_path().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        return db.execute("""SELECT id, status, start_at FROM bookings
            WHERE location=? AND start_at>=? ORDER BY start_at LIMIT 100""",
            (os.environ["HQ_SQUARE_LOCATION_ID"], now)).fetchall()



def upcoming_booking_evidence():
    """Owner snapshot view; no refresh, no native work or payment linkage."""
    if not storage_ready() or not configured() or not _path().exists():
        return []
    now = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(_path().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        has_lines = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='booking_service_evidence'"
        ).fetchone()
        has_presence = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='booking_presence'"
        ).fetchone()
        presence_cols = ("p.last_seen_at,p.missing_at" if has_presence
                         else "NULL AS last_seen_at,NULL AS missing_at")
        presence_join = ("""LEFT JOIN booking_presence p ON p.location=b.location
            AND p.id=b.id AND p.version=b.version AND p.start_at=b.start_at"""
                         if has_presence else "")
        if has_lines:
            query = f"""SELECT b.id,b.version,b.status,b.start_at,e.lines_json,{presence_cols}
                FROM bookings b LEFT JOIN booking_service_evidence e
                ON b.location=e.location AND b.id=e.id AND b.version=e.version
                {presence_join}
                WHERE b.location=? AND b.start_at>=? ORDER BY b.start_at,b.id LIMIT 100"""
        else:
            query = f"""SELECT b.id,b.version,b.status,b.start_at,NULL AS lines_json,{presence_cols}
                FROM bookings b {presence_join}
                WHERE b.location=? AND b.start_at>=? ORDER BY b.start_at,b.id LIMIT 100"""
        result = []
        for row in db.execute(query, (os.environ["HQ_SQUARE_LOCATION_ID"], now)):
            record = dict(row)
            encoded = record.pop("lines_json")
            record["service_lines"] = json.loads(encoded) if encoded is not None else None
            result.append(record)
        return result


def review_booking_occurrences(bookings, calendar_mirrors=(), *, location):
    """Pure read-only identity review of already verified, scoped source evidence.

    Calendar adapters must independently verify the Square origin metadata;
    calendar titles, free text, prices and event IDs are not Square identities.
    The current owner view supplies no calendar feed. Never use this review
    to remove availability conflicts, create visits, or infer receipts.
    """
    def identity(source, *, mirror=False):
        ref = source.get("square_booking_id" if mirror else "id")
        version = source.get("square_version" if mirror else "version")
        if mirror:
            scope = source.get("square_location")
        else:
            # Native Square uses location_id; retained rows use location.
            # Never hide an explicit foreign or conflicting source scope.
            scopes = [source[k] for k in ("location", "location_id") if k in source]
            if any(value != location for value in scopes):
                raise ValueError("Unverified booking identity")
            scope = scopes[0] if scopes else location
        if (scope != location or not isinstance(location, str) or not location
                or not isinstance(ref, str) or not 1 <= len(ref) <= 192
                or not ref.isascii() or not ref.isprintable()
                or any(ch.isspace() for ch in ref)
                or type(version) is not int or version < 0):
            raise ValueError("Unverified booking identity")
        occurrence = timestamp(source.get("occurrence_start" if mirror else "start_at"))
        return (scope, ref, version, occurrence.astimezone(timezone.utc))

    rows = []
    known = {}
    for booking in bookings:
        key = identity(booking)
        if key in known:
            raise ValueError("Duplicate Square occurrence evidence")
        row = dict(booking, mirror_count=0,
                   schedule_label=("Scheduled — Square accepted"
                                   if booking.get("status") == "ACCEPTED"
                                   else "Not established as scheduled"),
                   completion_label="Not established",
                   payment_label="Not established")
        if booking.get("missing_at"):
            row["presence_label"] = "Not seen in latest refresh"
        known[key] = row
        rows.append(row)
    unmatched = set()
    unresolved = 0
    seen_events = {}
    for mirror in calendar_mirrors:
        try:
            if not isinstance(mirror, dict):
                raise ValueError("Invalid calendar evidence")
            if mirror.get("status") == "cancelled" or mirror.get("transparency") == "transparent":
                continue
            key = identity(mirror, mirror=True)
            calendar, event = mirror.get("calendar_id"), mirror.get("event_id")
            if not all(isinstance(v, str) and v for v in (calendar, event)):
                raise ValueError("Missing calendar identity")
        except (AttributeError, TypeError, ValueError):
            unresolved += 1
            continue
        # A repeated event on one calendar is one observation. A contradictory
        # event identity is not safe to reconcile or use for availability.
        event_key = (calendar, event)
        if event_key in seen_events:
            if seen_events[event_key] != key:
                raise ValueError("Conflicting calendar occurrence evidence")
            continue
        seen_events[event_key] = key
        if key in known:
            known[key]["mirror_count"] += 1
        else:
            unmatched.add(key)
    return {"bookings": rows, "unmatched_occurrences": len(unmatched),
            "unresolved_mirrors": unresolved}


def review_native_timing(item):
    """Synthetic/read-only contract for native seller timing, not availability.

    Do not infer transition or processing time from a calendar mirror.
    Missing seller timing is unknown; an explicit zero is evidence.
    This helper does not persist or link raw provider records.
    """
    lines = _service_lines(item)
    result = {"service_minutes": None, "transition_minutes": None,
              "intermission_minutes": None, "diary_minutes": None,
              "diary_end": None}
    if lines is None:
        return result
    result["service_minutes"] = sum(line["scheduled_minutes"]
                                    for line in json.loads(lines))
    transition = item.get("transition_time_minutes")
    if type(transition) is int and 0 <= transition <= 1500:
        result["transition_minutes"] = transition
    # Only processing time between adjacent segments affects this calculation.
    gaps = [seg.get("intermission_minutes")
            for seg in item["appointment_segments"][:-1]]
    if all(type(value) is int and 0 <= value <= 1500 for value in gaps):
        result["intermission_minutes"] = sum(gaps)
    if (result["transition_minutes"] is None
            or result["intermission_minutes"] is None
            or item.get("all_day", False) is not False):
        return result
    start = timestamp(item.get("start_at")).astimezone(timezone.utc)
    total = (result["service_minutes"] + result["intermission_minutes"]
             + result["transition_minutes"])
    result["diary_minutes"] = total
    result["diary_end"] = (start + timedelta(minutes=total)).isoformat()
    return result
