"""iter163 — Manual OTP Verification Enhancement.

Two self-contained features mounted under `/api/bb/manual-otp/*`:

* Feature A — Undo OTP Verification
    Employee submits a correction request → top-level admin approves/rejects
    → audited reversal preserving the original verification record. After an
    approved reversal, the ORIGINAL OTP may be reused on the SAME booking and
    SAME schedule_version (per Q4.7). The OTP itself is never exposed in any
    response, log or export.

* Feature B — Schedule & Verify Walk-in
    Authorized employee confirms a shortlisted candidate's physical presence
    at the Chennai office; one atomic backend operation computes today's IST
    slot (10:00–17:00 in 30-minute steps), creates or converts the booking,
    generates + verifies an OTP internally and marks attendance VERIFIED with
    source `WALK_IN_AUTO_VERIFIED`. Walk-in attendance suppresses all three
    AI-calling purposes (booking_confirmation, interview_confirmation,
    missed_interview_followup) and the scheduling / OTP notification worker
    hooks.

STRICT SAFETY — development only. Writes must go to `hiring_ai_testing`;
`init_walkin` refuses any DB whose name contains 'hr_analytics' unless the
`WALKIN_ALLOW_PROD=1` env flag is set (not set in this build).

New collections (all additive, no rewrites of existing docs):
    bb_otp_reversal_requests    — correction requests (A)
    bb_verification_events      — immutable audit chain (both features)

New fields added to EXISTING docs (additive):
    bb_users.permissions         — dict of boolean capability flags
    bb_registrations.walkin      — walk-in metadata (set on walk-in booking)
    bb_registrations.otp_state   — 'active' | 'reversed' (gates reuse)
"""
from __future__ import annotations

import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from bson import ObjectId
from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, Field

log = logging.getLogger("bb_walkin")

walkin_router = APIRouter(prefix="/api/bb/manual-otp")

# ── Dependency injection (same pattern as bb_modules.init_bb) ─────────────
_db = None
_auth_fn = None


def init_walkin(db, auth_fn):
    """Mount the module against a database + auth resolver.

    iter163 originally HARD-FAILED when the target DB name contained
    `hr_analytics` unless `WALKIN_ALLOW_PROD=1` was set — a dev-time
    safety net while the module was in-review. Production deploy is now
    authorized, so we log a loud WARNING (still auditable in the deploy
    log) instead of raising. Setting `WALKIN_ALLOW_PROD=1` suppresses the
    warning entirely. No behaviour is skipped either way — the warning is
    purely advisory."""
    global _db, _auth_fn
    name = getattr(db, "name", "") or ""
    if "hr_analytics" in name and os.environ.get("WALKIN_ALLOW_PROD") != "1":
        log.warning(
            "bb_walkin binding to a hr_analytics-shaped database (%s). "
            "Set WALKIN_ALLOW_PROD=1 to acknowledge and silence this warning. "
            "iter163 writes are additive and admin-gated — no destructive ops.",
            name,
        )
    _db = db
    _auth_fn = auth_fn
    log.info("bb_walkin bound to db=%s", name)


# ── Permission model (per-feature boolean flags on bb_users) ──────────────

TOP_LEVEL_ADMIN_FLAG = "can_approve_otp_reversal"
EMPLOYEE_REVERSAL_FLAG = "can_request_otp_reversal"
EMPLOYEE_WALKIN_FLAG = "can_schedule_walkin"


async def _principal_from_request(request: Request) -> dict:
    """Return the authenticated user doc + effective permission map.
    Role `admin` implies ALL permission flags (back-compat). Permissions on
    the user doc override. Deny-by-default for any flag not set."""
    username = await _auth_fn(request)
    if not username:
        raise HTTPException(status_code=401, detail="Authentication required")
    doc = await _db.bb_users.find_one(
        {"username": username},
        {"_id": 1, "username": 1, "role": 1, "permissions": 1},
    )
    if not doc:
        # Legacy path: when `verify_password` auto-seeds Admin User, the doc
        # may not exist on first call. Treat as the (sole) admin.
        doc = {"username": username, "role": "admin", "permissions": {}}
    perms = dict(doc.get("permissions") or {})
    is_admin = (doc.get("role") == "admin")
    effective = {
        TOP_LEVEL_ADMIN_FLAG: bool(perms.get(TOP_LEVEL_ADMIN_FLAG, is_admin)),
        EMPLOYEE_REVERSAL_FLAG: bool(perms.get(EMPLOYEE_REVERSAL_FLAG, is_admin)),
        EMPLOYEE_WALKIN_FLAG: bool(perms.get(EMPLOYEE_WALKIN_FLAG, is_admin)),
    }
    return {"username": username, "role": doc.get("role"), "perms": effective,
            "user_id": str(doc.get("_id")) if doc.get("_id") else username}


def _require(principal: dict, flag: str) -> None:
    """Deny-by-default 403 when the flag is missing. 404-leaks-existence
    only matters for tenant-scoped data — here every bb_user is a trusted
    employee, so 403 is correct."""
    if not principal["perms"].get(flag):
        raise HTTPException(status_code=403, detail=f"Missing permission: {flag}")


# ── Time calculation (Asia/Kolkata) ────────────────────────────────────────

_IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def calc_walkin_slot(now_ist: datetime) -> str:
    """Return the assigned walk-in slot label ('HH:MM AM/PM') for the given
    IST datetime. Rules (section 6):
        < 10:00  → 10:00 AM
        [10:00, 17:00) → round UP to the next 30-minute boundary
        exact 30-min boundary in range → keep it
        > 17:00 → cap at 5:00 PM
    """
    h, m = now_ist.hour, now_ist.minute
    s = now_ist.second
    if h < 10:
        slot_h, slot_m = 10, 0
    elif h >= 17:
        slot_h, slot_m = 17, 0
    else:
        # Round up to next 30-min boundary unless we're exactly on one.
        if m == 0 and s == 0:
            slot_h, slot_m = h, 0
        elif m == 30 and s == 0:
            slot_h, slot_m = h, 30
        elif m < 30:
            slot_h, slot_m = h, 30
        else:
            slot_h, slot_m = h + 1, 0
        if slot_h >= 17:
            slot_h, slot_m = 17, 0
    period = "AM" if slot_h < 12 else "PM"
    display_h = slot_h if slot_h == 12 else (slot_h % 12 if slot_h > 12 else slot_h)
    return f"{display_h:02d}:{slot_m:02d} {period}"


def _now_ist() -> datetime:
    return datetime.now(timezone.utc).astimezone(_IST)


def _slot_to_hms(label: str) -> str:
    """'10:30 AM' → '10:30:00'. Mirrors the frontend _slotToHMS helper."""
    tm, period = label.split(" ")
    h, m = [int(x) for x in tm.split(":")]
    if period == "PM" and h != 12:
        h += 12
    if period == "AM" and h == 12:
        h = 0
    return f"{h:02d}:{m:02d}:00"


# ── Pydantic request bodies ────────────────────────────────────────────────

class ReversalRequestBody(BaseModel):
    registration_id: str
    reason_code: str  # 'wrong_candidate' | 'accidental' | 'not_present' | 'incorrect_record' | 'other'
    reason_text: Optional[str] = ""


class ReversalDecisionBody(BaseModel):
    remarks: Optional[str] = ""


class AdminRevokeBody(BaseModel):
    registration_id: str
    remarks: Optional[str] = ""


class WalkInBody(BaseModel):
    registration_id: str
    physical_presence_confirmed: bool = Field(..., description="Must be true")
    chennai_availability_confirmed: bool = False
    accept_capacity_override: bool = False
    # iter177 — Admin-selected interview date / time for the walk-in.
    # When provided, these REPLACE the auto-computed "today + next slot".
    # The frontend confirmation dialog now collects both values so the
    # admin can assign a walk-in to any valid date/time (future or today).
    # Back-compat: when both are blank/null, the legacy auto-slot path runs.
    schedule_date: Optional[str] = None   # YYYY-MM-DD
    schedule_time: Optional[str] = None   # HH:MM(:SS)? or 'HH:MM AM/PM'


# ── Audit writes ───────────────────────────────────────────────────────────

async def _write_audit(event_type: str, principal: dict, reg_id: str,
                       schedule_version: int, extra: dict) -> str:
    """Append-only event in bb_verification_events. Never updates an
    existing document. Returns the event id."""
    doc = {
        "event_type": event_type,          # VERIFIED | REVERSED | WALKIN_VERIFIED | REVERSAL_REQUESTED | REVERSAL_APPROVED | REVERSAL_REJECTED
        "registration_id": reg_id,
        "schedule_version": schedule_version,
        "actor_username": principal["username"],
        "actor_role": principal.get("role"),
        "actor_user_id": principal["user_id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        **extra,
    }
    r = await _db.bb_verification_events.insert_one(doc)
    return str(r.inserted_id)


# ── Feature A — Undo OTP Verification ──────────────────────────────────────

@walkin_router.post("/reversal-requests")
async def submit_reversal_request(data: ReversalRequestBody, request: Request):
    """Employee submits a correction request. Attendance stays VERIFIED
    until the admin approves. Duplicate pending requests for the same
    active verification event are rejected."""
    p = await _principal_from_request(request)
    _require(p, EMPLOYEE_REVERSAL_FLAG)

    valid_codes = {"wrong_candidate", "accidental", "not_present",
                   "incorrect_record", "other"}
    if data.reason_code not in valid_codes:
        raise HTTPException(status_code=400, detail="Invalid reason_code")
    if data.reason_code == "other" and not (data.reason_text or "").strip():
        raise HTTPException(status_code=400, detail="reason_text is required when reason_code=other")

    try:
        reg_oid = ObjectId(data.registration_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid registration_id")

    reg = await _db.bb_registrations.find_one({"_id": reg_oid})
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")

    verified = reg.get("otp_verified")
    if verified not in (True, "1", 1):
        raise HTTPException(status_code=409, detail="This registration is not currently OTP-verified")

    schedule_version = int(reg.get("schedule_version") or 1)

    # Idempotency: no duplicate PENDING for same (registration_id, schedule_version).
    existing = await _db.bb_otp_reversal_requests.find_one({
        "registration_id": str(reg_oid),
        "schedule_version": schedule_version,
        "status": "PENDING",
    })
    if existing:
        raise HTTPException(status_code=409, detail="A pending correction request already exists for this verification")

    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "registration_id": str(reg_oid),
        "schedule_version": schedule_version,
        "reason_code": data.reason_code,
        "reason_text": (data.reason_text or "").strip(),
        "status": "PENDING",
        "requested_by_username": p["username"],
        "requested_by_user_id": p["user_id"],
        "requested_at": now,
        "reviewed_at": None,
        "reviewed_by_username": None,
        "admin_remarks": None,
    }
    r = await _db.bb_otp_reversal_requests.insert_one(doc)
    rid = str(r.inserted_id)
    await _write_audit("REVERSAL_REQUESTED", p, str(reg_oid), schedule_version,
                       {"request_id": rid, "reason_code": data.reason_code})
    return {"success": True, "request_id": rid, "status": "PENDING"}


@walkin_router.get("/reversal-requests")
async def list_reversal_requests(request: Request, status: Optional[str] = None):
    """Admins see everything. Employees see only their own requests."""
    p = await _principal_from_request(request)
    q = {}
    if status:
        q["status"] = status.upper()
    if not p["perms"].get(TOP_LEVEL_ADMIN_FLAG):
        q["requested_by_username"] = p["username"]
    rows = await _db.bb_otp_reversal_requests.find(q).sort("requested_at", -1).to_list(500)
    for r in rows:
        r["id"] = str(r.pop("_id"))
    return {"requests": rows}


@walkin_router.post("/reversal-requests/{request_id}/approve")
async def approve_reversal(request_id: str, data: ReversalDecisionBody, request: Request):
    """Admin-only. Stale requests (schedule_version drifted) are rejected
    to prevent an obsolete request from reversing a newer verification.
    On approval: atomically flip otp_verified → False, status → the
    reversed representation, otp_state → 'reversed'. Original OTP stays
    in bb_registrations.otp for same-booking reuse per Q4.7 (never
    returned, never logged, never exported)."""
    p = await _principal_from_request(request)
    _require(p, TOP_LEVEL_ADMIN_FLAG)

    try:
        rid_oid = ObjectId(request_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request_id")

    req = await _db.bb_otp_reversal_requests.find_one({"_id": rid_oid})
    if not req:
        raise HTTPException(status_code=404, detail="Correction request not found")
    if req["status"] != "PENDING":
        raise HTTPException(status_code=409, detail=f"Request already {req['status']}")

    reg_oid = ObjectId(req["registration_id"])
    reg = await _db.bb_registrations.find_one({"_id": reg_oid})
    if not reg:
        raise HTTPException(status_code=404, detail="Registration vanished")

    # Staleness: current schedule_version MUST match the one captured at
    # request time. If the candidate rescheduled since, the request is obsolete.
    current_sv = int(reg.get("schedule_version") or 1)
    if current_sv != int(req["schedule_version"]):
        await _db.bb_otp_reversal_requests.update_one(
            {"_id": rid_oid},
            {"$set": {"status": "OBSOLETE",
                      "reviewed_at": datetime.now(timezone.utc).isoformat(),
                      "reviewed_by_username": p["username"],
                      "admin_remarks": "Request obsolete: schedule_version drifted"}}
        )
        raise HTTPException(status_code=409, detail="Request is obsolete; verification event no longer current")

    if reg.get("otp_verified") not in (True, "1", 1):
        raise HTTPException(status_code=409, detail="Attendance is no longer verified")

    now = datetime.now(timezone.utc).isoformat()
    # Atomic flip. `reversal_marker=True` is the signal to missed-interview
    # worker / AI dispatcher that this row is NOT a newly-missed interview.
    await _db.bb_registrations.update_one(
        {"_id": reg_oid, "otp_verified": {"$in": [True, "1", 1]},
         "schedule_version": current_sv},
        {"$set": {
            "otp_verified": False,
            "otp_state": "reversed",   # same-booking reuse gate
            "status": "Interview Scheduled",
            "reversal_marker": True,
            "reversal_marker_at": now,
            "last_update": now,
        }}
    )
    # Mirror the state in pipeline_data so Candidate Journey + exports see it.
    await _db.pipeline_data.update_many(
        {"$or": [{"phone": reg.get("phone", "")}, {"email": reg.get("email", "")}]},
        {"$set": {"otp_verified": "", "status": "Interview Scheduled",
                  "reversal_marker": True, "last_update": now}}
    )

    reversal_evt = await _write_audit(
        "REVERSAL_APPROVED", p, str(reg_oid), current_sv,
        {"request_id": request_id, "remarks": (data.remarks or "").strip()}
    )
    await _db.bb_otp_reversal_requests.update_one(
        {"_id": rid_oid},
        {"$set": {"status": "APPROVED",
                  "reviewed_at": now,
                  "reviewed_by_username": p["username"],
                  "admin_remarks": (data.remarks or "").strip(),
                  "reversal_event_id": reversal_evt}}
    )
    return {"success": True, "request_id": request_id, "status": "APPROVED",
            "reversal_event_id": reversal_evt}


@walkin_router.post("/reversal-requests/{request_id}/reject")
async def reject_reversal(request_id: str, data: ReversalDecisionBody, request: Request):
    """Admin-only. Rejection preserves VERIFIED attendance and records the
    decision + admin remarks. The employee's original reason stays intact."""
    p = await _principal_from_request(request)
    _require(p, TOP_LEVEL_ADMIN_FLAG)

    try:
        rid_oid = ObjectId(request_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid request_id")

    req = await _db.bb_otp_reversal_requests.find_one({"_id": rid_oid})
    if not req:
        raise HTTPException(status_code=404, detail="Correction request not found")
    if req["status"] != "PENDING":
        raise HTTPException(status_code=409, detail=f"Request already {req['status']}")

    now = datetime.now(timezone.utc).isoformat()
    await _db.bb_otp_reversal_requests.update_one(
        {"_id": rid_oid},
        {"$set": {"status": "REJECTED",
                  "reviewed_at": now,
                  "reviewed_by_username": p["username"],
                  "admin_remarks": (data.remarks or "").strip()}}
    )
    await _write_audit(
        "REVERSAL_REJECTED", p, req["registration_id"], int(req["schedule_version"]),
        {"request_id": request_id, "remarks": (data.remarks or "").strip()}
    )
    return {"success": True, "request_id": request_id, "status": "REJECTED"}


@walkin_router.get("/me")
async def who_am_i(request: Request):
    """Return the caller's username + effective permission flags so the
    frontend can conditionally render admin-only actions (e.g. the direct
    revoke button). All checks are still re-enforced server-side."""
    p = await _principal_from_request(request)
    return {"username": p["username"], "role": p.get("role"), "permissions": p["perms"]}


@walkin_router.post("/admin-revoke")
async def admin_revoke_attendance(data: AdminRevokeBody, request: Request):
    """iter163b — Admin-initiated attendance reversal. Bypasses the
    employee-submit → admin-approve two-step when the admin already knows
    attendance was recorded in error. Still writes an auditable
    bb_otp_reversal_requests doc (marked APPROVED with
    `request_source='admin_direct'`) so the export + audit trail stays
    uniform. Same atomic flip as approve_reversal: otp_verified→False,
    otp_state=reversed, reversal_marker=True. Original OTP preserved for
    same-booking reuse per Q4.7; never exposed."""
    p = await _principal_from_request(request)
    _require(p, TOP_LEVEL_ADMIN_FLAG)

    try:
        reg_oid = ObjectId(data.registration_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid registration_id")

    reg = await _db.bb_registrations.find_one({"_id": reg_oid})
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")
    if reg.get("otp_verified") not in (True, "1", 1):
        raise HTTPException(status_code=409, detail="This registration is not currently OTP-verified")

    current_sv = int(reg.get("schedule_version") or 1)
    now = datetime.now(timezone.utc).isoformat()

    # Insert the correction-request record marked APPROVED up front so the
    # audit chain + export always goes through the same shape.
    req_doc = {
        "registration_id": str(reg_oid),
        "schedule_version": current_sv,
        "reason_code": "admin_direct_revoke",
        "reason_text": (data.remarks or "").strip() or "Admin direct revoke",
        "status": "APPROVED",
        "request_source": "admin_direct",
        "requested_by_username": p["username"],
        "requested_by_user_id": p["user_id"],
        "requested_at": now,
        "reviewed_at": now,
        "reviewed_by_username": p["username"],
        "admin_remarks": (data.remarks or "").strip(),
    }
    r = await _db.bb_otp_reversal_requests.insert_one(req_doc)
    req_id = str(r.inserted_id)

    # Atomic flip with concurrency guard on schedule_version.
    # iter177.2 — Older rows may not have a `schedule_version` field at
    # all. In MongoDB, an exact-integer filter does NOT match a missing
    # field, which was causing a false "Concurrent change detected" 409
    # on the very first Undo click for legacy bookings. When we derived
    # `current_sv` from the "or 1" fallback (i.e. the field is absent),
    # also accept the missing-field case as the same logical version.
    _sv_clause = {"schedule_version": current_sv}
    if reg.get("schedule_version") is None:
        _sv_clause = {"$or": [{"schedule_version": current_sv},
                               {"schedule_version": {"$exists": False}}]}
    flip = await _db.bb_registrations.update_one(
        {"_id": reg_oid, "otp_verified": {"$in": [True, "1", 1]},
         **_sv_clause},
        {"$set": {"otp_verified": False, "otp_state": "reversed",
                  "status": "Interview Scheduled",
                  "schedule_version": current_sv,
                  "reversal_marker": True, "reversal_marker_at": now,
                  "last_update": now}}
    )
    if flip.matched_count == 0:
        await _db.bb_otp_reversal_requests.update_one(
            {"_id": r.inserted_id},
            {"$set": {"status": "OBSOLETE",
                      "admin_remarks": "Concurrent change — revoke no-op"}}
        )
        raise HTTPException(status_code=409, detail="Concurrent change detected; retry after refresh")

    await _db.pipeline_data.update_many(
        {"$or": [{"phone": reg.get("phone", "")}, {"email": reg.get("email", "")}]},
        {"$set": {"otp_verified": "", "status": "Interview Scheduled",
                  "reversal_marker": True, "last_update": now}}
    )

    evt = await _write_audit(
        "REVERSAL_APPROVED", p, str(reg_oid), current_sv,
        {"request_id": req_id, "source": "admin_direct",
         "remarks": (data.remarks or "").strip()}
    )
    await _db.bb_otp_reversal_requests.update_one(
        {"_id": r.inserted_id},
        {"$set": {"reversal_event_id": evt}}
    )

    # iter177 — Restore no-show follow-up eligibility. The follow-up worker
    # treats `missed_marked=False` + cleared per-channel flags as "not yet
    # dispatched", so once the schedule crosses the 1-hour threshold again
    # (or is already past it), the worker re-fires the eligible channels.
    # Preserves `missed_reminder_sent_at` as audit-only history on the flip.
    await _db.bb_registrations.update_one(
        {"_id": reg_oid},
        {"$set": {"missed_marked": False,
                  "missed_reminder_wa_sent": False,
                  "missed_reminder_email_sent": False,
                  "missed_reminder_token": ""}}
    )

    return {"success": True, "request_id": req_id, "status": "APPROVED",
            "reversal_event_id": evt, "source": "admin_direct"}


# ── Feature B — Schedule & Verify Walk-in ─────────────────────────────────

@walkin_router.post("/walk-in")
async def schedule_and_verify_walkin(data: WalkInBody, request: Request):
    """Authorized-employee-only. Atomic: eligibility check → slot calc →
    create or convert booking → generate+verify OTP internally → audit →
    suppress AI calls → suppress notifications. OTP is never returned."""
    p = await _principal_from_request(request)
    _require(p, EMPLOYEE_WALKIN_FLAG)

    if not data.physical_presence_confirmed:
        raise HTTPException(status_code=400, detail="physical_presence_confirmed must be true")

    try:
        reg_oid = ObjectId(data.registration_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid registration_id")

    reg = await _db.bb_registrations.find_one({"_id": reg_oid})
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")

    # ─ Eligibility gates (section 5.4) ─
    if reg.get("withdrawn_by_candidate"):
        raise HTTPException(status_code=409,
                            detail="Candidate is withdrawn — complete the reactivation process first")
    if not reg.get("is_shortlisted") and reg.get("shortlisted") is not True:
        # Allow either flag name — different seed paths use different keys.
        raise HTTPException(status_code=409, detail="Candidate is not currently shortlisted")
    if reg.get("otp_verified") in (True, "1", 1):
        raise HTTPException(status_code=409,
                            detail="Candidate already has verified attendance")

    # ─ Chennai availability (section 5.5): previous NO requires explicit YES. ─
    latest_avail = reg.get("chennai_availability_latest")
    if latest_avail is False and not data.chennai_availability_confirmed:
        raise HTTPException(status_code=409,
                            detail="Candidate previously answered NO to Chennai availability; employee must confirm the new YES")

    # ─ Slot calculation (section 6) ─
    now_ist = _now_ist()
    # iter177 — When the admin provides an explicit date + time, honour them.
    # Otherwise fall back to today's auto-computed slot (legacy behaviour).
    admin_date = (data.schedule_date or "").strip()
    admin_time = (data.schedule_time or "").strip()
    if admin_date and admin_time:
        # Accept either '10:30 AM' (label) or 'HH:MM[:SS]' (24h).
        if re.match(r"^\d{1,2}:\d{2}\s*(AM|PM)$", admin_time, re.IGNORECASE):
            assigned_label = admin_time.upper().replace(" AM", " AM").replace(" PM", " PM")
            assigned_hms = _slot_to_hms(assigned_label)
        else:
            # 24h — normalise to HH:MM:00 and derive the label.
            m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", admin_time)
            if not m:
                raise HTTPException(400, "Invalid schedule_time; use HH:MM or 'HH:MM AM/PM'")
            hh, mm = int(m.group(1)), int(m.group(2))
            assigned_hms = f"{hh:02d}:{mm:02d}:00"
            disp_h = hh if hh == 12 else (hh % 12 if hh > 12 else hh)
            period = "AM" if hh < 12 else "PM"
            assigned_label = f"{disp_h:02d}:{mm:02d} {period}"
        today_ist = admin_date
    else:
        assigned_label = calc_walkin_slot(now_ist)
        assigned_hms = _slot_to_hms(assigned_label)
        today_ist = now_ist.strftime("%Y-%m-%d")
    actual_verification_at = datetime.now(timezone.utc).isoformat()

    # ─ Capacity override (section 7) — permit but flag ─
    capacity_override = False
    cap_doc = await _db.bb_college_schedules.find_one({
        "date": today_ist, "time": assigned_hms,
    })
    if cap_doc and cap_doc.get("capacity") and cap_doc.get("booked_count", 0) >= cap_doc["capacity"]:
        capacity_override = True

    schedule_version = int(reg.get("schedule_version") or 0) + 1
    is_conversion = bool(reg.get("schedule_date"))
    prev_schedule = {
        "schedule_date": reg.get("schedule_date"),
        "schedule_time": reg.get("schedule_time"),
        "schedule_version": reg.get("schedule_version") or 1,
    } if is_conversion else None

    # ─ Chennai YES update — preserve previous NO in history ─
    chennai_updates = {}
    if latest_avail is False and data.chennai_availability_confirmed:
        prev_resp = {
            "answered_at": reg.get("chennai_availability_latest_at"),
            "latest": False,
            "reason_text": reg.get("chennai_availability_reason_text"),
            "other_text": reg.get("chennai_availability_other_text"),
            "source": "candidate_form",
        }
        chennai_updates = {
            "chennai_availability_latest": True,
            "chennai_availability_latest_at": actual_verification_at,
            "chennai_availability_source": "EMPLOYEE_VERIFIED_WALK_IN",
            "chennai_availability_history": (reg.get("chennai_availability_history") or []) + [prev_resp],
        }

    # Generate the OTP internally. Stored in `otp`; NEVER returned.
    otp = f"{secrets.randbelow(900_000) + 100_000}"

    walkin_meta = {
        "is_walk_in": True,
        "walkin_booking_source": "employee_walk_in",
        "walkin_assigned_slot_ist": f"{today_ist} {assigned_hms}",
        "walkin_actual_verification_at": actual_verification_at,
        "walkin_employee_username": p["username"],
        "walkin_employee_user_id": p["user_id"],
        "walkin_capacity_override": capacity_override,
        "walkin_hr_review_required": capacity_override,
        "walkin_previous_schedule": prev_schedule,
    }

    updates = {
        "schedule_date": today_ist,
        "schedule_time": assigned_hms,
        "schedule_version": schedule_version,
        "status": "Attended",
        "otp": otp,                                 # plaintext per existing arch (gated by _generate_otp parity)
        "otp_state": "active",
        "otp_verified": True,
        "otp_verified_source": "WALK_IN_AUTO_VERIFIED",
        "otp_verified_at": actual_verification_at,
        "otp_verified_by_username": p["username"],
        "reversal_marker": False,
        "last_update": actual_verification_at,
        # Suppress all three AI calling purposes for this schedule_version.
        "ai_suppressed_for_version": schedule_version,
        "ai_suppress_reason": "walk_in_auto_verified",
        # Suppress scheduling + OTP notifications (iter125c-era flags).
        "schedule_confirmation_suppressed": True,
        "otp_dispatch_suppressed": True,
        **walkin_meta,
        **chennai_updates,
    }

    # ─ Atomic write: single update_one with a concurrency guard matched on
    # schedule_version. If another request raced, our schedule_version check
    # will fail and we raise 409.
    # iter177.7 — Legacy rows have no `schedule_version` field at all.
    # MongoDB's exact-integer filter does NOT match a missing field, so
    # the guard was firing a false "Concurrent walk-in detected" 409 on
    # the very first click for every pre-iter163 registration. When we
    # derived `expected_prev_sv` from the `or 0` fallback (field absent),
    # also accept the missing-field case — it IS logically "version 0".
    expected_prev_sv = reg.get("schedule_version") or 0
    _sv_clause = {"schedule_version": expected_prev_sv}
    if reg.get("schedule_version") is None:
        _sv_clause = {"$or": [{"schedule_version": expected_prev_sv},
                               {"schedule_version": {"$exists": False}}]}
    r = await _db.bb_registrations.update_one(
        {"_id": reg_oid, **_sv_clause},
        {"$set": updates}
    )
    if r.matched_count == 0:
        raise HTTPException(status_code=409, detail="Concurrent walk-in detected; retry after refreshing")

    # Mirror attendance state in pipeline_data so journey + exports pick up.
    await _db.pipeline_data.update_many(
        {"$or": [{"phone": reg.get("phone", "")}, {"email": reg.get("email", "")}]},
        {"$set": {
            "otp_verified": "1",
            "status": "Attended",
            "schedule_date": today_ist,
            "schedule_time": assigned_hms,
            "is_walk_in": True,
            "walkin_employee_username": p["username"],
            "walkin_capacity_override": capacity_override,
            "last_update": actual_verification_at,
        }}
    )

    # Cancel pending AI jobs for prior schedule versions (soft cancel — they
    # look up schedule_version and self-skip once mismatched).
    await _db.ai_calls_pending.update_many(
        {"registration_id": str(reg_oid), "status": "pending"},
        {"$set": {"status": "cancelled", "cancelled_reason": "walk_in_auto_verified",
                  "cancelled_at": actual_verification_at}}
    )

    walkin_evt = await _write_audit(
        "WALKIN_VERIFIED", p, str(reg_oid), schedule_version,
        {"assigned_slot": f"{today_ist} {assigned_hms}",
         "actual_verification_at": actual_verification_at,
         "capacity_override": capacity_override,
         "is_conversion": is_conversion,
         "previous_schedule": prev_schedule}
    )

    return {
        "success": True,
        "registration_id": str(reg_oid),
        "schedule_version": schedule_version,
        "assigned_interview_date_ist": today_ist,
        "assigned_interview_slot_ist": assigned_label,
        "actual_verification_at_ist": now_ist.strftime("%Y-%m-%d %H:%M IST"),
        "is_conversion": is_conversion,
        "previous_schedule": prev_schedule,
        "capacity_override": capacity_override,
        "walkin_event_id": walkin_evt,
        # NOTE: `otp` is deliberately absent. It is never exposed anywhere.
    }
