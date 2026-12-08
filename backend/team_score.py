"""iter133 — Team Score module.

COMPLETELY ISOLATED from the hiring pipeline. Uses ONLY the two
collections:
    ts_rounds      — Team Rounds (round_name, total_score)
    ts_employees   — Team Employee Scores (full employee profile +
                     round_scores dict)

Zero reads/writes to: pipeline_data, naukri_applies,
bb_applicant_updates, bb_rounds, bb_job_roles, job_titles_master, or
any hiring collection.

All endpoints under /api/team-score/* require admin auth.
"""

import csv
import hashlib
import io
import logging
import os
import re
from datetime import datetime, date, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Body, HTTPException, Query, Request, UploadFile, File
from fastapi.responses import StreamingResponse
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

_logger = logging.getLogger("team_score")

# Wired by team_score.attach(app, db, require_auth) from server.py at
# startup. Keeps this module decoupled from server.py module-level state.
_db: Optional[AsyncIOMotorDatabase] = None
_require_auth = None

ts_router = APIRouter(prefix="/api/team-score", tags=["team-score"])


# ─────────────────────── Helpers ─────────────────────────────────────────

def _oid(s: str) -> ObjectId:
    try:
        return ObjectId(s)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid id")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _strip_oid(doc: dict) -> dict:
    if not doc:
        return doc
    if "_id" in doc:
        doc["id"] = str(doc.pop("_id"))
    return doc


# iter135 — Joining-date helpers.
# DB canonical: "yyyy-mm-dd". Import: accept "dd-mm-yyyy" or "yyyy-mm-dd"
# (with "-", "/", "." separators) and Excel datetime/date objects.
# Display/Export: "dd-mm-yyyy".

_DATE_RE_YMD = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_DATE_RE_DMY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")


def _normalize_joining_date(value) -> str:
    """Return canonical 'yyyy-mm-dd' string, or '' if value can't be parsed.
    Pass-through for already-canonical strings; handles dd-mm-yyyy variants
    and Python datetime/date instances (Excel reads dates as datetime)."""
    if value in (None, ""):
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    s = str(value).strip()
    if not s:
        return ""
    # Strip an accidental time suffix (e.g. "2026-06-01T00:00:00").
    if "T" in s:
        s = s.split("T", 1)[0]
    if " " in s:
        s = s.split(" ", 1)[0]
    m = _DATE_RE_YMD.match(s)
    if m:
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        return f"{y}-{mo:02d}-{d:02d}"
    m = _DATE_RE_DMY.match(s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        return f"{y}-{mo:02d}-{d:02d}"
    return s  # unknown format — store verbatim (don't drop user data)


def _format_joining_date_display(value) -> str:
    """Convert stored 'yyyy-mm-dd' to display 'dd-mm-yyyy'.
    Strips any accidental time suffix. Returns '' for empty input."""
    if value in (None, ""):
        return ""
    s = str(value).strip()
    if "T" in s:
        s = s.split("T", 1)[0]
    if " " in s:
        s = s.split(" ", 1)[0]
    m = _DATE_RE_YMD.match(s)
    if m:
        return f"{int(m.group(3)):02d}-{int(m.group(2)):02d}-{m.group(1)}"
    m = _DATE_RE_DMY.match(s)
    if m:
        return f"{int(m.group(1)):02d}-{int(m.group(2)):02d}-{m.group(3)}"
    return s


# ─────────────────────── Attendance-date helpers ─────────────────────────

def _coerce_date(value):
    """Return a normalized YYYY-MM-DD calendar date, or None if the value is
    blank OR not a valid calendar date. No timezone math — pure calendar
    date, so a selected day never shifts to the previous/next day."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    s = str(value).strip().split("T")[0].split(" ")[0]
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _parse_attendance_date(value):
    """Raising variant used by API paths. None for blank, 400 for invalid."""
    if value in (None, ""):
        return None
    norm = _coerce_date(value)
    if norm is None:
        raise HTTPException(status_code=400,
                            detail=f"Invalid attendance date: {value!r} (use YYYY-MM-DD)")
    return norm


# ─────────────────────── Pydantic models ─────────────────────────────────

class RoundIn(BaseModel):
    round_name: str
    total_score: float
    description: Optional[str] = None
    require_attendance_date: Optional[bool] = None


class EmployeeIn(BaseModel):
    name: str
    email: Optional[str] = ""
    linkedin_id: Optional[str] = ""
    role: Optional[str] = ""
    team: Optional[str] = ""
    joining_date: Optional[str] = ""
    college: Optional[str] = ""
    nirf_rank: Optional[str] = ""
    degree: Optional[str] = ""
    passing_year: Optional[str] = ""
    round_scores: Optional[dict] = None  # legacy {round_name: score}
    custom_fields: Optional[dict] = None  # {field_id: value}
    scores: Optional[list] = None  # [{round_id, score}] — new per-round-id model
    employee_status: Optional[str] = "active"  # active | inactive


# ─────────────────────── Rounds CRUD ─────────────────────────────────────

@ts_router.get("/rounds")
async def list_rounds(request: Request, status: Optional[str] = None):
    await _require_auth(request)
    q = {}
    if status in ("active", "inactive", "archived"):
        q["status"] = status
    elif status == "non_archived":
        q["status"] = {"$ne": "archived"}
    rows = await _db.ts_rounds.find(q).to_list(None)
    rows.sort(key=lambda r: (r.get("display_order", 10 ** 9),
                             (r.get("round_name") or "").lower()))
    return {"rounds": [_round_public(r) for r in rows]}


@ts_router.post("/rounds")
async def create_round(body: RoundIn, request: Request):
    editor = await _require_auth(request)
    name = (body.round_name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Round name required")
    existing = await _db.ts_rounds.find_one(
        {"round_name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}
    )
    if existing:
        raise HTTPException(status_code=409, detail="Round already exists")
    mx = float(body.total_score or 0)
    req_date = bool(body.require_attendance_date)
    last = await _db.ts_rounds.find_one(sort=[("display_order", -1)])
    order = ((last or {}).get("display_order", 0)) + 1
    doc = {
        "round_name": name,
        "description": body.description or "",
        "total_score": mx,
        "require_attendance_date": req_date,
        "status": "active",
        "display_order": order,
        "current_version": 1,
        "versions": [{"version": 1, "max_score": mx,
                      "require_attendance_date": req_date, "created_at": _now()}],
        "created_at": _now(),
        "updated_at": _now(),
    }
    res = await _db.ts_rounds.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _log_config("round", res.inserted_id, "created",
                      {"name": name, "max_score": mx,
                       "require_attendance_date": req_date}, editor)
    return _round_public(doc)


@ts_router.put("/rounds/{round_id}")
async def update_round(round_id: str, body: RoundIn, request: Request):
    editor = await _require_auth(request)
    doc = await _db.ts_rounds.find_one({"_id": _oid(round_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Round not found")
    old_name = doc.get("round_name")
    new_name = (body.round_name or "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="Round name required")
    set_fields = {"round_name": new_name, "updated_at": _now()}
    if body.description is not None:
        set_fields["description"] = body.description or ""
    await _db.ts_rounds.update_one({"_id": doc["_id"]}, {"$set": set_fields})
    # If renamed → rename the key in every employee's legacy round_scores
    if old_name and new_name != old_name:
        async for emp in _db.ts_employees.find(
            {f"round_scores.{old_name}": {"$exists": True}}
        ):
            scores = emp.get("round_scores", {}) or {}
            scores[new_name] = scores.pop(old_name, None)
            await _db.ts_employees.update_one(
                {"_id": emp["_id"]}, {"$set": {"round_scores": scores}}
            )
        await _log_config("round", round_id, "renamed",
                          {"from": old_name, "to": new_name}, editor)
    doc = await _db.ts_rounds.find_one({"_id": doc["_id"]})
    new_max = float(body.total_score or 0)
    new_req = body.require_attendance_date  # None → leave unchanged
    cur_req = _round_current_req_date(doc)
    if new_max != _round_current_max(doc) or (new_req is not None and bool(new_req) != cur_req):
        await _apply_round_config(doc, new_max, new_req, editor)
        doc = await _db.ts_rounds.find_one({"_id": doc["_id"]})
    return {**_round_public(doc), "success": True}


@ts_router.delete("/rounds/{round_id}")
async def delete_round(round_id: str, request: Request):
    await _require_auth(request)
    doc = await _db.ts_rounds.find_one({"_id": _oid(round_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Round not found")
    name = doc.get("round_name")
    await _db.ts_rounds.delete_one({"_id": _oid(round_id)})
    # Also remove the matching key from every employee's round_scores.
    if name:
        await _db.ts_employees.update_many(
            {f"round_scores.{name}": {"$exists": True}},
            {"$unset": {f"round_scores.{name}": ""}},
        )
    return {"success": True}


# ─────────────────────── Employees CRUD + filter ─────────────────────────

async def _ensure_round_exists(round_name: str, total_score: float = 0) -> str:
    """Create a round on the fly if missing. Returns the canonical name
    (case-preserving)."""
    name = (round_name or "").strip()
    if not name:
        return ""
    existing = await _db.ts_rounds.find_one(
        {"round_name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}
    )
    if existing:
        return existing["round_name"]
    await _db.ts_rounds.insert_one({
        "round_name": name,
        "total_score": float(total_score or 0),
        "created_at": _now(),
        "updated_at": _now(),
    })
    return name


# iter139 — Email-based deduplication for Team Score employees.
# Email is the unique business key. On every insert / import / manual edit,
# we COMPLETELY REPLACE any existing record(s) sharing the same email
# (case-insensitive). Pre-existing duplicates are consolidated in the
# same pass: a single email yields exactly ONE surviving doc — the new
# incoming one. Empty emails skip dedup (insert normally).
async def _replace_by_email(new_doc: dict, exclude_id=None) -> dict:
    """Apply email-based full-replace.

    - If `new_doc['email']` is empty → just insert (no dedup possible).
    - If `exclude_id` is given (manual edit path), delete every OTHER
      doc that shares the email so the target row remains the sole
      survivor.
    - Otherwise delete ALL docs that share the email and insert the new
      one fresh.

    Returns the persisted doc with `_id` populated.
    """
    email = (new_doc.get("email") or "").strip()
    if not email and exclude_id is not None:
        # Manual edit path with no email → nothing to consolidate; never
        # insert the partial {"email": ""} doc as a phantom row.
        return new_doc
    if not email:
        # No email → behave as a plain insert (existing path used
        # `(name, email)` upsert for emptyemail rows in import; we keep
        # the same neutral behaviour here to avoid silent merges).
        res = await _db.ts_employees.insert_one(new_doc)
        new_doc["_id"] = res.inserted_id
        return new_doc

    # Case-insensitive match — escape regex metacharacters in the user-
    # supplied email so e.g. "a+b@x.io" doesn't blow up the pattern.
    email_filter = {
        "email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}
    }
    if exclude_id is not None:
        # Manual edit path: target row stays; everything else with the
        # same email is removed to consolidate.
        await _db.ts_employees.delete_many(
            {"$and": [email_filter, {"_id": {"$ne": exclude_id}}]}
        )
        return new_doc  # caller has already applied $set on the target

    # Fresh insert / import path: wipe ALL rows with this email, insert
    # the new doc as the lone survivor.
    await _db.ts_employees.delete_many(email_filter)
    res = await _db.ts_employees.insert_one(new_doc)
    new_doc["_id"] = res.inserted_id
    return new_doc


def _build_filter_query(params: dict) -> dict:
    """Map UI filter params to a Mongo filter against ts_employees."""
    q = {}
    if params.get("employee_status"):
        q["employee_status"] = params["employee_status"]
    team = (params.get("team") or "").strip()
    if team:
        q["team"] = team
    for f in ("name", "email", "role"):
        v = (params.get(f) or "").strip()
        if v:
            q[f] = {"$regex": re.escape(v), "$options": "i"}
    nirf = (params.get("nirf_rank") or "").strip()
    if nirf:
        q["nirf_rank"] = nirf
    # iter158 — multi-select employee filter. `employee_ids` is a comma-separated
    # list of `_id` hex strings; the resulting filter is an OR over the selected
    # employees and AND over the remaining field filters (per the spec).
    ids_csv = (params.get("employee_ids") or "").strip()
    if ids_csv:
        from bson import ObjectId
        oids = []
        for s in ids_csv.split(","):
            s = s.strip()
            if not s:
                continue
            try:
                oids.append(ObjectId(s))
            except Exception:  # noqa: BLE001 — ignore malformed IDs rather than 500
                continue
        if oids:
            q["_id"] = {"$in": oids}
    return q


@ts_router.get("/employees")
async def list_employees(
    request: Request,
    employee_status: Optional[str] = None,
    team: Optional[str] = None,
    name: Optional[str] = None,
    email: Optional[str] = None,
    role: Optional[str] = None,
    nirf_rank: Optional[str] = None,
    employee_ids: Optional[str] = None,
):
    await _require_auth(request)
    q = _build_filter_query({
        "employee_status": employee_status, "team": team,
        "name": name, "email": email, "role": role, "nirf_rank": nirf_rank,
        "employee_ids": employee_ids,
    })
    rows = await _db.ts_employees.find(q).to_list(None)
    rows.sort(key=lambda r: (
        (r.get("employee_status") or "active").lower() != "active",
        (r.get("team") or "").lower(),
        (r.get("name") or "").lower(),
    ))
    total = await _db.ts_employees.count_documents({})
    return {"employees": [_strip_oid(r) for r in rows],
            "filtered_count": len(rows), "total_count": total}


@ts_router.get("/filters")
async def filter_options(request: Request):
    """DISTINCT values pulled exclusively from ts_employees."""
    await _require_auth(request)

    async def _d(field):
        vals = await _db.ts_employees.distinct(field)
        return sorted([str(v) for v in vals if v])
    return {
        "employee_status": ["active", "inactive"],
        "team": await _d("team"),
        "name": await _d("name"),
        "email": await _d("email"),
        "role": await _d("role"),
        "nirf_rank": await _d("nirf_rank"),
    }


@ts_router.post("/employees")
async def create_employee(body: EmployeeIn, request: Request):
    await _require_auth(request)
    if not (body.name or "").strip():
        raise HTTPException(status_code=400, detail="Name required")
    scores = body.round_scores or {}
    # Auto-create missing rounds (rare for manual create; harmless).
    for rn in list(scores.keys()):
        await _ensure_round_exists(rn)
    doc = {
        "employee_status": (body.employee_status or "active").lower(),
        "name": body.name.strip(),
        "email": (body.email or "").strip(),
        "linkedin_id": (body.linkedin_id or "").strip(),
        "role": (body.role or "").strip(),
        "team": (body.team or "").strip(),
        "joining_date": _normalize_joining_date(body.joining_date),
        "college": (body.college or "").strip(),
        "nirf_rank": (body.nirf_rank or "").strip(),
        "degree": (body.degree or "").strip(),
        "passing_year": (body.passing_year or "").strip(),
        "round_scores": {k: float(v) for k, v in scores.items() if v not in (None, "")},
        "custom_fields": await _validate_custom_fields(body.custom_fields, enforce_required=True),
        "scores": {},
        "created_at": _now(),
        "updated_at": _now(),
    }
    # iter139 — email-based full replace (case-insensitive).
    persisted = await _replace_by_email(doc)
    # iter180 — apply per-round-id scores (versioned snapshot + audit).
    if body.scores:
        editor = await _require_auth(request)
        for s in body.scores:
            rid = (s or {}).get("round_id")
            if not rid:
                continue
            rdoc = await _db.ts_rounds.find_one({"_id": _oid(rid)})
            if rdoc:
                await _apply_score(persisted, rdoc, (s or {}).get("score"), editor,
                                   reason="Initial entry via Add Employee",
                                   attendance_date=(s or {}).get("attendance_date"))
    persisted = await _db.ts_employees.find_one({"_id": persisted["_id"]})
    persisted["id"] = str(persisted.pop("_id"))
    return persisted


@ts_router.put("/employees/{emp_id}")
async def update_employee(emp_id: str, body: EmployeeIn, request: Request):
    await _require_auth(request)
    exists = await _db.ts_employees.find_one({"_id": _oid(emp_id)})
    if not exists:
        raise HTTPException(status_code=404, detail="Employee not found")
    scores = body.round_scores or {}
    for rn in list(scores.keys()):
        await _ensure_round_exists(rn)
    # iter180 — merge custom fields: preserve existing (incl. inactive/historical)
    # values; only overlay validated ACTIVE-field updates sent by the form.
    merged_custom = dict(exists.get("custom_fields") or {})
    if body.custom_fields is not None:
        merged_custom.update(await _validate_custom_fields(body.custom_fields, enforce_required=False))
    await _db.ts_employees.update_one(
        {"_id": _oid(emp_id)},
        {"$set": {
            "name": body.name.strip(),
            "email": (body.email or "").strip(),
            "linkedin_id": (body.linkedin_id or "").strip(),
            "role": (body.role or "").strip(),
            "team": (body.team or "").strip(),
            "joining_date": _normalize_joining_date(body.joining_date),
            "college": (body.college or "").strip(),
            "nirf_rank": (body.nirf_rank or "").strip(),
            "degree": (body.degree or "").strip(),
            "passing_year": (body.passing_year or "").strip(),
            "round_scores": {k: float(v) for k, v in scores.items() if v not in (None, "")},
            "custom_fields": merged_custom,
            "updated_at": _now(),
        }},
    )
    # iter180 — apply per-round-id score updates (versioned snapshot + audit).
    if body.scores:
        editor = await _require_auth(request)
        emp = await _db.ts_employees.find_one({"_id": _oid(emp_id)})
        for s in body.scores:
            rid = (s or {}).get("round_id")
            if not rid:
                continue
            rdoc = await _db.ts_rounds.find_one({"_id": _oid(rid)})
            if rdoc:
                await _apply_score(emp, rdoc, (s or {}).get("score"), editor,
                                   reason="Updated via Edit Employee",
                                   attendance_date=(s or {}).get("attendance_date"))
                emp = await _db.ts_employees.find_one({"_id": _oid(emp_id)})
    # iter139 — consolidate any OTHER rows sharing this email so the
    # edited row remains the sole survivor (case-insensitive).
    await _replace_by_email(
        {"email": (body.email or "").strip()},
        exclude_id=_oid(emp_id),
    )
    return {"success": True}


@ts_router.post("/employees/bulk-delete")
async def bulk_delete_employees(request: Request, body: dict = Body(...)):  # noqa: B008
    """Delete multiple Team Score employee rows by `_id`. Narrowly filtered by
    an explicit ObjectId list from an authenticated admin confirmation
    dialog — never a collection-wide delete. Returns the deleted count so
    the UI can report partial success honestly.

    Request body: ``{"ids": ["<objectid hex>", ...]}``. Malformed hex is
    silently dropped (never 500). Only rows in `ts_employees` are touched;
    the employee's HRMS account, round catalogue and unrelated collections
    are untouched (Team Score stores its own documents)."""
    await _require_auth(request)
    ids = body.get("ids") or []
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="`ids` must be a non-empty list")
    from bson import ObjectId
    oids = []
    for s in ids:
        try:
            oids.append(ObjectId(str(s).strip()))
        except Exception:  # noqa: BLE001
            continue
    if not oids:
        raise HTTPException(status_code=400, detail="No valid employee IDs supplied")
    res = await _db.ts_employees.delete_many({"_id": {"$in": oids}})
    return {"success": True, "requested": len(ids), "deleted": res.deleted_count,
            "missing": len(ids) - res.deleted_count}


@ts_router.delete("/employees/{emp_id}")
async def delete_employee(emp_id: str, request: Request):
    await _require_auth(request)
    r = await _db.ts_employees.delete_one({"_id": _oid(emp_id)})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"success": True}


@ts_router.post("/employees/{emp_id}/activate")
async def activate_employee(emp_id: str, request: Request):
    await _require_auth(request)
    r = await _db.ts_employees.update_one(
        {"_id": _oid(emp_id)},
        {"$set": {"employee_status": "active", "updated_at": _now()}},
    )
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"success": True, "employee_status": "active"}


@ts_router.post("/employees/{emp_id}/deactivate")
async def deactivate_employee(emp_id: str, request: Request):
    await _require_auth(request)
    r = await _db.ts_employees.update_one(
        {"_id": _oid(emp_id)},
        {"$set": {"employee_status": "inactive", "updated_at": _now()}},
    )
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"success": True, "employee_status": "inactive"}


# ─────────────────────── Export ──────────────────────────────────────────

async def _collect_export_rows(filter_q: dict, historical: bool = False,
                               template: bool = False):
    # iter180 — dynamic export: base cols + active custom fields + active
    # rounds (read from the per-round-id `scores` model, legacy round_scores
    # as fallback). `historical=True` also includes inactive/archived fields
    # and rounds. All cells are guarded against spreadsheet formula injection.
    if historical:
        rounds = await _db.ts_rounds.find({}).to_list(None)
        field_defs = await _db.ts_field_defs.find({"status": {"$ne": "archived"}}).to_list(None)
        hist_fields = await _db.ts_field_defs.find({"status": "archived"}).to_list(None)
    else:
        rounds = await _db.ts_rounds.find({"status": "active"}).to_list(None)
        field_defs = await _db.ts_field_defs.find({"status": "active"}).to_list(None)
        hist_fields = []
    rounds.sort(key=lambda r: (r.get("display_order", 10 ** 9), (r.get("round_name") or "").lower()))
    field_defs.sort(key=lambda f: f.get("display_order", 0))
    all_fields = field_defs + hist_fields

    def _safe(v):
        s = "" if v is None else str(v)
        return ("'" + s) if (s and s[0] in ("=", "+", "-", "@", "\t", "\r")) else s

    emps = [] if template else await _db.ts_employees.find(filter_q).to_list(None)
    actives = [e for e in emps if (e.get("employee_status") or "active").lower() == "active"]
    inactives = [e for e in emps if (e.get("employee_status") or "active").lower() == "inactive"]
    actives.sort(key=lambda e: (e.get("name") or "").lower())
    inactives.sort(key=lambda e: (e.get("name") or "").lower())

    base_cols = ["Team", "Name", "Email ID", "LinkedIn ID", "Role", "Joining Date",
                 "College", "NIRF Rank", "Degree", "Passing Year"]

    def _fmt_total(ts):
        if ts in (None, ""):
            return None
        try:
            f = float(ts)
            return None if f <= 0 else (str(int(f)) if f.is_integer() else str(f))
        except (TypeError, ValueError):
            return str(ts)

    def _round_header(r):
        t = _fmt_total(_round_current_max(r))
        label = r.get("round_name")
        if (r.get("status", "active")) != "active":
            label = f"{label} [{r.get('status')}]"
        return label if t is None else f"{label}({t})"

    def _date_header(r):
        return f"{r.get('round_name')} Date (YYYY-MM-DD)"

    field_headers = [f.get("label") for f in all_fields]
    round_headers = []
    for r in rounds:
        if _round_current_req_date(r):
            round_headers.append(_date_header(r))
        round_headers.append(_round_header(r))
    headers = base_cols + field_headers + round_headers

    def _fmt_cell(score, total):
        if score in (None, ""):
            return "N/A"
        try:
            s = float(score)
        except (TypeError, ValueError):
            return str(score)
        s_str = str(int(s)) if s.is_integer() else str(s)
        if total in (None, "") or (isinstance(total, (int, float)) and float(total) <= 0):
            return s_str
        try:
            t = float(total)
            t_str = str(int(t)) if t.is_integer() else str(t)
            return f"{s_str}/{t_str} ({(s / t) * 100:.2f}%)"
        except (TypeError, ValueError, ZeroDivisionError):
            return s_str

    def _custom_display(fdef, val):
        if val is None or val == "" or (isinstance(val, list) and not val):
            return ""
        t = fdef.get("type")
        if t == "multiselect":
            return ", ".join(val if isinstance(val, list) else [str(val)])
        if t == "yesno":
            return "Yes" if str(val).lower() == "yes" else "No"
        if t == "checkbox":
            return "Yes" if val else "No"
        return str(val)

    def emp_row(e):
        cf = e.get("custom_fields") or {}
        emp_scores = e.get("scores") or {}
        legacy = e.get("round_scores") or {}
        row = [
            e.get("team") or "", e.get("name") or "", e.get("email") or "",
            e.get("linkedin_id") or "", e.get("role") or "",
            _format_joining_date_display(e.get("joining_date") or ""),
            e.get("college") or "", e.get("nirf_rank") or "",
            e.get("degree") or "", e.get("passing_year") or "",
        ]
        for f in all_fields:
            row.append(_custom_display(f, cf.get(f.get("field_id"))))
        for r in rounds:
            rid = str(r["_id"])
            sc = emp_scores.get(rid)
            if _round_current_req_date(r):
                adate = sc.get("attendance_date") if sc else None
                row.append(_format_joining_date_display(adate) if adate else "N/A")
            if sc is not None and sc.get("score") is not None:
                row.append(_fmt_cell(sc.get("score"), sc.get("max_score") or _round_current_max(r)))
            elif r.get("round_name") in legacy and legacy.get(r["round_name"]) not in (None, ""):
                row.append(_fmt_cell(legacy.get(r["round_name"]), _round_current_max(r)))
            else:
                row.append("N/A")
        return [_safe(c) for c in row]

    headers = [_safe(h) for h in headers]
    if template:
        return headers, []
    rows = [emp_row(e) for e in actives]
    if inactives:
        rows.append([_safe("INACTIVE EMPLOYEES")] + [""] * (len(headers) - 1))
        rows.extend([emp_row(e) for e in inactives])
    return headers, rows


@ts_router.get("/export")
async def export_team_scores(
    request: Request,
    fmt: str = Query("csv", regex="^(csv|xlsx)$"),
    employee_status: Optional[str] = None,
    name: Optional[str] = None,
    email: Optional[str] = None,
    role: Optional[str] = None,
    nirf_rank: Optional[str] = None,
    historical: int = Query(0, ge=0, le=1),
    template: int = Query(0, ge=0, le=1),
):
    await _require_auth(request)
    q = _build_filter_query({
        "employee_status": employee_status, "name": name, "email": email,
        "role": role, "nirf_rank": nirf_rank,
    })
    headers, rows = await _collect_export_rows(q, historical=bool(historical),
                                               template=bool(template))
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(headers)
        w.writerows(rows)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="team_scores.csv"'},
        )
    # xlsx
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Team Scores"
    ws.append(headers)
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return StreamingResponse(
        out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="team_scores.xlsx"'},
    )


# ─────────────────────── Import ──────────────────────────────────────────

# iter135 — Round columns are NOT parsed any more. After the standard
# employee columns, every remaining header is treated as the complete
# Team Round Name exactly as it appears in the file (no bracket
# processing, no total-score extraction).
_BASE_COL_MAP = {
    "name": "name", "employee name": "name", "full name": "name",
    "email": "email", "email id": "email", "email_id": "email",
    "email id/ teams": "email", "email id/teams": "email",
    "official email/ teams id": "email_teams_id",
    "official email/teams id": "email_teams_id",
    "linkedin": "linkedin_id", "linkedin id": "linkedin_id", "linkedin_id": "linkedin_id",
    "linkedin url": "linkedin_url", "linkedin profile": "linkedin_url",
    "role": "role", "designation": "role",
    "joining date": "joining_date", "joining_date": "joining_date", "doj": "joining_date",
    "relieving date": "relieving_date", "relieving_date": "relieving_date",
    "s.no": "s_no", "sno": "s_no", "s_no": "s_no", "serial no": "s_no", "serial_no": "s_no",
    "team": "team", "department": "team",
    "employment status": "employment_status", "employment_status": "employment_status",
    "college": "college", "institute": "college",
    "nirf rank": "nirf_rank", "nirf_rank": "nirf_rank", "nirf": "nirf_rank",
    "nirf (2025 engineering)": "nirf_rank", "nirf (engineering)": "nirf_rank",
    "degree": "degree", "qualification": "degree",
    "passing year": "passing_year", "passing_year": "passing_year", "year of passing": "passing_year",
}

# iter156 — Header auto-detection: the Consolidated workbook puts a merged
# group-header on row 1 and the actual column labels on row 2. Scan up to
# `_HEADER_SCAN_MAX` leading rows and pick the first one that has at least
# `_HEADER_MIN_NONEMPTY` non-empty string cells AND at least one recognised
# base column, so legacy uploads (header on row 1) continue to work.
_HEADER_SCAN_MAX = 10
_HEADER_MIN_NONEMPTY = 3


def _header_key(h: Any) -> str:
    return re.sub(r"\s+", " ", str(h or "").strip()).lower()


def _excel_letter(col_index_1based: int) -> str:
    """Convert a 1-based column index into the Excel letter (A, B, ..., Z,
    AA, AB, ..., DJ, ...). We avoid pulling `openpyxl.utils.get_column_letter`
    into this helper so the function stays usable from CSV import paths too."""
    n = col_index_1based
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _find_header_row(rows: list) -> int:
    """Return the 0-based index of the row that contains the column headers.

    A row qualifies when it has ≥ `_HEADER_MIN_NONEMPTY` non-empty string
    cells and at least one cell matches `_BASE_COL_MAP` (so the "Name" column
    can be located for row ingestion). Falls back to row 0 if nothing obvious
    is found so the legacy single-header CSV path keeps working."""
    scan = min(_HEADER_SCAN_MAX, len(rows))
    for i in range(scan):
        non_empty = [c for c in rows[i] if str(c or "").strip()]
        if len(non_empty) < _HEADER_MIN_NONEMPTY:
            continue
        if any(_header_key(c) in _BASE_COL_MAP for c in rows[i]):
            return i
    return 0


def _cell_value(v: Any) -> Any:
    """Return a JSON-safe representation of an Excel cell.

    - `None` and empty strings stay as "" so blanks never collapse to 0.
    - Datetime/date → ISO 'yyyy-mm-dd' strings (Excel date serials are
      already converted by openpyxl when the cell is typed as a date).
    - Integer-valued floats become plain ints so ``0.0`` is persisted as ``0``.
    - Everything else round-trips as-is."""
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        return v.strip() if v.strip() != v else v
    return v


def _is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def _normalize_status(v: Any) -> str:
    """Map the Excel 'Employment Status' column to the canonical
    `employee_status` ("active" | "inactive"). Preserves the original
    verbatim string on the doc via `employment_status` for display."""
    s = str(v or "").strip().lower()
    if s in ("inactive", "relieved", "ex", "left", "exited"):
        return "inactive"
    return "active"


def _import_key(team: str, name: str, joining_date: str, s_no: Any) -> str:
    """Stable composite identifier for duplicate detection on re-import.
    Based on (team, lowercased-name, joining_date, s_no) so the same
    employee row maps to the same document across reruns even when
    email is missing or shared. Returns '' if `name` is blank — unnamed
    rows are routed to a separate review collection and never match by
    this key."""
    nm = re.sub(r"\s+", " ", str(name or "").strip().lower())
    if not nm:
        return ""
    sn = str(s_no or "").strip()
    jd = (joining_date or "").strip()
    tm = (team or "").strip().lower()
    base = f"{tm}|{nm}|{jd}|{sn}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()  # noqa: S324 — stable composite key, not a password


def _row_has_inactive_marker(row) -> bool:
    return any(
        isinstance(v, str) and "inactive employees" in v.strip().lower()
        for v in row
    )


@ts_router.post("/import")
async def import_team_scores(
    request: Request,
    file: UploadFile = File(...),
    preview: int = Query(0, ge=0, le=1),
):
    # When called directly (tests) the Query default is not resolved to an int.
    if not isinstance(preview, int):
        preview = 0
    """Import the Consolidated workbook.

    Supports CSV, .xls and .xlsx. Auto-detects the header row (skips the
    leading merged-group row on the Consolidated sheet). Every one of the
    original columns is preserved verbatim on each employee doc under
    `raw_columns`, so blank stays blank, zero stays zero, dates keep their
    original representation and duplicated headers (e.g. "Score /10" ×5)
    are not collapsed. Rows with a blank `Name` are routed to the
    `ts_employees_unnamed` collection for admin review instead of being
    silently discarded or getting a fabricated name.

    Query param `preview=1` runs in dry-run mode: nothing is written to
    `ts_employees` / `ts_rounds` / `ts_employees_unnamed`. The response
    contains the header mapping, row counts by team/status, the 2
    unnamed rows and the first 10 named rows so admins can validate the
    mapping before committing.
    """
    importer = await _require_auth(request)
    raw = await file.read()
    filename = (file.filename or "").lower()
    rows: list = []
    if filename.endswith(".csv"):
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        rows = [r for r in reader]
    elif filename.endswith(".xlsx") or filename.endswith(".xls"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(raw), data_only=True)
        ws = wb.active
        for r in ws.iter_rows(values_only=True):
            rows.append(list(r))
    else:
        raise HTTPException(status_code=400, detail="Use .csv or .xlsx")

    if not rows:
        raise HTTPException(status_code=400, detail="Empty file")

    # iter156 — Auto-detect header row (Consolidated workbook puts headers on row 2).
    header_row_idx = _find_header_row(rows)
    headers = [str(h or "").strip() for h in rows[header_row_idx]]
    body = rows[header_row_idx + 1:]

    # iter157 — Build the authoritative ordered column schema from row 2 of
    # the uploaded workbook. Excel column A → index 0 → position 1 in the
    # UI; Excel column DJ → index 113 → position 114. The frontend renders
    # the Team Score table STRICTLY against this schema so the display
    # order is guaranteed to match the Excel left-to-right sequence, even
    # when two columns share the same heading.
    column_schema = [
        {"col": i,
         "letter": _excel_letter(i + 1),
         "header": headers[i],
         "header_original": rows[header_row_idx][i],
         "column_id": f"c{i:03d}"}  # stable per-position identifier
        for i in range(len(headers))
    ]

    # Column classification: base-field columns vs round-score columns.
    base_idx: dict = {}
    round_idx: list = []  # list of (col_index, round_name_verbatim)
    base_dupes: list = []  # (header, col_index) when two headers map to the same base field
    unmapped_blank_headers: list = []  # col_indexes with blank header but data below
    # iter181 — resolve active custom-field columns by their label so imported
    # custom values persist to stable field IDs (not treated as round columns).
    active_cf_defs = await _db.ts_field_defs.find({"status": "active"}).to_list(None)
    cf_key_map = {_header_key(f["label"]): f for f in active_cf_defs}
    cf_idx: list = []
    # iter182 — resolve per-round attendance-DATE columns ("<Round> Date") and
    # known round SCORE columns (optionally decorated with "(max)") to their
    # actual round names. Unknown "<X> Date" headers are NOT auto-created.
    all_rounds_cls = await _db.ts_rounds.find({}).to_list(None)
    round_by_key = {r["round_name"].strip().lower(): r["round_name"] for r in all_rounds_cls}
    date_idx: list = []  # (col_index, actual_round_name)
    unrecognized_date_headers: list = []

    def _resolve_round_header(h: str):
        k = _header_key(h)
        base = re.sub(r"\(.*?\)\s*$", "", k).strip()  # drop a trailing "(…)"
        if base.endswith(" date"):
            rbase = base[:-5].strip()
            if rbase in round_by_key:
                return (round_by_key[rbase], "date")
            return (None, "date_unknown")
        if base in round_by_key:
            return (round_by_key[base], "score")
        return (None, None)

    for i, h in enumerate(headers):
        key = _header_key(h)
        if not h:
            unmapped_blank_headers.append(i)
            continue
        if key in _BASE_COL_MAP:
            fld = _BASE_COL_MAP[key]
            if fld in base_idx:
                # Already mapped → keep the first occurrence as the base
                # field and treat subsequent ones as additional "round"
                # columns so duplicated headers (e.g. "Role" twice) are
                # never silently dropped.
                base_dupes.append((h, i))
                round_idx.append((i, h.strip()))
            else:
                base_idx[fld] = i
            continue
        # iter181 — active custom fields resolve to their stable field_id.
        if key in cf_key_map:
            cf_idx.append((i, cf_key_map[key]))
            continue
        # iter182 — known round score / date columns.
        rr, kind = _resolve_round_header(h)
        if kind == "score" and rr:
            round_idx.append((i, rr))
            continue
        if kind == "date" and rr:
            date_idx.append((i, rr))
            continue
        if kind == "date_unknown":
            unrecognized_date_headers.append(h)
            continue
        # iter135 — otherwise treat ENTIRE header as the round name. No bracket
        # parsing, no splitting, no total-score extraction.
        round_idx.append((i, h.strip()))

    if "name" not in base_idx:
        raise HTTPException(status_code=400, detail="`Name` column missing")

    # Walk body: classify into named vs unnamed, build docs, collect preview data.
    named_docs: list = []
    unnamed_docs: list = []
    status_from_marker = "active"
    separators = 0
    skipped_blank_rows = 0
    row_errors: list = []

    for row_offset, r in enumerate(body):
        if len(r) < len(headers):
            r = list(r) + [""] * (len(headers) - len(r))
        if all(_is_blank(v) for v in r):
            skipped_blank_rows += 1
            continue
        if _row_has_inactive_marker(r):
            status_from_marker = "inactive"
            separators += 1
            continue

        def _at(field):
            i = base_idx.get(field)
            if i is None:
                return ""
            v = r[i]
            return "" if v is None else str(v).strip() if isinstance(v, str) else v

        nm = _at("name")
        raw_columns = [
            {"col": idx, "header": headers[idx], "value": _cell_value(r[idx])}
            for idx in range(len(headers))
        ]
        team_val = str(_at("team") or "").strip()
        emp_stat_verbatim = str(_at("employment_status") or "").strip()
        employee_status = _normalize_status(emp_stat_verbatim) if emp_stat_verbatim else status_from_marker

        joining_norm = _normalize_joining_date(r[base_idx["joining_date"]]
                                              if "joining_date" in base_idx else "")
        relieving_norm = _normalize_joining_date(r[base_idx["relieving_date"]]
                                                 if "relieving_date" in base_idx else "")

        # Round scores: numeric cells only — non-numeric (e.g. date strings
        # in a "Date" column) are left in raw_columns verbatim and do NOT
        # get force-converted to zero. Blank also stays blank — key is
        # simply not present in `round_scores`.
        scores = {}
        for i, rn in round_idx:
            v = r[i]
            if _is_blank(v):
                continue
            try:
                scores[rn] = float(v)
            except (TypeError, ValueError):
                continue

        # iter182 — per-round attendance dates ("<Round> Date" columns).
        # Blank stays absent; an invalid calendar date is a row-level error.
        round_dates = {}
        for i, rn in date_idx:
            v = r[i]
            if _is_blank(v):
                continue
            nd = _coerce_date(v)
            if nd is None:
                row_errors.append({"row": header_row_idx + 1 + row_offset,
                                   "field": f"{rn} Date", "error": f"Invalid date: {v!r}"})
                continue
            round_dates[rn] = nd

        # iter181 — validate & collect active custom-field values (by field_id).
        custom_vals = {}
        for ci, fdef in cf_idx:
            cv = r[ci]
            if _is_blank(cv):
                continue
            nv, cerr = _validate_value(fdef, cv.strip() if isinstance(cv, str) else cv)
            if cerr:
                row_errors.append({"row": header_row_idx + 1 + row_offset,
                                   "field": fdef["label"], "error": cerr})
                continue
            if nv is not None:
                custom_vals[fdef["field_id"]] = nv

        if not str(nm or "").strip():
            # iter156 — unnamed rows are kept for admin review.
            unnamed_docs.append({
                "source_row_index": header_row_idx + 1 + row_offset,  # 0-based position in original workbook
                "team": team_val,
                "employment_status_raw": emp_stat_verbatim,
                "employee_status": employee_status,
                "s_no": _at("s_no"),
                "joining_date": joining_norm,
                "relieving_date": relieving_norm,
                "role": str(_at("role") or "").strip(),
                "email": str(_at("email") or "").strip(),
                "raw_columns": raw_columns,
                "notes": "No employee name recorded in source workbook",
                "created_at": _now(),
                "updated_at": _now(),
            })
            continue

        email_val = str(_at("email") or "").strip()
        doc = {
            "team": team_val,
            "employment_status": emp_stat_verbatim,
            "employee_status": employee_status,
            "s_no": _at("s_no"),
            "name": str(nm).strip(),
            "joining_date": joining_norm,
            "relieving_date": relieving_norm,
            "role": str(_at("role") or "").strip(),
            "email": email_val,
            "email_teams_id": str(_at("email_teams_id") or "").strip(),
            "linkedin_id": str(_at("linkedin_id") or "").strip(),
            "linkedin_url": str(_at("linkedin_url") or "").strip(),
            "college": str(_at("college") or "").strip(),
            "nirf_rank": str(_at("nirf_rank") or "").strip(),
            "degree": str(_at("degree") or "").strip(),
            "passing_year": str(_at("passing_year") or "").strip(),
            "round_scores": scores,
            "round_dates": round_dates,
            "custom_fields": custom_vals,
            "scores": {},
            "raw_columns": raw_columns,
            "import_key": _import_key(team_val, str(nm), joining_norm, _at("s_no")),
            "created_at": _now(),
            "updated_at": _now(),
        }
        named_docs.append(doc)

    # Build counts summary (named only, by (team, employee_status)).
    from collections import Counter
    by_team_status = Counter((d["team"], d["employee_status"]) for d in named_docs)
    team_totals = Counter(d["team"] for d in named_docs)

    preview_payload = {
        "filename": file.filename,
        "header_row_index": header_row_idx,
        "headers": headers,
        "header_count": len(headers),
        "column_schema": column_schema,
        "base_columns_mapped": base_idx,
        "round_columns": [h for _, h in round_idx],
        "date_columns": [rn for _, rn in date_idx],
        "unrecognized_date_headers": unrecognized_date_headers,
        "duplicate_base_headers": base_dupes,
        "unmapped_blank_header_columns": unmapped_blank_headers,
        "counts": {
            "named_rows": len(named_docs),
            "unnamed_rows": len(unnamed_docs),
            "blank_rows_skipped": skipped_blank_rows,
            "inactive_separator_markers": separators,
            "team_totals": dict(team_totals),
            "by_team_status": {f"{t}|{s}": n for (t, s), n in by_team_status.items()},
        },
        "sample_named": [{k: d.get(k) for k in ("team", "employment_status", "name",
                                                "email", "role", "joining_date")}
                         for d in named_docs[:10]],
        "unnamed_rows": [{"source_row_index": u["source_row_index"], "team": u["team"],
                          "employee_status": u["employee_status"], "role": u["role"],
                          "s_no": u["s_no"], "email": u["email"],
                          "notes": u["notes"]} for u in unnamed_docs],
        "row_errors": row_errors,
    }
    if preview:
        return {"preview": True, **preview_payload}

    # Commit path -------------------------------------------------------------
    # iter157 — Persist the authoritative Excel-order column schema so the
    # /schema endpoint can serve the exact same ordered list across requests
    # and after server restarts. The schema is keyed by `_id="current"`;
    # the previous version is preserved under `_id="history"` for audit.
    prev_schema = await _db.ts_column_schema.find_one({"_id": "current"})
    if prev_schema:
        await _db.ts_column_schema.update_one(
            {"_id": "current"},
            {"$set": {"column_schema": column_schema, "header_row_index": header_row_idx,
                      "header_count": len(headers), "source_filename": file.filename,
                      "updated_at": _now()}},
        )
        await _db.ts_column_schema.update_one(
            {"_id": f"history_{_now()}"},
            {"$set": {"column_schema": prev_schema.get("column_schema"),
                      "superseded_at": _now()}},
            upsert=True,
        )
    else:
        await _db.ts_column_schema.insert_one(
            {"_id": "current", "column_schema": column_schema,
             "header_row_index": header_row_idx, "header_count": len(headers),
             "source_filename": file.filename,
             "created_at": _now(), "updated_at": _now()},
        )

    # Build a single bulk_write across employees + rounds to keep remote Atlas
    # latency well under the 60s proxy ceiling. 183 rows × ~4 single-doc ops
    # was timing out; one `bulk_write` finishes in a couple of seconds.
    from pymongo import ReplaceOne, InsertOne, UpdateOne

    created_rounds: list = []
    existing_round_names = {r["round_name"].lower(): r for r in
                            await _db.ts_rounds.find({}).to_list(None)}
    new_round_docs: list = []
    for _, rn in round_idx:
        if rn.lower() not in existing_round_names:
            new_round_docs.append({"round_name": rn, "total_score": None,
                                   "created_at": _now(), "updated_at": _now()})
            existing_round_names[rn.lower()] = {"round_name": rn, "total_score": None}
            created_rounds.append(rn)
    if new_round_docs:
        await _db.ts_rounds.insert_many(new_round_docs)

    # iter143 — round totals for clamping (NULL/0 totals skip clamp).
    round_totals: dict = {
        r["round_name"]: (float(r["total_score"]) if r.get("total_score") not in (None, "") else None)
        for r in existing_round_names.values()
    }
    scores_clamped = 0

    # Named rows: dedupe by `import_key` using a single bulk upsert. Re-imports
    # replace the matching doc in place — no row multiplication, no orphaned
    # legacy copies. Preserve `created_at` on existing docs by pulling them in
    # one $in-query first.
    import_keys = [d["import_key"] for d in named_docs if d.get("import_key")]
    existing_by_key = {}
    if import_keys:
        async for r in _db.ts_employees.find({"import_key": {"$in": import_keys}},
                                             {"import_key": 1, "created_at": 1, "_id": 1,
                                              "scores": 1, "custom_fields": 1}):
            existing_by_key[r["import_key"]] = r

    ops = []
    for doc in named_docs:
        for rn, sv in list(doc["round_scores"].items()):
            t = round_totals.get(rn)
            if t is not None and t > 0 and sv > t:
                doc["round_scores"][rn] = t
                scores_clamped += 1
        key = doc.get("import_key") or ""
        prior = existing_by_key.get(key)
        if prior:
            doc["created_at"] = prior.get("created_at", doc["created_at"])
            # Preserve data NOT present in this sheet: merge custom fields and
            # keep existing versioned scores (round scores applied in post-pass).
            doc["custom_fields"] = {**(prior.get("custom_fields") or {}),
                                    **(doc.get("custom_fields") or {})}
            doc["scores"] = prior.get("scores") or {}
        ops.append(ReplaceOne({"import_key": key}, doc, upsert=True))

    inserted = updated = 0
    if ops:
        res = await _db.ts_employees.bulk_write(ops, ordered=False)
        upserted_ids = getattr(res, "upserted_ids", {}) or {}
        inserted = len(upserted_ids)
        # `modified_count` reflects docs whose fields actually changed on a
        # second import; `matched_count - modified_count` would be unchanged
        # replacements. Expose "updated" as matched-but-not-upserted so a
        # re-run of the same file reports `updated == len(named_docs)`.
        updated = res.matched_count

    # iter181 — land imported round scores in the CURRENT versioned per-round-id
    # model (ts_employees.scores) the table/analytics/export read from, and
    # write an audit event per changed score. Unknown round names are NOT
    # auto-resolved into the model (they remain legacy round_scores only).
    imported_scores = 0
    if import_keys:
        round_meta = {}
        async for r in _db.ts_rounds.find({}):
            vers = r.get("versions") or [{"version": 1}]
            round_meta[r["round_name"].lower()] = {
                "id": str(r["_id"]),
                "version": r.get("current_version", vers[-1].get("version", 1)),
                "max": _round_current_max(r),
                "req_date": _round_current_req_date(r)}
        key_to_emp = {}
        async for e in _db.ts_employees.find({"import_key": {"$in": import_keys}},
                                             {"import_key": 1, "scores": 1}):
            key_to_emp[e["import_key"]] = (e["_id"], e.get("scores") or {})
        from pymongo import UpdateOne as _UpdOne
        score_ops, audit_events = [], []
        for doc in named_docs:
            tup = key_to_emp.get(doc.get("import_key"))
            if not tup:
                continue
            eid, existing_scores = tup
            new_scores = dict(existing_scores)
            doc_dates = doc.get("round_dates") or {}
            changed = False
            for rn, sv in (doc.get("round_scores") or {}).items():
                rm = round_meta.get(rn.lower())
                if not rm:
                    continue
                prev = existing_scores.get(rm["id"]) or {}
                prev_score = prev.get("score")
                prev_date = prev.get("attendance_date")
                # New/changed date for this round from the sheet (if any).
                new_date = doc_dates.get(rn)
                # Enforce the attendance-date business rule on imported scores:
                # a recorded score (incl. 0) under a date-required round needs a date.
                final_date = new_date if new_date is not None else prev_date
                if rm["req_date"] and sv is not None and not final_date:
                    row_errors.append({
                        "row": doc.get("name"), "field": f"{rn} Date",
                        "error": "Attendance date required for this round's score"})
                    continue
                new_scores[rm["id"]] = {"score": sv, "version": rm["version"],
                                        "max_score": rm["max"],
                                        "attendance_date": final_date,
                                        "updated_at": _now(), "updated_by": importer}
                if prev_score != sv or prev_date != final_date:
                    changed = True
                    audit_events.append({
                        "employee_id": str(eid), "round_id": rm["id"], "round_name": rn,
                        "version": rm["version"], "prev_score": prev_score, "new_score": sv,
                        "prev_max": prev.get("max_score"), "new_max": rm["max"],
                        "prev_attendance_date": prev_date, "new_attendance_date": final_date,
                        "editor": importer, "reason": f"Imported from spreadsheet ({file.filename})",
                        "kind": "initial" if prev_score is None else "correction", "at": _now()})
                    imported_scores += 1
            if changed:
                score_ops.append(_UpdOne({"_id": eid}, {"$set": {"scores": new_scores}}))
        if score_ops:
            await _db.ts_employees.bulk_write(score_ops, ordered=False)
        if audit_events:
            await _db.ts_score_audit.insert_many(audit_events)
    # Unnamed rows: soft-supersede any previously-captured review rows that
    # are NOT present in this upload, then upsert each current one by its
    # `source_row_index`. No collection-wide deletes; the `/unnamed`
    # endpoint filters out superseded docs so admins only see the latest
    # review set.
    unnamed_superseded = 0
    if unnamed_docs:
        current_indexes = [u["source_row_index"] for u in unnamed_docs]
        res = await _db.ts_employees_unnamed.update_many(
            {"source_row_index": {"$nin": current_indexes},
             "superseded_at": {"$exists": False}},
            {"$set": {"superseded_at": _now()}},
        )
        unnamed_superseded = res.modified_count
        un_ops = [
            UpdateOne({"source_row_index": u["source_row_index"]},
                      {"$set": u, "$unset": {"superseded_at": ""}}, upsert=True)
            for u in unnamed_docs
        ]
        await _db.ts_employees_unnamed.bulk_write(un_ops, ordered=False)

    return {
        "success": True,
        "inserted": inserted,
        "updated": updated,
        "separators": separators,
        "rounds_created": created_rounds,
        "scores_clamped": scores_clamped,
        "unnamed_rows_captured": len(unnamed_docs),
        "unnamed_rows_superseded": unnamed_superseded,
        "preview": preview_payload["counts"],
    }


@ts_router.get("/schema")
async def get_column_schema(request: Request):
    """Return the authoritative Excel-order column schema persisted by the
    most recent `/import` commit. The frontend renders the Team Score table
    STRICTLY against this ordered list — index 0 is Excel column A, index
    len-1 is the last column in the uploaded workbook. Duplicated header
    strings (e.g. "Score /10") stay as separate entries with unique
    `column_id` values so UI order can never collapse them."""
    await _require_auth(request)
    doc = await _db.ts_column_schema.find_one({"_id": "current"})
    if not doc:
        return {"column_schema": [], "header_count": 0, "header_row_index": None,
                "source_filename": None}
    return {
        "column_schema": doc.get("column_schema") or [],
        "header_count": doc.get("header_count"),
        "header_row_index": doc.get("header_row_index"),
        "source_filename": doc.get("source_filename"),
        "updated_at": doc.get("updated_at"),
    }


@ts_router.get("/unnamed")
async def list_unnamed_rows(request: Request):
    """Rows the latest import could not attach to a named employee because
    the `Name` column was blank. Kept here for admin review only — they
    never appear in the main table or in search."""
    await _require_auth(request)
    rows = await _db.ts_employees_unnamed.find(
        {"superseded_at": {"$exists": False}},
    ).sort("source_row_index", 1).to_list(None)
    return {"unnamed": [_strip_oid(r) for r in rows]}


# iter160 — Admin Import Review delete endpoints. Scoped STRICTLY to
# `ts_employees_unnamed` and only to the explicit ObjectId list sent by the
# admin confirmation dialog. Never touches `ts_employees`, `ts_rounds`,
# HRMS accounts or any unrelated collection.
@ts_router.delete("/unnamed/{unnamed_id}")
async def delete_unnamed_row(unnamed_id: str, request: Request):
    """Delete a single Admin Import Review row by its MongoDB `_id`."""
    await _require_auth(request)
    r = await _db.ts_employees_unnamed.delete_one({"_id": _oid(unnamed_id)})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Import review row not found")
    return {"success": True}


@ts_router.post("/unnamed/bulk-delete")
async def bulk_delete_unnamed_rows(request: Request, body: dict = Body(...)):  # noqa: B008
    """Delete multiple Admin Import Review rows by `_id`. Mirrors the
    iter159 employee bulk-delete contract: honest `{requested, deleted,
    missing}` envelope, malformed hex silently dropped, empty / all-
    malformed → 400. Only `ts_employees_unnamed` is touched.
    """
    await _require_auth(request)
    ids = body.get("ids") or []
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="`ids` must be a non-empty list")
    from bson import ObjectId
    oids = []
    for s in ids:
        try:
            oids.append(ObjectId(str(s).strip()))
        except Exception:  # noqa: BLE001
            continue
    if not oids:
        raise HTTPException(status_code=400, detail="No valid import review IDs supplied")
    res = await _db.ts_employees_unnamed.delete_many({"_id": {"$in": oids}})
    return {"success": True, "requested": len(ids), "deleted": res.deleted_count,
            "missing": len(ids) - res.deleted_count}


@ts_router.get("/suggest")
async def suggest_employees(request: Request, q: str = Query("", max_length=200),
                            limit: int = Query(10, ge=1, le=25)):
    """Name/email autocomplete. Case-insensitive substring match over
    `name` and `email`. Each suggestion carries the employee's name,
    team and employment status so the dropdown can show context
    straight away."""
    await _require_auth(request)
    term = (q or "").strip()
    if not term:
        return {"suggestions": []}
    # Collapse whitespace inside the query but keep the escaped original
    # for the regex so e.g. "Kath  S" matches "Kathirvel S".
    pattern = re.escape(re.sub(r"\s+", " ", term))
    rx = {"$regex": pattern, "$options": "i"}
    rows = await _db.ts_employees.find(
        {"$or": [{"name": rx}, {"email": rx}, {"email_teams_id": rx}]},
    ).limit(limit).to_list(None)
    rows.sort(key=lambda r: (
        (r.get("employee_status") or "active").lower() != "active",
        (r.get("name") or "").lower(),
    ))
    return {"suggestions": [
        {"id": str(r["_id"]), "name": r.get("name") or "", "email": r.get("email") or "",
         "team": r.get("team") or "", "employee_status": r.get("employee_status") or "active",
         "role": r.get("role") or ""}
        for r in rows
    ]}


# ═══════════════════════════════════════════════════════════════════════
# iter180 — Team Score ENHANCEMENT (Stage 1 backend foundation).
# Dynamic employee fields, round lifecycle + versioned max scores,
# per-round-id score records with audit, config history, comparison.
# Additive & non-destructive: legacy `round_scores` (keyed by name) is left
# untouched; new per-round-id scores live under `ts_employees.scores`.
# New collections: ts_field_defs, ts_score_audit, ts_config_history.
# ═══════════════════════════════════════════════════════════════════════

FIELD_TYPES = {"text", "multiline", "number", "date", "email", "phone",
               "url", "dropdown", "multiselect", "yesno", "checkbox"}
_OPTION_TYPES = {"dropdown", "multiselect"}
_COMPATIBLE_TYPE_CHANGES = {("text", "multiline"), ("multiline", "text")}
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SAMPLE_TAG = "__ts_sample__"


def _slugify(label: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (label or "").strip().lower()).strip("_")
    return s or "field"


async def _unique_field_id(base: str) -> str:
    fid, n = base, 2
    while await _db.ts_field_defs.find_one({"field_id": fid}):
        fid = f"{base}_{n}"
        n += 1
    return fid


def _norm_options(options) -> list:
    out = []
    for o in (options or []):
        if isinstance(o, str):
            v = o.strip()
            if v:
                out.append({"value": v, "label": v, "active": True})
        elif isinstance(o, dict):
            v = o.get("value") if o.get("value") is not None else o.get("label")
            if v is None or str(v).strip() == "":
                continue
            out.append({"value": str(v), "label": str(o.get("label", v)),
                        "active": bool(o.get("active", True))})
    return out


def _field_public(f: dict) -> dict:
    return {
        "field_id": f.get("field_id"), "label": f.get("label"),
        "type": f.get("type"), "required": bool(f.get("required")),
        "status": f.get("status", "active"),
        "display_order": f.get("display_order", 0),
        "show_in_table": f.get("show_in_table", True),
        "options": f.get("options") or [],
        "sample": bool(f.get("sample")),
        "created_at": f.get("created_at"), "updated_at": f.get("updated_at"),
    }


def _validate_value(fdef: dict, value):
    """Return (normalized_value, error). Empty is allowed here; required
    enforcement is the caller's job. Historical option values are NOT
    re-validated — only values written through this path are checked."""
    t = fdef.get("type")
    if value in (None, "", []):
        return None, None
    try:
        if t in ("text", "multiline"):
            return str(value), None
        if t == "number":
            return float(value), None
        if t == "date":
            return (_normalize_joining_date(value) or None), None
        if t == "email":
            s = str(value).strip()
            return (s, None) if _EMAIL_RE.match(s) else (None, "Invalid email")
        if t == "phone":
            return (re.sub(r"[^\d+]", "", str(value)) or None), None
        if t == "url":
            s = str(value).strip()
            return (s, None) if re.match(r"^https?://", s) else (None, "Invalid URL")
        if t == "yesno":
            s = str(value).strip().lower()
            if s in ("yes", "true", "1"):
                return "yes", None
            if s in ("no", "false", "0"):
                return "no", None
            return None, "Must be Yes or No"
        if t == "checkbox":
            return (str(value).strip().lower() in ("true", "1", "yes", "on")), None
        if t == "dropdown":
            opts = {o["value"] for o in (fdef.get("options") or []) if o.get("active", True)}
            s = str(value)
            return (s, None) if s in opts else (None, f"'{s}' is not an allowed option")
        if t == "multiselect":
            opts = {o["value"] for o in (fdef.get("options") or []) if o.get("active", True)}
            vals = value if isinstance(value, list) else [
                v.strip() for v in str(value).split(",") if v.strip()]
            bad = [v for v in vals if v not in opts]
            return (vals, None) if not bad else (None, f"Not allowed: {', '.join(bad)}")
    except (ValueError, TypeError):
        return None, f"Invalid value for {t}"
    return str(value), None


async def _log_config(entity, entity_id, action, details, editor):
    await _db.ts_config_history.insert_one({
        "entity": entity, "entity_id": str(entity_id), "action": action,
        "details": details or {}, "editor": editor or "system", "at": _now(),
    })


def _round_current_max(r: dict) -> float:
    vers = r.get("versions")
    if vers:
        cv = r.get("current_version", vers[-1].get("version"))
        for v in vers:
            if v.get("version") == cv:
                return float(v.get("max_score", 0) or 0)
        return float(vers[-1].get("max_score", 0) or 0)
    return float(r.get("total_score", 0) or 0)


def _round_current_req_date(r: dict) -> bool:
    """Current-version attendance-date requirement for a round."""
    vers = r.get("versions")
    if vers:
        cv = r.get("current_version", vers[-1].get("version"))
        for v in vers:
            if v.get("version") == cv:
                if "require_attendance_date" in v:
                    return bool(v.get("require_attendance_date"))
                break
    return bool(r.get("require_attendance_date", False))


def _round_public(r: dict) -> dict:
    vers = r.get("versions") or [{
        "version": 1, "max_score": float(r.get("total_score", 0) or 0),
        "created_at": r.get("created_at")}]
    return {
        "id": str(r.get("_id")), "round_name": r.get("round_name"),
        "description": r.get("description", ""),
        "status": r.get("status", "active"),
        "display_order": r.get("display_order", 0),
        "current_version": r.get("current_version", vers[-1].get("version")),
        "max_score": _round_current_max(r),
        "total_score": _round_current_max(r),
        "require_attendance_date": _round_current_req_date(r),
        "versions": vers,
        "sample": bool(r.get("sample")),
        "created_at": r.get("created_at"), "updated_at": r.get("updated_at"),
    }


async def _apply_round_config(r: dict, new_max: float, new_req_date, editor: str) -> dict:
    """Change a round's maximum and/or attendance-date requirement. If any
    employee already has a recorded score for this round, create ONE new
    coherent version (historical scores keep their own version snapshot).
    Otherwise edit the current version in place. `new_req_date=None` leaves
    the current requirement unchanged."""
    rid = str(r["_id"])
    new_max = float(new_max)
    old_max = _round_current_max(r)
    old_req = _round_current_req_date(r)
    new_req = old_req if new_req_date is None else bool(new_req_date)
    if new_max == old_max and new_req == old_req:
        return _round_public(r)
    vers = [dict(v) for v in (r.get("versions") or [
        {"version": 1, "max_score": old_max, "require_attendance_date": old_req,
         "created_at": r.get("created_at")}])]
    has_scores = await _db.ts_employees.find_one({f"scores.{rid}.score": {"$ne": None}})
    if has_scores:
        newv = max(v.get("version", 0) for v in vers) + 1
        vers.append({"version": newv, "max_score": new_max,
                     "require_attendance_date": new_req, "created_at": _now()})
        upd = {"versions": vers, "current_version": newv, "total_score": new_max,
               "require_attendance_date": new_req, "updated_at": _now()}
        await _log_config("round", rid, "config_versioned",
                          {"max_from": old_max, "max_to": new_max,
                           "req_date_from": old_req, "req_date_to": new_req,
                           "version": newv}, editor)
    else:
        cv = r.get("current_version", vers[-1]["version"])
        for v in vers:
            if v.get("version") == cv:
                v["max_score"] = new_max
                v["require_attendance_date"] = new_req
        upd = {"versions": vers, "total_score": new_max,
               "require_attendance_date": new_req, "updated_at": _now()}
        await _log_config("round", rid, "config_changed",
                          {"max_from": old_max, "max_to": new_max,
                           "req_date_from": old_req, "req_date_to": new_req}, editor)
    await _db.ts_rounds.update_one({"_id": r["_id"]}, {"$set": upd})
    return _round_public({**r, **upd})


async def _apply_max_score(r: dict, new_max: float, editor: str) -> dict:
    """Backwards-compatible wrapper — changes max only, keeps req-date."""
    return await _apply_round_config(r, new_max, None, editor)


async def _validate_custom_fields(incoming: dict, enforce_required: bool) -> dict:
    """Validate incoming {field_id: value} against ACTIVE field defs. Returns
    the normalized active-field values only. Required enforcement is applied
    only when `enforce_required` (new records / explicit edit of the field)."""
    incoming = incoming or {}
    defs = await _db.ts_field_defs.find({"status": "active"}).to_list(None)
    out = {}
    for f in defs:
        fid = f["field_id"]
        if fid in incoming:
            val, err = _validate_value(f, incoming[fid])
            if err:
                raise HTTPException(status_code=400, detail=f"{f['label']}: {err}")
            if val is not None:
                out[fid] = val
        if enforce_required and f.get("required") and out.get(fid) in (None, "", []):
            raise HTTPException(status_code=400, detail=f"{f['label']} is required")
    return out


async def _apply_score(emp: dict, round_doc: dict, new_score, editor: str,
                       reason: str = "Set via employee form", attendance_date=None):
    """Write a per-round-id score with the current version/max snapshot and an
    audit event. Validates against the round's current maximum and enforces
    the attendance-date requirement when the round's current version needs it."""
    rid = str(round_doc["_id"])
    cur_max = _round_current_max(round_doc)
    req_date = _round_current_req_date(round_doc)
    cv = round_doc.get("current_version",
                        (round_doc.get("versions") or [{"version": 1}])[-1]["version"])
    if new_score is not None:
        new_score = float(new_score)
        if new_score < 0 or new_score > cur_max:
            raise HTTPException(
                status_code=400,
                detail=f"Score for {round_doc.get('round_name')} must be between 0 and {cur_max}")
    norm_date = _parse_attendance_date(attendance_date)
    prev = (emp.get("scores") or {}).get(rid)
    prev_score = prev.get("score") if prev else None
    prev_max = prev.get("max_score") if prev else None
    prev_date = prev.get("attendance_date") if prev else None
    is_initial = prev is None or prev_score is None
    score_changed = prev_score != new_score
    date_changed = norm_date is not None and norm_date != prev_date
    if not score_changed and not date_changed:
        return
    # Preserve an existing date when the score is unchanged and no new date given.
    final_date = norm_date if norm_date is not None else (prev_date if not score_changed else None)
    if req_date and new_score is not None and not final_date:
        raise HTTPException(
            status_code=400,
            detail=f"Attendance date is required to record a score for {round_doc.get('round_name')}")
    entry = {"score": new_score, "version": cv, "max_score": cur_max,
             "attendance_date": final_date,
             "updated_at": _now(), "updated_by": editor}
    await _db.ts_employees.update_one(
        {"_id": emp["_id"]}, {"$set": {f"scores.{rid}": entry, "updated_at": _now()}})
    await _db.ts_score_audit.insert_one({
        "employee_id": str(emp["_id"]), "round_id": rid,
        "round_name": round_doc.get("round_name"), "version": cv,
        "prev_score": prev_score, "new_score": new_score,
        "prev_max": prev_max, "new_max": cur_max,
        "prev_attendance_date": prev_date, "new_attendance_date": final_date,
        "editor": editor,
        "reason": reason, "kind": "initial" if is_initial else "correction",
        "at": _now()})


# ─────────────────────── Dynamic field definitions ───────────────────────

class FieldDefIn(BaseModel):
    label: str
    type: str
    required: Optional[bool] = False
    display_order: Optional[int] = None
    show_in_table: Optional[bool] = True
    options: Optional[list] = None
    field_id: Optional[str] = None


class FieldUpdateIn(BaseModel):
    label: Optional[str] = None
    required: Optional[bool] = None
    display_order: Optional[int] = None
    show_in_table: Optional[bool] = None
    options: Optional[list] = None
    type: Optional[str] = None


class StatusIn(BaseModel):
    status: str


class ReorderIn(BaseModel):
    order: list


class MaxScoreIn(BaseModel):
    max_score: float
    reason: Optional[str] = ""


class ScoreIn(BaseModel):
    round_id: str
    score: Optional[float] = None
    reason: Optional[str] = ""
    attendance_date: Optional[str] = None


@ts_router.get("/fields")
async def list_fields(request: Request, status: Optional[str] = None):
    await _require_auth(request)
    q = {}
    if status in ("active", "inactive", "archived"):
        q["status"] = status
    elif status == "non_archived":
        q["status"] = {"$ne": "archived"}
    rows = await _db.ts_field_defs.find(q).sort("display_order", 1).to_list(None)
    return {"fields": [_field_public(f) for f in rows]}


@ts_router.post("/fields")
async def create_field(body: FieldDefIn, request: Request):
    editor = await _require_auth(request)
    label = (body.label or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="Field label required")
    t = (body.type or "").strip().lower()
    if t not in FIELD_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported field type '{t}'")
    fid = await _unique_field_id(_slugify(body.field_id or label))
    order = body.display_order
    if order is None:
        last = await _db.ts_field_defs.find_one(sort=[("display_order", -1)])
        order = ((last or {}).get("display_order", 0)) + 1
    doc = {"field_id": fid, "label": label, "type": t,
           "required": bool(body.required), "status": "active",
           "display_order": int(order),
           "show_in_table": bool(body.show_in_table) if body.show_in_table is not None else True,
           "options": _norm_options(body.options) if t in _OPTION_TYPES else [],
           "created_at": _now(), "updated_at": _now()}
    await _db.ts_field_defs.insert_one(doc)
    await _log_config("field", fid, "created", {"label": label, "type": t}, editor)
    return _field_public(doc)


@ts_router.put("/fields/{field_id}")
async def update_field(field_id: str, body: FieldUpdateIn, request: Request):
    editor = await _require_auth(request)
    f = await _db.ts_field_defs.find_one({"field_id": field_id})
    if not f:
        raise HTTPException(status_code=404, detail="Field not found")
    upd = {"updated_at": _now()}
    changes = {}
    if body.label is not None and body.label.strip():
        upd["label"] = body.label.strip()
        changes["label"] = upd["label"]
    if body.required is not None:
        upd["required"] = bool(body.required)
        changes["required"] = upd["required"]
    if body.display_order is not None:
        upd["display_order"] = int(body.display_order)
    if body.show_in_table is not None:
        upd["show_in_table"] = bool(body.show_in_table)
        changes["show_in_table"] = upd["show_in_table"]
    if body.options is not None and f.get("type") in _OPTION_TYPES:
        upd["options"] = _norm_options(body.options)
    if body.type is not None and body.type.strip().lower() != f.get("type"):
        newt = body.type.strip().lower()
        if newt not in FIELD_TYPES:
            raise HTTPException(status_code=400, detail="Unsupported field type")
        has_values = await _db.ts_employees.find_one(
            {f"custom_fields.{field_id}": {"$nin": [None, "", []]}})
        if has_values and (f.get("type"), newt) not in _COMPATIBLE_TYPE_CHANGES:
            raise HTTPException(
                status_code=409,
                detail=(f"Cannot change type from {f.get('type')} to {newt}: "
                        "existing values would be invalidated. Create a new field instead."))
        upd["type"] = newt
        changes["type"] = newt
        if newt in _OPTION_TYPES and "options" not in upd:
            upd["options"] = _norm_options(body.options or f.get("options"))
    await _db.ts_field_defs.update_one({"field_id": field_id}, {"$set": upd})
    await _log_config("field", field_id, "updated", changes, editor)
    return _field_public({**f, **upd})


@ts_router.post("/fields/{field_id}/status")
async def set_field_status(field_id: str, body: StatusIn, request: Request):
    editor = await _require_auth(request)
    st = (body.status or "").lower()
    if st not in ("active", "inactive", "archived"):
        raise HTTPException(status_code=400, detail="Invalid status")
    f = await _db.ts_field_defs.find_one({"field_id": field_id})
    if not f:
        raise HTTPException(status_code=404, detail="Field not found")
    await _db.ts_field_defs.update_one(
        {"field_id": field_id}, {"$set": {"status": st, "updated_at": _now()}})
    await _log_config("field", field_id, f"status:{st}",
                      {"from": f.get("status", "active"), "to": st}, editor)
    return {"success": True, "status": st}


@ts_router.post("/fields/{field_id}/duplicate")
async def duplicate_field(field_id: str, request: Request):
    editor = await _require_auth(request)
    f = await _db.ts_field_defs.find_one({"field_id": field_id})
    if not f:
        raise HTTPException(status_code=404, detail="Field not found")
    fid = await _unique_field_id(_slugify(f["field_id"] + "_copy"))
    last = await _db.ts_field_defs.find_one(sort=[("display_order", -1)])
    doc = {"field_id": fid, "label": f["label"] + " (Copy)", "type": f["type"],
           "required": bool(f.get("required")), "status": "active",
           "display_order": ((last or {}).get("display_order", 0)) + 1,
           "show_in_table": f.get("show_in_table", True),
           "options": f.get("options") or [],
           "created_at": _now(), "updated_at": _now()}
    await _db.ts_field_defs.insert_one(doc)
    await _log_config("field", fid, "duplicated", {"from": field_id}, editor)
    return _field_public(doc)


@ts_router.post("/fields/reorder")
async def reorder_fields(body: ReorderIn, request: Request):
    editor = await _require_auth(request)
    for i, fid in enumerate(body.order or []):
        await _db.ts_field_defs.update_one(
            {"field_id": fid}, {"$set": {"display_order": i, "updated_at": _now()}})
    await _log_config("field", "*", "reordered", {"order": body.order}, editor)
    return {"success": True}


# ─────────────────────── Round lifecycle ─────────────────────────────────

@ts_router.post("/rounds/{round_id}/status")
async def set_round_status(round_id: str, body: StatusIn, request: Request):
    editor = await _require_auth(request)
    st = (body.status or "").lower()
    if st not in ("active", "inactive", "archived"):
        raise HTTPException(status_code=400, detail="Invalid status")
    r = await _db.ts_rounds.find_one({"_id": _oid(round_id)})
    if not r:
        raise HTTPException(status_code=404, detail="Round not found")
    await _db.ts_rounds.update_one(
        {"_id": r["_id"]}, {"$set": {"status": st, "updated_at": _now()}})
    await _log_config("round", round_id, f"status:{st}",
                      {"from": r.get("status", "active"), "to": st}, editor)
    return {"success": True, "status": st}


@ts_router.post("/rounds/{round_id}/duplicate")
async def duplicate_round(round_id: str, request: Request):
    editor = await _require_auth(request)
    r = await _db.ts_rounds.find_one({"_id": _oid(round_id)})
    if not r:
        raise HTTPException(status_code=404, detail="Round not found")
    base = (r.get("round_name") or "Round") + " (Copy)"
    name, n = base, 2
    while await _db.ts_rounds.find_one(
            {"round_name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}):
        name = f"{base} {n}"
        n += 1
    mx = _round_current_max(r)
    last = await _db.ts_rounds.find_one(sort=[("display_order", -1)])
    doc = {"round_name": name, "description": r.get("description", ""),
           "total_score": mx, "status": "active",
           "display_order": ((last or {}).get("display_order", 0)) + 1,
           "current_version": 1,
           "versions": [{"version": 1, "max_score": mx, "created_at": _now()}],
           "created_at": _now(), "updated_at": _now()}
    res = await _db.ts_rounds.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _log_config("round", res.inserted_id, "duplicated", {"from": round_id}, editor)
    return _round_public(doc)


@ts_router.post("/rounds/reorder")
async def reorder_rounds(body: ReorderIn, request: Request):
    editor = await _require_auth(request)
    for i, rid in enumerate(body.order or []):
        try:
            await _db.ts_rounds.update_one(
                {"_id": _oid(rid)}, {"$set": {"display_order": i, "updated_at": _now()}})
        except HTTPException:
            continue
    await _log_config("round", "*", "reordered", {"order": body.order}, editor)
    return {"success": True}


@ts_router.post("/rounds/{round_id}/max-score")
async def change_round_max(round_id: str, body: MaxScoreIn, request: Request):
    editor = await _require_auth(request)
    r = await _db.ts_rounds.find_one({"_id": _oid(round_id)})
    if not r:
        raise HTTPException(status_code=404, detail="Round not found")
    if float(body.max_score) <= 0:
        raise HTTPException(status_code=400, detail="Maximum score must be positive")
    return await _apply_max_score(r, body.max_score, editor)


# ─────────────────────── Score entry + audit ─────────────────────────────

@ts_router.put("/employees/{emp_id}/scores")
async def set_employee_score(emp_id: str, body: ScoreIn, request: Request):
    editor = await _require_auth(request)
    emp = await _db.ts_employees.find_one({"_id": _oid(emp_id)})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    r = await _db.ts_rounds.find_one({"_id": _oid(body.round_id)})
    if not r:
        raise HTTPException(status_code=404, detail="Round not found")
    rid = str(r["_id"])
    cur_max = _round_current_max(r)
    req_date = _round_current_req_date(r)
    cv = r.get("current_version", (r.get("versions") or [{"version": 1}])[-1]["version"])
    new_score = body.score
    if new_score is not None:
        new_score = float(new_score)
        if new_score < 0:
            raise HTTPException(status_code=400, detail="Score cannot be negative")
        if new_score > cur_max:
            raise HTTPException(status_code=400,
                                detail=f"Score {new_score} exceeds maximum {cur_max}")
    norm_date = _parse_attendance_date(body.attendance_date)
    scores = emp.get("scores") or {}
    prev = scores.get(rid)
    prev_score = prev.get("score") if prev else None
    prev_max = prev.get("max_score") if prev else None
    prev_date = prev.get("attendance_date") if prev else None
    is_initial = prev is None or prev_score is None
    score_changed = prev_score != new_score
    date_changed = norm_date is not None and norm_date != prev_date
    if not is_initial and (score_changed or date_changed) and not (body.reason or "").strip():
        raise HTTPException(status_code=400,
                            detail="A reason is required when changing an existing score or date")
    final_date = norm_date if norm_date is not None else (prev_date if not score_changed else None)
    if req_date and new_score is not None and not final_date:
        raise HTTPException(
            status_code=400,
            detail=f"Attendance date is required to record a score for {r.get('round_name')}")
    entry = {"score": new_score, "version": cv, "max_score": cur_max,
             "attendance_date": final_date,
             "updated_at": _now(), "updated_by": editor}
    await _db.ts_employees.update_one(
        {"_id": emp["_id"]}, {"$set": {f"scores.{rid}": entry, "updated_at": _now()}})
    await _db.ts_score_audit.insert_one({
        "employee_id": emp_id, "round_id": rid, "round_name": r.get("round_name"),
        "version": cv, "prev_score": prev_score, "new_score": new_score,
        "prev_max": prev_max, "new_max": cur_max,
        "prev_attendance_date": prev_date, "new_attendance_date": final_date,
        "editor": editor,
        "reason": (body.reason or "").strip(),
        "kind": "initial" if is_initial else "correction", "at": _now()})
    return {"success": True, "round_id": rid, "score": new_score,
            "max_score": cur_max, "version": cv, "attendance_date": final_date}


@ts_router.get("/employees/{emp_id}/score-history")
async def employee_score_history(emp_id: str, request: Request,
                                 round_id: Optional[str] = None):
    await _require_auth(request)
    q = {"employee_id": emp_id}
    if round_id:
        q["round_id"] = round_id
    rows = await _db.ts_score_audit.find(q).sort("at", -1).to_list(None)
    return {"history": [_strip_oid(r) for r in rows]}


@ts_router.get("/employees/{emp_id}")
async def get_employee_detail(emp_id: str, request: Request):
    await _require_auth(request)
    emp = await _db.ts_employees.find_one({"_id": _oid(emp_id)})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    rounds = {str(r["_id"]): r async for r in _db.ts_rounds.find({})}
    scores = emp.get("scores") or {}
    detail, total, pct_sum, pct_cnt = [], 0.0, 0.0, 0
    for rid, r in rounds.items():
        sc = scores.get(rid)
        active = r.get("status", "active") == "active"
        if not active and not sc:
            continue
        s = sc.get("score") if sc else None
        mx = (sc.get("max_score") if sc else None) or _round_current_max(r)
        detail.append({
            "round_id": rid, "round_name": r.get("round_name"),
            "status": r.get("status", "active"), "score": s, "max_score": mx,
            "version": sc.get("version") if sc else None,
            "require_attendance_date": _round_current_req_date(r),
            "attendance_date": sc.get("attendance_date") if sc else None,
            "percentage": round(s / mx * 100, 1) if (s is not None and mx) else None,
            "updated_at": sc.get("updated_at") if sc else None})
        if s is not None:
            total += s
            if mx:
                pct_sum += s / mx * 100
                pct_cnt += 1
    detail.sort(key=lambda e: (rounds[e["round_id"]].get("display_order", 10 ** 9),
                               (e["round_name"] or "").lower()))
    out = _strip_oid(dict(emp))
    out["custom_fields"] = emp.get("custom_fields") or {}
    out["round_scores_detail"] = detail
    out["analytics"] = {
        "total_recorded": round(total, 2),
        "avg_percentage": round(pct_sum / pct_cnt, 1) if pct_cnt else None,
        "recorded_rounds": pct_cnt}
    # iter180 — fair team comparison: recorded scores only, no ranking.
    team = emp.get("team")
    team_cmp = {"team": team, "team_avg_percentage": None,
                "team_size_with_scores": 0, "per_round": [],
                "basis": "Averages use recorded scores only; missing rounds are excluded."}
    if team:
        peers = await _db.ts_employees.find({"team": team}).to_list(None)
        peer_avgs, round_pct = [], {}
        for p in peers:
            ps = p.get("scores") or {}
            pcs = [ps[rid]["score"] / ps[rid]["max_score"] * 100
                   for rid in ps
                   if ps[rid].get("score") is not None and ps[rid].get("max_score")]
            if pcs:
                peer_avgs.append(sum(pcs) / len(pcs))
            for rid in ps:
                s = ps[rid]
                if s.get("score") is not None and s.get("max_score"):
                    round_pct.setdefault(rid, []).append(s["score"] / s["max_score"] * 100)
        team_cmp["team_size_with_scores"] = len(peer_avgs)
        if peer_avgs:
            team_cmp["team_avg_percentage"] = round(sum(peer_avgs) / len(peer_avgs), 1)
        for d in detail:
            if d["percentage"] is None:
                continue
            tp = round_pct.get(d["round_id"])
            team_cmp["per_round"].append({
                "round_id": d["round_id"], "round_name": d["round_name"],
                "employee_percentage": d["percentage"],
                "team_avg_percentage": round(sum(tp) / len(tp), 1) if tp else None})
    out["team_comparison"] = team_cmp
    return out


# ─────────────────────── Comparison ──────────────────────────────────────

@ts_router.get("/compare")
async def compare_employees(request: Request, employee_ids: str = Query(...)):
    await _require_auth(request)
    ids = [s.strip() for s in employee_ids.split(",") if s.strip()]
    oids = []
    for s in ids:
        try:
            oids.append(ObjectId(s))
        except Exception:  # noqa: BLE001
            continue
    if len(oids) < 2:
        raise HTTPException(status_code=400, detail="Select at least two employees")
    found = await _db.ts_employees.find({"_id": {"$in": oids}}).to_list(None)
    by_id = {str(e["_id"]): e for e in found}
    emps = [by_id[s] for s in ids if s in by_id]
    if len(emps) < 2:
        raise HTTPException(status_code=400, detail="Select at least two valid employees")
    rounds = {str(r["_id"]): r async for r in _db.ts_rounds.find({})}
    included = [rid for rid, r in rounds.items()
                if any((e.get("scores") or {}).get(rid, {}).get("score") is not None
                       for e in emps)]
    included.sort(key=lambda rid: (rounds[rid].get("display_order", 10 ** 9),
                                   (rounds[rid].get("round_name") or "").lower()))
    emp_out = []
    for e in emps:
        sc = e.get("scores") or {}
        recorded = [rid for rid in included if sc.get(rid, {}).get("score") is not None]
        total = sum(sc[rid]["score"] for rid in recorded)
        pcts = [sc[rid]["score"] / sc[rid]["max_score"] * 100
                for rid in recorded if sc[rid].get("max_score")]
        emp_out.append({
            "id": str(e["_id"]), "name": e.get("name"), "team": e.get("team"),
            "role": e.get("role"), "total_recorded": round(total, 2),
            "recorded_rounds": len(recorded),
            "avg_percentage": round(sum(pcts) / len(pcts), 1) if pcts else None,
            "recorded_round_ids": recorded})
    rounds_out = []
    for rid in included:
        r = rounds[rid]
        cells = []
        for e in emps:
            sc = (e.get("scores") or {}).get(rid)
            if sc and sc.get("score") is not None:
                s = sc["score"]
                mx = sc.get("max_score") or _round_current_max(r)
                cells.append({"employee_id": str(e["_id"]), "score": s, "max_score": mx,
                              "attendance_date": sc.get("attendance_date"),
                              "percentage": round(s / mx * 100, 1) if mx else None})
            else:
                cells.append({"employee_id": str(e["_id"]), "score": None,
                              "max_score": None, "attendance_date": None,
                              "percentage": None})
        rounds_out.append({"round_id": rid, "round_name": r.get("round_name"),
                           "status": r.get("status", "active"),
                           "require_attendance_date": _round_current_req_date(r),
                           "archived": r.get("status") == "archived", "cells": cells})
    recorded_sets = [frozenset(eo["recorded_round_ids"]) for eo in emp_out]
    comparable = len(set(recorded_sets)) == 1 and len(recorded_sets[0]) > 0
    ranking = None
    if comparable:
        ranking = [{"id": eo["id"], "name": eo["name"],
                    "avg_percentage": eo["avg_percentage"],
                    "total_recorded": eo["total_recorded"]}
                   for eo in sorted(emp_out, key=lambda x: x["avg_percentage"] or 0,
                                    reverse=True)]
    return {"employees": emp_out, "rounds": rounds_out,
            "comparable": comparable, "ranking": ranking}


# ─────────────────────── Config history ──────────────────────────────────

@ts_router.get("/config-history")
async def config_history(request: Request, entity: Optional[str] = None,
                         entity_id: Optional[str] = None):
    await _require_auth(request)
    q = {}
    if entity:
        q["entity"] = entity
    if entity_id:
        q["entity_id"] = entity_id
    rows = await _db.ts_config_history.find(q).sort("at", -1).limit(500).to_list(None)
    return {"history": [_strip_oid(r) for r in rows]}


# ─────────────────────── Dev-only synthetic sample data ──────────────────

def _assert_dev_db():
    name = getattr(_db, "name", None)
    if name != "hiring_ai_testing":
        raise HTTPException(
            status_code=403,
            detail=f"Sample data is only allowed in the development database "
                   f"(connected: {name})")


async def _clear_sample():
    await _db.ts_field_defs.delete_many({"sample": True})
    await _db.ts_rounds.delete_many({"sample": True})
    await _db.ts_employees.delete_many({"sample": True})


@ts_router.post("/dev/clear-sample")
async def clear_sample(request: Request):
    await _require_auth(request)
    _assert_dev_db()
    await _clear_sample()
    return {"success": True}


@ts_router.post("/dev/seed-sample")
async def seed_sample(request: Request):
    editor = await _require_auth(request)
    _assert_dev_db()
    import random
    await _clear_sample()
    now = _now()
    fields = [("Source", "dropdown", False, ["Referral", "Campus", "Job Portal", "LinkedIn"]),
              ("Experience (Years)", "number", False, None),
              ("Skills", "multiselect", False, ["Python", "ML", "NLP", "React", "SQL"]),
              ("CGPA", "number", False, None),
              ("Full-time Eligible", "yesno", False, None),
              ("LinkedIn Verified", "checkbox", False, None)]
    field_ids = {}
    for i, (label, t, req, opts) in enumerate(fields):
        fid = await _unique_field_id(_slugify(label))
        await _db.ts_field_defs.insert_one({
            "field_id": fid, "label": label, "type": t, "required": req,
            "status": "active", "display_order": i,
            "options": _norm_options(opts) if opts else [],
            "created_at": now, "updated_at": now, "sample": True})
        field_ids[label] = fid
    rdefs = [("R1 - Aptitude", 10), ("R2 - Coding", 20), ("R3 - ML", 30),
             ("R4 - Interview", 40), ("R5 - Culture Fit", 20)]
    round_ids = {}
    for i, (rn, mx) in enumerate(rdefs):
        res = await _db.ts_rounds.insert_one({
            "round_name": rn, "description": "", "total_score": mx,
            "status": "active", "display_order": i, "current_version": 1,
            "versions": [{"version": 1, "max_score": mx, "created_at": now}],
            "created_at": now, "updated_at": now, "sample": True})
        round_ids[rn] = str(res.inserted_id)
    teams = ["Research Unit", "Business Team", "Data Team"]
    roles = ["AI Research Engineer", "Business Development", "Data Analyst"]
    names = ["Adari Rama Sukanya", "Adhitya Charan", "Vedang Urade", "Mannan Pathak",
             "Adwaid Suresh", "Ajay Arivalagan", "Sabari R", "Dhanush",
             "Aaron Sonnie", "Umesh Gana"]
    for idx, nm in enumerate(names):
        cf = {field_ids["Experience (Years)"]: round(random.uniform(0, 6), 1),
              field_ids["Source"]: random.choice(["Referral", "Campus", "Job Portal", "LinkedIn"]),
              field_ids["Skills"]: random.sample(["Python", "ML", "NLP", "React", "SQL"], 2),
              field_ids["CGPA"]: round(random.uniform(6.5, 9.5), 2),
              field_ids["Full-time Eligible"]: random.choice(["yes", "no"]),
              field_ids["LinkedIn Verified"]: bool(random.getrandbits(1))}
        chosen = random.sample(rdefs, k=random.choice([3, 4, 4, 5]))
        emp_scores = {}
        for rn, mx in chosen:
            emp_scores[round_ids[rn]] = {
                "score": float(random.randint(int(mx * 0.4), mx)), "version": 1,
                "max_score": float(mx), "updated_at": now, "updated_by": editor}
        await _db.ts_employees.insert_one({
            "name": nm, "email": f"{_slugify(nm)}@blubridge.dev",
            "role": roles[idx % 3], "team": teams[idx % 3],
            "employee_status": "active", "joining_date": "2026-07-01",
            "college": "Sample University", "nirf_rank": str(random.randint(1, 50)),
            "degree": "B.Tech", "passing_year": "2026", "linkedin_id": "",
            "round_scores": {}, "custom_fields": cf, "scores": emp_scores,
            "created_at": now, "updated_at": now,
            "sample": True, "sample_tag": SAMPLE_TAG})
    return {"success": True, "fields": len(fields), "rounds": len(rdefs),
            "employees": len(names)}


# ─────────────────────── Attach ──────────────────────────────────────────

def attach(app, db, require_auth):
    """Called once from server.startup_event. Wires the router and the
    db/auth handles into this module without creating import cycles."""
    global _db, _require_auth
    _db = db
    _require_auth = require_auth
    app.include_router(ts_router)

    async def _ensure_ts_indexes():
        try:
            await db.ts_field_defs.create_index("field_id", unique=True)
            await db.ts_field_defs.create_index("status")
            await db.ts_rounds.create_index("display_order")
            await db.ts_rounds.create_index("status")
            await db.ts_score_audit.create_index(
                [("employee_id", 1), ("round_id", 1), ("at", -1)])
            await db.ts_config_history.create_index(
                [("entity", 1), ("entity_id", 1), ("at", -1)])
        except Exception as e:  # noqa: BLE001
            _logger.warning("ts index ensure failed: %s", e)
    app.add_event_handler("startup", _ensure_ts_indexes)
    _logger.info("Team Score module attached at /api/team-score")
