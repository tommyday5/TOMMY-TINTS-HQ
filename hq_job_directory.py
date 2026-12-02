"""Read-only directory of native HQ jobs, grouped by customer, vehicle or workflow status."""
import re
import sqlite3

from flask import abort, current_app, render_template, request, url_for

from customer_request_store import connect
from hq_auth import required
from hq_core_records import WORK_TRANSITIONS, _schema, work_search_source

GROUP_PAGE_SIZE = 12
JOB_PAGE_SIZE = 25
PREVIEW_SIZE = 2
GROUP_KEY = {"customer": "w.customer_id", "vehicle": "w.vehicle_id", "status": "w.status"}
GROUP_FIELDS = {"customer": "c.name", "vehicle": "v.make,v.model,v.registration,c.name", "status": "w.status"}
JOB_COLUMNS = """w.id,w.customer_id,w.vehicle_id,c.name,w.service,w.status,
                 v.make,v.model,v.registration"""


def _page_window(total, requested, size):
    pages = max(1, (total + size - 1) // size)
    page = min(requested, pages)
    return page, pages, (page - 1) * size


def _group_label(group_by, row):
    if group_by == "vehicle":
        model = " ".join(filter(None, (row["make"], row["model"])))
        vehicle = " · ".join(filter(None, (model, row["registration"]))) or "Vehicle"
        return " · ".join(filter(None, (vehicle, row["name"])))
    if group_by == "status":
        return row["status"].replace("_", " ").capitalize()
    return row["name"]


def job_directory_data(group_by="customer", selected="", q="", status="", page=1):
    """Count and paginate groups and their jobs in one consistent SQLite snapshot."""
    if not isinstance(group_by, str) or group_by not in GROUP_KEY:
        raise ValueError("Invalid job grouping")
    if type(page) is not int or page < 1 or page > 999999:
        raise ValueError("Invalid jobs page")
    if not isinstance(selected, str):
        raise ValueError("Invalid group")
    if selected and group_by == "status" and selected not in WORK_TRANSITIONS:
        raise ValueError("Invalid status group")
    group_key = GROUP_KEY[group_by]
    with connect() as db:
        _schema(db)
        db.execute("BEGIN")
        source, args, ref = work_search_source(
            db, query=q, kind="job", status=status, match_all_terms=True, exact_job_refs=True,
            customer_id=selected if group_by == "customer" else None,
            vehicle_id=selected if group_by == "vehicle" else None)
        # Every vehicle and job displayed together must belong to the same native account.
        source += " AND v.customer_id=w.customer_id"
        if selected and group_by == "status":
            source += " AND w.status=?"
            args.append(selected)
        counts = db.execute(
            f"SELECT count(*) AS jobs, count(DISTINCT {group_key}) AS groups" + source, args
        ).fetchone()
        result = dict(total_jobs=counts["jobs"], total_groups=counts["groups"],
                      groups=[], jobs=[], group_label="", group_customer_id=None)
        fields = f"{JOB_COLUMNS}, {ref} AS job_ref"
        if selected:
            if group_by == "customer":
                row = db.execute("SELECT id AS customer_id,name FROM hq_customers WHERE id=?", (selected,)).fetchone()
            elif group_by == "vehicle":
                row = db.execute("""SELECT v.make,v.model,v.registration,v.customer_id,c.name FROM hq_vehicles v
                    JOIN hq_customers c ON c.id=v.customer_id WHERE v.id=?""", (selected,)).fetchone()
            else:
                row = {"status": selected}
            if row is None:
                raise LookupError("Job group not found")
            result["group_label"] = _group_label(group_by, row)
            if group_by != "status":
                result["group_customer_id"] = row["customer_id"]
            page, pages, offset = _page_window(counts["jobs"], page, JOB_PAGE_SIZE)
            rows = db.execute("SELECT " + fields + source
                              + " ORDER BY w.created_at DESC, w.id DESC LIMIT ? OFFSET ?",
                              [*args, JOB_PAGE_SIZE, offset])
            result["jobs"] = [dict(row) for row in rows]
        else:
            page, pages, offset = _page_window(counts["groups"], page, GROUP_PAGE_SIZE)
            if group_by == "customer":
                order = "c.name COLLATE NOCASE, group_key"
            elif group_by == "vehicle":
                order = """v.make COLLATE NOCASE, v.model COLLATE NOCASE,
                           v.registration COLLATE NOCASE, c.name COLLATE NOCASE, group_key"""
            else:
                # Keep the workflow sequence, independent of display wording.
                order = "CASE w.status " + " ".join(
                    f"WHEN '{state}' THEN {i}" for i, state in enumerate(WORK_TRANSITIONS)
                ) + " END, group_key"
            grouped = db.execute(f"SELECT {group_key} AS group_key, {GROUP_FIELDS[group_by]}, count(*) AS n"
                                 + source + f" GROUP BY {group_key} ORDER BY {order} LIMIT ? OFFSET ?",
                                 [*args, GROUP_PAGE_SIZE, offset])
            by_key = {}
            for row in grouped:
                by_key[row["group_key"]] = dict(key=row["group_key"], label=_group_label(group_by, row),
                                                count=row["n"], preview=[])
            if by_key:
                # Rank only the selected page's groups; never load a whole account's
                # job history into Python to display its two most recent vehicles.
                placeholders = ",".join("?" for _ in by_key)
                ranked = (f"SELECT {fields}, {group_key} AS group_key, ROW_NUMBER() OVER "
                          f"(PARTITION BY {group_key} ORDER BY w.created_at DESC, w.id DESC) AS rank"
                          + source + f" AND {group_key} IN ({placeholders})")
                previews = db.execute("SELECT * FROM (" + ranked + ") WHERE rank <= ? ORDER BY rank",
                                      [*args, *by_key, PREVIEW_SIZE])
                for row in previews:
                    job = dict(row)
                    key = job.pop("group_key")
                    job.pop("rank")
                    by_key[key]["preview"].append(job)
            result["groups"] = list(by_key.values())
        return dict(result, page=page, pages=pages)


def _page_argument(key):
    value = request.args.get(key, "1")
    if not re.fullmatch(r"[1-9][0-9]{0,5}", value):
        raise ValueError("Invalid jobs page")
    return int(value)


def job_directory_return_url():
    target = request.args.get("return_to", "")
    directory = url_for("native_work.job_directory")
    if target == directory or (len(target) <= 2048 and target.startswith(directory + "?")):
        return target
    return None


def register_job_directory(blueprint):
    @blueprint.get("/hq/jobs")
    @required
    def job_directory():
        group_by = request.args.get("group_by", "customer")
        selected = request.args.get("selected", "")
        q = request.args.get("q", "")
        status = request.args.get("status", "")
        try:
            from_page = _page_argument("from_page")
            data = job_directory_data(group_by, selected, q, status, _page_argument("page"))
        except ValueError:
            abort(400)
        except LookupError:
            abort(404)
        except (OSError, sqlite3.Error):
            current_app.logger.exception("HQ jobs directory unavailable")
            abort(503)

        filters = {"group_by": group_by}
        if q:
            filters["q"] = q
        if status:
            filters["status"] = status
        back_url = url_for(".job_directory", **filters, page=from_page)
        for group in data["groups"]:
            group["url"] = url_for(".job_directory", **filters, selected=group["key"],
                                   from_page=data["page"])
        if selected:
            filters.update(selected=selected, from_page=from_page)
        page = data["page"]
        prev_url = url_for(".job_directory", **filters, page=page - 1) if page > 1 else None
        next_url = url_for(".job_directory", **filters, page=page + 1) if page < data["pages"] else None
        directory_url = url_for(".job_directory", **filters, page=page if page > 1 else None)
        new_job_url = url_for(".new_work", kind="job", customer_id=data["group_customer_id"],
                              vehicle_id=selected if group_by == "vehicle" and selected else None,
                              return_to=directory_url)
        from hq_property_jobs import property_jobs
        include_property = status in ("", "draft") and (not selected or group_by == "customer" or
                                                        (group_by == "status" and selected == "draft"))
        cards = property_jobs(q, selected if group_by == "customer" else "") if include_property else []
        return render_template(
            "hq_jobs_directory.html", property_cards=cards, **data, group_by=group_by, selected=selected, new_job_url=new_job_url,
            q=q, status_filter=status, statuses=tuple(WORK_TRANSITIONS), from_page=from_page,
            prev_url=prev_url, next_url=next_url, back_url=back_url, directory_url=directory_url
        ), 200, {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
