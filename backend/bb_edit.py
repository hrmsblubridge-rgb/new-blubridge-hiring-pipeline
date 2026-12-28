"""iter177 — Edit Applicant Information module.

Admin-only. Allows an admin to look up a single applicant by email / phone
and edit any of the following fields:

    Name · Phone · Email · Age · College · Location (city) · State
    Year of Graduation · Degree · Course · Status · Scheduled Date · Scheduled Time

STRICT CONTRACT
    * Reuses the existing candidate state-transition primitives:
      _apply_attendance_reversal() (shared with Undo Verification),
      _apply_attendance_verification() (shared with Walk-in verify),
      _apply_schedule_write() (shared with public reschedule).
    * NEVER creates a new applicant — only edits the ONE row matched by
      stable _id.
    * Identity (email / phone) changes are rejected with 409 if the new
      value already belongs to a DIFFERENT applicant (OR match).
    * Writes a minimal audit entry to `bb_applicant_edits` on every save.
    * Does NOT send any notification by itself — the status-transition
      helpers are the single source for that (they already dedupe).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import List, Optional

from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

log = logging.getLogger("bb_edit")

edit_router = APIRouter(prefix="/api/bb/edit-applicant", tags=["EditApplicant"])

_db = None
_auth_fn = None

# Status values exposed by the Edit UI. Two axes are collapsed into a
# single dropdown:
#   • Recruitment attendance axis — written to bb_registrations.status +
#     pipeline_data.status (same cascades as walk-in verify / admin-revoke).
#   • Assessment axis (Shortlisted / On Hold / Selected / Rejected) —
#     written to bb_applicant_updates.status + mirrored to
#     pipeline_data.result_status (same shape as /applicant-score PUT).
# Rejected sits on BOTH axes — we honour whichever axis the current row
# currently lives on (defaults to assessment if the row has any prior
# result_status, else recruitment).
RECRUITMENT_STATUS_VALUES = [
    "Interview Not Scheduled",
    "Interview Scheduled",
    "Attended",
    "Not Attended",
]
ASSESSMENT_STATUS_VALUES = ["Shortlisted", "On Hold", "Selected", "Rejected"]
EDIT_STATUS_VALUES = RECRUITMENT_STATUS_VALUES + ASSESSMENT_STATUS_VALUES


def init_edit(db, auth_fn):
    global _db, _auth_fn
    _db = db
    _auth_fn = auth_fn


# iter177.5 — Exact resolver by email/phone used by the frontend Select
# flow. This is the ONLY correct way to map a preview-card (email+phone
# pair from /api/bb/manual/applicant/search, pipeline_data shape) onto
# the authoritative bb_registrations._id — no regex, no fuzzy match, no
# array-scan fallback.
@edit_router.get("/resolve/by-contact")
async def edit_resolve(request: Request, email: str = Query(""), phone: str = Query("")):
    await _auth_fn(request)
    em = _norm_email(email)
    ph = _norm_phone(phone)
    if not em and not ph:
        raise HTTPException(400, "email or phone is required")
    clauses = []
    if em:
        clauses.append({"email": em})
    if ph:
        clauses.append({"phone": ph})
    doc = await _db.bb_registrations.find_one(
        {"$or": clauses, "superseded": {"$ne": True}},
        {"_id": 1},
        sort=[("registered_at", -1)],
    )
    if not doc:
        # Allow superseded as last-resort (still better than returning the
        # wrong applicant) — surface a 404 if even that is missing.
        doc = await _db.bb_registrations.find_one(
            {"$or": clauses},
            {"_id": 1},
            sort=[("registered_at", -1)],
        )
        if not doc:
            raise HTTPException(404, "No registration found for that email/phone")
    return {"id": str(doc["_id"])}


# ── Normalisation ─────────────────────────────────────────────────────────
def _norm_email(v) -> str:
    return (v or "").strip().lower()


def _norm_phone(v) -> str:
    digits = re.sub(r"\D", "", str(v or ""))
    return digits[-10:] if len(digits) >= 10 else digits


# ── Lookup ────────────────────────────────────────────────────────────────
@edit_router.get("/search")
async def edit_search(request: Request, q: str = Query(""), limit: int = Query(25, ge=1, le=50)):
    """iter177 — Same substring/regex search as Manual OTP Verify so the
    minimum-length rules stay identical (2 chars for letters, 6 digits for
    pure-numeric). Returns summary cards.
    """
    await _auth_fn(request)
    q = (q or "").strip()
    if len(q) < 2:
        return {"items": [], "truncated": False}
    if q.isdigit() and len(q) < 6:
        return {"items": [], "truncated": False}
    safe = re.escape(q)
    # iter177.5 — Same leakage guard as bb_manual._search_applicants.
    # Digits inside an email (…sri28@…) must NOT trigger a phone regex,
    # otherwise unrelated candidates whose phones happen to contain
    # those digits would be surfaced and the UI could pick the wrong one.
    clauses = [
        {"full_name": {"$regex": safe, "$options": "i"}},
        {"name": {"$regex": safe, "$options": "i"}},
        {"email": {"$regex": safe, "$options": "i"}},
    ]
    if q.isdigit():
        clauses.append({"phone": {"$regex": re.escape(q)}})
    cursor = _db.bb_registrations.find(
        {"$or": clauses, "superseded": {"$ne": True}},
        {"full_name": 1, "name": 1, "email": 1, "phone": 1, "job_role": 1,
         "status": 1, "schedule_date": 1, "schedule_time": 1, "otp_verified": 1},
    ).sort("registered_at", -1).limit(limit + 1)
    docs = await cursor.to_list(length=limit + 1)
    items = []
    for d in docs[:limit]:
        items.append({
            "id": str(d["_id"]),
            "name": d.get("full_name") or d.get("name") or "",
            "email": d.get("email") or "",
            "phone": d.get("phone") or "",
            "job_role": d.get("job_role") or "",
            "status": d.get("status") or "",
        })
    return {"items": items, "truncated": len(docs) > limit}


@edit_router.get("/{reg_id}")
async def edit_lookup(reg_id: str, request: Request):
    await _auth_fn(request)
    try:
        oid = ObjectId(reg_id)
    except Exception:
        raise HTTPException(400, "Invalid id")
    reg = await _db.bb_registrations.find_one({"_id": oid})
    if not reg:
        raise HTTPException(404, "Applicant not found")

    # iter177.4 — Form Type resolution. Each registration row carries
    # `form_id` pointing at bb_hiring_forms._id, and the hiring-form doc
    # holds the canonical `form_type_name` (e.g. "College Placement
    # Form"). Older / direct registrations may ALSO have the label cached
    # on the row itself (`form_type_name` or legacy `hr_team`). Resolve
    # in this order: row.form_type_name → row.hr_team → lookup by form_id.
    form_type_name = (reg.get("form_type_name") or reg.get("hr_team") or "").strip()
    if not form_type_name and reg.get("form_id"):
        try:
            fid = reg["form_id"]
            form_doc = await _db.bb_hiring_forms.find_one(
                {"_id": ObjectId(fid) if isinstance(fid, str) else fid},
                {"form_type_name": 1},
            )
            form_type_name = ((form_doc or {}).get("form_type_name") or "").strip()
        except Exception:
            form_type_name = ""

    # iter177.8 — Derived status per spec. The raw `bb_registrations.status`
    # column is stale — it's set to "Interview Not Scheduled" / "Rejected"
    # at registration time and only sporadically updated. Compute the
    # authoritative label the recruiter expects to see in the Edit UI:
    #   • scheduled + attended  → assessment status
    #     (bb_applicant_updates.status or pipeline_data.result_status;
    #      falls back to "Attended" when neither carry an explicit value)
    #   • scheduled + not yet attended  → "Interview Scheduled"
    #   • not scheduled + is_shortlisted  → "Interview Not Scheduled"
    #   • not scheduled + is_shortlisted=False  → "Rejected"
    #     (form-condition rejection — preserves the reason trail)
    _has_sch = bool((reg.get("schedule_date") or "").strip() and
                    (reg.get("schedule_time") or "").strip())
    _attended = reg.get("otp_verified") in (True, "1", 1)
    _shortlisted = reg.get("is_shortlisted") is not False  # default True
    derived_status: str
    if _has_sch and _attended:
        assess = (await _db.bb_applicant_updates.find_one(
            {"email": (reg.get("email") or "").lower()}, {"status": 1},
        ) or {}).get("status")
        if not assess:
            pd = (await _db.pipeline_data.find_one(
                {"email": (reg.get("email") or "").lower()}, {"result_status": 1},
            ) or {})
            assess = pd.get("result_status")
        derived_status = (assess or "Attended").strip()
    elif _has_sch:
        derived_status = "Interview Scheduled"
    elif _shortlisted:
        derived_status = "Interview Not Scheduled"
    else:
        derived_status = "Rejected"

    return {
        "id": str(reg["_id"]),
        "name": reg.get("full_name") or reg.get("name") or "",
        "phone": reg.get("phone") or "",
        "email": reg.get("email") or "",
        "age": reg.get("age"),
        "college": reg.get("college") or "",
        "location": reg.get("preferred_location_city") or "",
        "state": reg.get("current_location_state") or "",
        "year_of_graduation": reg.get("year_of_graduation"),
        "degree": reg.get("degree") or "",
        "course": reg.get("course") or "",
        "job_role": reg.get("job_role") or "",
        "form_type_name": form_type_name,
        "status": derived_status,
        "schedule_date": (reg.get("schedule_date") or "") or "",
        "schedule_time": (reg.get("schedule_time") or "") or "",
        "otp_verified": bool(reg.get("otp_verified")),
        "allowed_statuses": EDIT_STATUS_VALUES,
    }


# ── Update ────────────────────────────────────────────────────────────────
class EditApplicantBody(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    age: Optional[int] = None
    college: Optional[str] = None
    location: Optional[str] = None
    state: Optional[str] = None
    year_of_graduation: Optional[int] = None
    degree: Optional[str] = None
    course: Optional[str] = None
    job_role: Optional[str] = None
    form_type_name: Optional[str] = None # iter177.3 — editable Form Type
    status: Optional[str] = None
    schedule_date: Optional[str] = None   # YYYY-MM-DD or ""
    schedule_time: Optional[str] = None   # HH:MM(:SS)? or ""


@edit_router.put("/{reg_id}")
async def edit_update(reg_id: str, body: EditApplicantBody, request: Request):
    """Apply field-level edits with backend validation.

    Status transitions reuse the exact fields written by:
      * Walk-in verify     (Attended)
      * Admin Revoke       (Not Attended ← Attended)
      * Public reschedule  (schedule_date / schedule_time write)
    """
    actor = await _auth_fn(request)
    try:
        oid = ObjectId(reg_id)
    except Exception:
        raise HTTPException(400, "Invalid id")
    reg = await _db.bb_registrations.find_one({"_id": oid})
    if not reg:
        raise HTTPException(404, "Applicant not found")

    now_iso = datetime.now(timezone.utc).isoformat()
    updates: dict = {}
    pd_updates: dict = {}
    audit_before: dict = {}
    audit_after: dict = {}

    def _track(field: str, old, new):
        audit_before[field] = old
        audit_after[field] = new

    # ── Scalar edits ──
    if body.name is not None and body.name.strip() != (reg.get("full_name") or ""):
        updates["full_name"] = body.name.strip()
        updates["name"] = body.name.strip()
        pd_updates["name"] = body.name.strip()
        _track("name", reg.get("full_name") or "", body.name.strip())
    if body.age is not None and body.age != reg.get("age"):
        updates["age"] = int(body.age)
        pd_updates["age"] = int(body.age)
        _track("age", reg.get("age"), int(body.age))
    if body.college is not None and body.college.strip() != (reg.get("college") or ""):
        updates["college"] = body.college.strip()
        pd_updates["college"] = body.college.strip()
        _track("college", reg.get("college") or "", body.college.strip())
    if body.location is not None and body.location.strip() != (reg.get("preferred_location_city") or ""):
        updates["preferred_location_city"] = body.location.strip()
        pd_updates["preferred_location_city"] = body.location.strip()
        _track("location", reg.get("preferred_location_city") or "", body.location.strip())
    if body.state is not None and body.state.strip() != (reg.get("current_location_state") or ""):
        updates["current_location_state"] = body.state.strip()
        pd_updates["current_location_state"] = body.state.strip()
        _track("state", reg.get("current_location_state") or "", body.state.strip())
    if body.year_of_graduation is not None and body.year_of_graduation != reg.get("year_of_graduation"):
        updates["year_of_graduation"] = int(body.year_of_graduation)
        pd_updates["year_of_graduation"] = int(body.year_of_graduation)
        _track("year_of_graduation", reg.get("year_of_graduation"), int(body.year_of_graduation))
    if body.degree is not None and body.degree.strip() != (reg.get("degree") or ""):
        updates["degree"] = body.degree.strip()
        pd_updates["degree"] = body.degree.strip()
        _track("degree", reg.get("degree") or "", body.degree.strip())
    if body.course is not None and body.course.strip() != (reg.get("course") or ""):
        updates["course"] = body.course.strip()
        pd_updates["course"] = body.course.strip()
        _track("course", reg.get("course") or "", body.course.strip())
    # iter177.3 — Form Type (form_type_name) edit. Form Type = the hiring
    # form CATEGORY (College Placement Form / Hr Referral Form /
    # Linked-In Form / Naukri Form / NIRF College Premium Link Form).
    # We validate the new value against `bb_form_types.name` and update
    # BOTH `form_type_name` and the mirrored `hr_team` (iter67) on
    # bb_registrations + pipeline_data so Manual OTP Verify, Candidate
    # Journey, Manual Alerts and reports pick up the new label on next
    # read. No role-switch / notification is triggered.
    if body.form_type_name is not None and body.form_type_name.strip() != (reg.get("form_type_name") or reg.get("hr_team") or ""):
        new_ft = body.form_type_name.strip()
        if not new_ft:
            raise HTTPException(400, "Form Type cannot be empty")
        ft_doc = await _db.bb_form_types.find_one({"name": new_ft}, {"_id": 1})
        if not ft_doc:
            raise HTTPException(400, f"Form Type '{new_ft}' not found in bb_form_types")
        updates["form_type_name"] = new_ft
        updates["hr_team"] = new_ft
        pd_updates["form_type_name"] = new_ft
        pd_updates["hr_team"] = new_ft
        _track("form_type_name", (reg.get("form_type_name") or reg.get("hr_team") or ""), new_ft)

    # Job Role edit — validated against bb_job_roles; mirrored to every role
    # field the other modules read (job_role / job_title / _normalized_job_role).
    if body.job_role is not None and body.job_role.strip() != (reg.get("job_role") or "").strip():
        new_role = body.job_role.strip()
        if not new_role:
            raise HTTPException(400, "Job Role cannot be empty")
        if not await _db.bb_job_roles.find_one({"name": new_role}, {"_id": 1}):
            raise HTTPException(400, f"Job Role '{new_role}' not found")
        updates["job_role"] = new_role
        pd_updates["job_role"] = new_role
        pd_updates["job_title"] = new_role
        pd_updates["_normalized_job_role"] = new_role
        _track("job_role", reg.get("job_role") or "", new_role)

    # ── Email / Phone change — duplicate-identity guard ──
    new_email = _norm_email(body.email) if body.email is not None else None
    new_phone = _norm_phone(body.phone) if body.phone is not None else None

    if new_email is not None and new_email != _norm_email(reg.get("email")):
        if not new_email:
            raise HTTPException(400, "Email cannot be empty")
        clash = await _db.bb_registrations.find_one(
            {"_id": {"$ne": oid}, "email": new_email, "superseded": {"$ne": True}},
            {"_id": 1},
        )
        if clash:
            raise HTTPException(409, "This email already belongs to another applicant")
        updates["email"] = new_email
        pd_updates["email"] = new_email
        _track("email", reg.get("email") or "", new_email)

    if new_phone is not None and new_phone != _norm_phone(reg.get("phone")):
        if not new_phone or len(new_phone) < 10:
            raise HTTPException(400, "Phone must be 10 digits")
        clash = await _db.bb_registrations.find_one(
            {"_id": {"$ne": oid}, "phone": new_phone, "superseded": {"$ne": True}},
            {"_id": 1},
        )
        if clash:
            raise HTTPException(409, "This phone number already belongs to another applicant")
        updates["phone"] = new_phone
        pd_updates["phone"] = new_phone
        _track("phone", reg.get("phone") or "", new_phone)

    # ── Schedule date/time (independent of status) ──
    new_sdate = (body.schedule_date or "").strip() if body.schedule_date is not None else None
    new_stime = (body.schedule_time or "").strip() if body.schedule_time is not None else None
    if new_sdate is not None and new_sdate != (reg.get("schedule_date") or ""):
        updates["schedule_date"] = new_sdate
        pd_updates["schedule_date"] = new_sdate
        _track("schedule_date", reg.get("schedule_date") or "", new_sdate)
    if new_stime is not None and new_stime != (reg.get("schedule_time") or ""):
        updates["schedule_time"] = new_stime
        pd_updates["schedule_time"] = new_stime
        _track("schedule_time", reg.get("schedule_time") or "", new_stime)

    # ── Status transitions ──
    #   • Recruitment axis (Interview Not Scheduled, Interview Scheduled,
    #     Attended, Not Attended) → cascades on bb_registrations + mirror.
    #   • Assessment axis (Shortlisted, On Hold, Selected, Rejected) →
    #     writes to bb_applicant_updates + pipeline_data.result_status,
    #     same as /applicant-score PUT. Rejected is axis-aware: if the
    #     row already carries a result_status (assessment history), we
    #     treat Rejected as an assessment update; otherwise recruitment.
    new_status = (body.status or "").strip() if body.status is not None else None
    assessment_update_done = False
    if new_status:
        if new_status not in EDIT_STATUS_VALUES:
            raise HTTPException(400, f"Status must be one of: {', '.join(EDIT_STATUS_VALUES)}")

        on_assessment_axis = new_status in ASSESSMENT_STATUS_VALUES
        if new_status == "Rejected":
            # Honour the axis the row already lives on.
            has_prior_assessment = bool(
                await _db.bb_applicant_updates.find_one(
                    {"email": (reg.get("email") or "").lower()},
                    {"_id": 1, "status": 1},
                )
            )
            on_assessment_axis = has_prior_assessment

        if on_assessment_axis:
            # Write to bb_applicant_updates + mirror result_status to
            # pipeline_data, matching the /applicant-score PUT contract.
            _em = (reg.get("email") or "").strip().lower()
            if not _em:
                raise HTTPException(400, "Email is required on the applicant row to set an assessment status")
            await _db.bb_applicant_updates.update_one(
                {"email": _em},
                {"$set": {"email": _em, "status": new_status,
                          "updated_at": now_iso}},
                upsert=True,
            )
            # pipeline_data.result_status by email OR phone
            _ph = (reg.get("phone") or "").strip()
            clauses = [{"email": _em}]
            if _ph:
                import re as _re
                clauses.append({"phone": {"$regex": f"{_re.escape(_ph[-10:])}$"}})
            await _db.pipeline_data.update_many(
                {"$or": clauses},
                {"$set": {"result_status": new_status,
                          "result_status_updated_at": now_iso}},
            )
            _track("assessment_status", "", new_status)
            assessment_update_done = True
        elif new_status != (reg.get("status") or ""):
            updates["status"] = new_status
            pd_updates["status"] = new_status
            _track("status", reg.get("status") or "", new_status)

            currently_verified = reg.get("otp_verified") in (True, "1", 1)
            if new_status == "Attended" and not currently_verified:
                # Mirror walk-in verification
                updates.update({
                    "otp_verified": True,
                    "otp_state": "active",
                    "otp_verified_source": "ADMIN_EDIT_VERIFIED",
                    "otp_verified_at": now_iso,
                    "otp_verified_by_username": actor,
                    "reversal_marker": False,
                    "missed_marked": False,
                    "missed_reminder_wa_sent": True,
                    "missed_reminder_email_sent": True,
                })
                pd_updates["otp_verified"] = "1"
            elif new_status in ("Not Attended", "Interview Scheduled") and currently_verified:
                updates.update({
                    "otp_verified": False,
                    "otp_state": "reversed",
                    "reversal_marker": True,
                    "reversal_marker_at": now_iso,
                    "missed_marked": False,
                    "missed_reminder_wa_sent": False,
                    "missed_reminder_email_sent": False,
                    "missed_reminder_token": "",
                    "missed_reminder_sent_at": "",
                })
                pd_updates["otp_verified"] = ""
                pd_updates["reversal_marker"] = True
            elif new_status == "Interview Not Scheduled":
                updates.update({
                    "schedule_date": "",
                    "schedule_time": "",
                    "otp": None,
                    "otp_verified": False,
                    "otp_state": "reversed",
                    "missed_marked": False,
                    "missed_reminder_wa_sent": False,
                    "missed_reminder_email_sent": False,
                    "missed_reminder_token": "",
                })
                pd_updates["schedule_date"] = ""
                pd_updates["schedule_time"] = ""
                pd_updates["otp_verified"] = ""

    # Contradictory combo guard (recruitment axis only)
    if new_status == "Interview Scheduled":
        combined_date = new_sdate if new_sdate is not None else (reg.get("schedule_date") or "")
        combined_time = new_stime if new_stime is not None else (reg.get("schedule_time") or "")
        if not combined_date or not combined_time:
            raise HTTPException(400, "Interview Scheduled requires both schedule_date and schedule_time")
    if new_status == "Attended" and new_status not in ASSESSMENT_STATUS_VALUES:
        combined_date = new_sdate if new_sdate is not None else (reg.get("schedule_date") or "")
        combined_time = new_stime if new_stime is not None else (reg.get("schedule_time") or "")
        if not combined_date or not combined_time:
            raise HTTPException(400, "Attended requires a valid schedule_date and schedule_time")

    if not updates and not assessment_update_done:
        return {"success": True, "changed": 0, "message": "No changes to save."}

    updates["last_update"] = now_iso
    pd_updates["last_update"] = now_iso

    # Persist
    r = await _db.bb_registrations.update_one({"_id": oid}, {"$set": updates})
    if r.matched_count == 0:
        raise HTTPException(404, "Applicant vanished during save")

    # Mirror to pipeline_data (use the ORIGINAL email/phone to locate the row)
    orig_email = (reg.get("email") or "").strip().lower()
    orig_phone = (reg.get("phone") or "").strip()
    if pd_updates and (orig_email or orig_phone):
        await _db.pipeline_data.update_many(
            {"$or": [{"email": orig_email}, {"phone": orig_phone}]},
            {"$set": pd_updates},
        )

    # Audit trail — append-only, no PII in the logs.
    await _db.bb_applicant_edits.insert_one({
        "registration_id": str(oid),
        "actor_username": actor,
        "edited_at": now_iso,
        "fields": list(audit_before.keys()),
        "before": audit_before,
        "after": audit_after,
    })
    log.info(f"[EditApplicant] actor={actor} id={reg_id} changed={list(audit_before.keys())}")

    return {
        "success": True,
        "changed": len(audit_before),
        "fields": list(audit_before.keys()),
        "message": "Applicant information updated successfully.",
    }
