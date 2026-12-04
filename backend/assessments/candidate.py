"""Candidate (test-taker) API: separate login, form, attempt lifecycle,
autosave, screen-activity monitoring, scoring and progression.

External OTP delivery is MOCKED in development (no real messages).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from datetime import timedelta
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError
from bson import ObjectId

from . import common as C

candidate_router = APIRouter(prefix="/api/assess", tags=["AssessmentCandidate"])


@candidate_router.get("/image/{image_id}")
async def serve_image(image_id: str, request: Request):
    """Serve a stored question image (persistent MongoDB storage). Images are
    not answer keys, so this is safe for candidates to fetch."""
    if not C.ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Not found")
    from fastapi.responses import Response
    db = C.get_db()
    doc = await db.at_images.find_one({"_id": C.oid(image_id)})
    if not doc:
        raise HTTPException(404, "Image not found")
    return Response(content=bytes(doc["data"]),
                    media_type=doc.get("content_type", "image/png"),
                    headers={"Cache-Control": "public, max-age=86400"})


@candidate_router.get("/assets/rounds/{slug}/images/{filename}")
async def serve_image_by_name(slug: str, filename: str, request: Request):
    """Stable, human-readable image URL resolved via round slug + filename
    (path-traversal safe — no filesystem access, pure DB lookup)."""
    if not C.ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Not found")
    from fastapi.responses import Response
    db = C.get_db()
    doc = await db.at_images.find_one({"round_slug": slug, "filename": filename})
    if not doc:
        raise HTTPException(404, "Image not found")
    return Response(content=bytes(doc["data"]),
                    media_type=doc.get("content_type", "image/png"),
                    headers={"Cache-Control": "public, max-age=86400"})


# ═══════════════════════════ models ═══════════════════════════
class LoginIn(BaseModel):
    campaign_id: str
    email: str
    phone: Optional[str] = None
    password: Optional[str] = None
    otp: Optional[str] = None


class OtpRequestIn(BaseModel):
    campaign_id: str
    email: str


class FormIn(BaseModel):
    responses: Dict[str, Any]


class AnswerIn(BaseModel):
    q_id: str
    selected_option_id: Optional[str] = None
    text: Optional[str] = None
    client_ts: Optional[float] = None   # monotonic client timestamp (out-of-order guard)


class ActivityIn(BaseModel):
    event: str   # hidden | visible | blur | focus


# ═══════════════════════════ public: campaign info + login ═══════════════════════════
@candidate_router.get("/public/campaign/{cid}")
async def public_campaign(cid: str, request: Request):
    if not C.ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Not found")
    db = C.get_db()
    c = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not c:
        raise HTTPException(404, "Assessment not found")
    open_now = c.get("status") == "published"
    now = C.now_utc()
    opens, closes = C.parse_dt(c.get("opens_at")), C.parse_dt(c.get("closes_at"))
    window_msg = None
    if open_now and opens and now < opens:
        open_now, window_msg = False, "This assessment has not opened yet."
    if open_now and closes and now > closes:
        open_now, window_msg = False, "This assessment is now closed."
    if c.get("status") in ("paused", "closed", "draft", "archived"):
        open_now = False
        window_msg = window_msg or "This assessment is not currently available."
    return {
        "id": C.sid(c["_id"]), "name": c.get("name"), "description": c.get("description", ""),
        "job_role": c.get("job_role", ""), "login_method": c.get("login_method", "password"),
        "general_instructions": c.get("general_instructions", ""),
        "open": open_now, "message": window_msg,
    }


async def _assert_open(db, c: Dict[str, Any]):
    if c.get("status") != "published":
        raise HTTPException(403, "This assessment is not currently available.")
    now = C.now_utc()
    opens, closes = C.parse_dt(c.get("opens_at")), C.parse_dt(c.get("closes_at"))
    if opens and now < opens:
        raise HTTPException(403, "This assessment has not opened yet.")
    if closes and now > closes:
        raise HTTPException(403, "This assessment is now closed.")


@candidate_router.post("/public/request-otp")
async def request_otp(body: OtpRequestIn, request: Request):
    if not C.ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Not found")
    db = C.get_db()
    c = await db.at_campaigns.find_one({"_id": C.oid(body.campaign_id)})
    if not c:
        raise HTTPException(404, "Assessment not found")
    if c.get("login_method") != "otp":
        raise HTTPException(400, "This assessment does not use OTP login")
    email = C.norm_email(body.email)
    await C.check_rate_limit(f"otp_req:{body.campaign_id}:{email}", limit=5, window_sec=300)
    cand = await db.at_candidates.find_one({"campaign_id": body.campaign_id, "email": email})
    # Always behave the same to avoid user enumeration.
    import random as _r
    code = f"{_r.randint(0, 999999):06d}"
    if cand:
        await db.at_otps.update_one(
            {"campaign_id": body.campaign_id, "email": email},
            {"$set": {"code": code, "expires_at": C.now_utc().timestamp() + 300,
                      "attempts": 0, "created_at": C.now_utc()}},
            upsert=True,
        )
    # MOCKED delivery — no real email/SMS is sent. Dev-only echo so testers can proceed.
    resp = {"ok": True, "message": "If the email is registered, a one-time code has been sent."}
    if cand:
        resp["dev_otp"] = code   # DEV ONLY — mocked channel
    return resp


@candidate_router.post("/public/login")
async def candidate_login(body: LoginIn, request: Request):
    if not C.ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Not found")
    db = C.get_db()
    c = await db.at_campaigns.find_one({"_id": C.oid(body.campaign_id)})
    if not c:
        raise HTTPException(404, "Assessment not found")
    await _assert_open(db, c)
    email = C.norm_email(body.email)
    ip = request.client.host if request.client else "?"
    await C.check_rate_limit(f"login:{body.campaign_id}:{email}", limit=8, window_sec=300)
    await C.check_rate_limit(f"login_ip:{ip}", limit=30, window_sec=300)

    cand = await db.at_candidates.find_one({"campaign_id": body.campaign_id, "email": email})
    method = C.effective_login_method(cand, c) if cand else c.get("login_method", "password")
    GENERIC = "Invalid credentials. Please check your details and try again."
    efp = C.email_fingerprint(email)

    async def _fail(reason, code=401, msg=GENERIC):
        await C.log_security("login_failed", campaign_id=body.campaign_id,
                             candidate_id=C.sid(cand["_id"]) if cand else None,
                             email_hash=efp, ip=ip, outcome=reason)
        raise HTTPException(code, msg)

    if not cand or cand.get("archived"):
        await _fail("no_candidate")

    if method == "phone":
        if C.norm_phone(body.phone or body.password) != C.norm_phone(cand.get("phone")):
            await _fail("bad_phone")
    elif method == "password":
        if not body.password or not C.verify_password(body.password, cand.get("password_hash", "")):
            await _fail("bad_password")
    elif method == "otp":
        rec = await db.at_otps.find_one({"campaign_id": body.campaign_id, "email": email})
        if not rec or not body.otp:
            await _fail("no_otp")
        if rec.get("attempts", 0) >= 5:
            await _fail("otp_locked", 429, "Too many incorrect codes. Please request a new one.")
        if C.now_utc().timestamp() > rec.get("expires_at", 0):
            await _fail("otp_expired", 401, "The code has expired. Please request a new one.")
        if str(body.otp).strip() != rec.get("code"):
            await db.at_otps.update_one({"_id": rec["_id"]}, {"$inc": {"attempts": 1}})
            await _fail("bad_otp")
        await db.at_otps.delete_one({"_id": rec["_id"]})   # single-use (replay prevention)
    else:
        raise HTTPException(400, "Unsupported login method")

    await C.log_security("login_ok", campaign_id=body.campaign_id, candidate_id=C.sid(cand["_id"]),
                         email_hash=efp, ip=ip, outcome="ok")
    token = C.issue_candidate_token(C.sid(cand["_id"]), body.campaign_id)
    return {"token": token, "candidate": {"id": C.sid(cand["_id"]), "name": cand.get("name"),
                                          "email": cand.get("email")},
            "campaign": {"id": body.campaign_id, "name": c.get("name")}}


@candidate_router.post("/public/login-method")
async def login_method(body: OtpRequestIn, request: Request):
    """Returns the effective login method for a candidate so the UI shows the
    correct input. Falls back to the campaign default when the email is unknown
    (prevents account enumeration)."""
    if not C.ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Not found")
    db = C.get_db()
    c = await db.at_campaigns.find_one({"_id": C.oid(body.campaign_id)})
    if not c:
        raise HTTPException(404, "Assessment not found")
    cand = await db.at_candidates.find_one({"campaign_id": body.campaign_id, "email": C.norm_email(body.email)})
    method = C.effective_login_method(cand, c) if cand else c.get("login_method", "password")
    return {"method": method}


# ═══════════════════════════ authenticated candidate ═══════════════════════════
async def _load_ctx(request: Request):
    sess = await C.require_candidate(request)
    db = C.get_db()
    cand = await db.at_candidates.find_one({"_id": C.oid(sess["candidate_id"])})
    camp = await db.at_campaigns.find_one({"_id": C.oid(sess["campaign_id"])})
    if not cand or not camp:
        raise HTTPException(401, "Invalid session")
    if cand.get("campaign_id") != sess["campaign_id"]:
        raise HTTPException(403, "Not assigned to this assessment")
    return db, cand, camp


@candidate_router.get("/candidate/me")
async def candidate_me(request: Request):
    db, cand, camp = await _load_ctx(request)
    cid = C.sid(camp["_id"])
    form = await db.at_form_responses.find_one({"campaign_id": cid, "candidate_id": C.sid(cand["_id"])})
    form_fields = await _first_round_form(db, cid)
    part = await C.latest_participation(cid, C.sid(cand["_id"]))
    eff_date = (part or {}).get("test_date") or cand.get("test_date")
    today = C.ist_today_str()
    date_state = "none"
    if eff_date:
        date_state = "today" if today == eff_date else ("before" if today < eff_date else "after")
    return {
        "candidate": {"id": C.sid(cand["_id"]), "name": cand.get("name"), "email": cand.get("email")},
        "campaign": {"id": cid, "name": camp.get("name"), "description": camp.get("description", ""),
                     "job_role": camp.get("job_role", ""), "general_instructions": camp.get("general_instructions", ""),
                     "form_fields": form_fields},
        "form_submitted": bool(form),
        "test_date": eff_date, "today_ist": today, "date_state": date_state,
        "participation_number": (part or {}).get("participation_number"),
    }


@candidate_router.post("/candidate/form")
async def submit_form(body: FormIn, request: Request):
    db, cand, camp = await _load_ctx(request)
    cid = C.sid(camp["_id"])
    existing = await db.at_form_responses.find_one({"campaign_id": cid, "candidate_id": C.sid(cand["_id"])})
    if existing:
        return {"ok": True, "already_submitted": True}
    # validate required fields (from the first round's form)
    fields = await _first_round_form(db, cid)
    for f in fields:
        if f.get("required") and not str(body.responses.get(f["key"], "")).strip():
            raise HTTPException(400, f"{f.get('label') or f['key']} is required")
    try:
        await db.at_form_responses.insert_one({
            "campaign_id": cid, "candidate_id": C.sid(cand["_id"]),
            "form_version": camp.get("version", 1), "responses": body.responses,
            "submitted_at": C.now_utc(),
        })
    except DuplicateKeyError:
        return {"ok": True, "already_submitted": True}
    return {"ok": True}


async def _published_rounds(db, cid: str) -> List[Dict[str, Any]]:
    """Ordered published+active rounds selected by the campaign."""
    camp = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    rounds = []
    for rid in (camp.get("round_ids") if camp else []) or []:
        r = await db.at_rounds.find_one({"_id": C.oid(rid), "status": "published", "active": True})
        if r:
            rounds.append(r)
    return rounds


async def _first_round_form(db, cid: str) -> List[Dict[str, Any]]:
    rounds = await _published_rounds(db, cid)
    if rounds and (rounds[0].get("form_fields") or []):
        return sorted(rounds[0]["form_fields"], key=lambda f: f.get("order", 0))
    return []


def _form_ok(form_fields: List[Dict[str, Any]], form_doc) -> bool:
    if not form_fields:
        return True
    return bool(form_doc)


def _public_round(r, idx):
    return {
        "id": C.sid(r["_id"]), "name": r.get("name"), "description": r.get("description", ""),
        "instructions": r.get("instructions", ""), "order": idx + 1,
        "duration_minutes": r.get("duration_minutes"), "max_questions": r.get("max_questions"),
        "activity_enforcement": r.get("activity_enforcement", True),
        "inactivity_threshold_seconds": r.get("inactivity_threshold_seconds", 5),
    }


@candidate_router.get("/candidate/rounds")
@candidate_router.get("/candidate/state")
async def candidate_rounds(request: Request):
    """Strictly sequential candidate view: returns ONLY the current eligible
    step — never the full round list, scores, decisions or future round details."""
    db, cand, camp = await _load_ctx(request)
    cid = C.sid(camp["_id"])
    candid = C.sid(cand["_id"])
    form = await db.at_form_responses.find_one({"campaign_id": cid, "candidate_id": candid})
    form_fields = await _first_round_form(db, cid)
    form_ok = _form_ok(form_fields, form)
    rounds = await _published_rounds(db, cid)
    part = await C.latest_participation(cid, candid)
    pending_authz = await db.at_authorizations.find_one(
        {"campaign_id": cid, "candidate_id": candid,
         "type": {"$in": ["repeat_same_campaign", "different_campaign"]}, "consumed": False})
    fresh_participation = bool(pending_authz) and (not part or part.get("status") == "completed")
    if fresh_participation:
        pid = None
        eff_date = pending_authz.get("test_date") or cand.get("test_date")
    else:
        pid = C.sid(part["_id"]) if part else None
        eff_date = (part or {}).get("test_date") or cand.get("test_date")
    today = C.ist_today_str()
    date_state = "none"
    if eff_date:
        date_state = "today" if today == eff_date else ("before" if today < eff_date else "after")

    async def latest_for(rid):
        if fresh_participation:
            return None
        q = {"campaign_id": cid, "round_id": rid, "candidate_id": candid}
        if pid:
            q["participation_id"] = pid
        atts = await db.at_attempts.find(q).sort("attempt_number", -1).to_list(100)
        return await C.maybe_expire(atts[0]) if atts else None

    base = {"test_date": eff_date, "today_ist": today, "date_state": date_state,
            "participation_number": (part or {}).get("participation_number"),
            "round": None, "active_attempt_id": None, "is_retake": False, "is_next": False,
            "form_required": False, "form_fields": [], "neutral_message": "", "continue_label": ""}

    # 1) an attempt already in progress → resume only that one, under its timer
    for idx, r in enumerate(rounds):
        latest = await latest_for(C.sid(r["_id"]))
        if latest and latest.get("status") == "in_progress":
            return {**base, "stage": "round", "round": _public_round(r, idx),
                    "active_attempt_id": C.sid(latest["_id"]), "is_next": idx > 0}

    # 2) first actionable (fresh/next-not-started or an authorized retake)
    for idx, r in enumerate(rounds):
        rid = C.sid(r["_id"])
        latest = await latest_for(rid)
        retake = await db.at_retakes.find_one(
            {"campaign_id": cid, "round_id": rid, "candidate_id": candid, "consumed": False})
        terminal = bool(latest and latest.get("status") in C.TERMINAL)
        if (latest is None) or (terminal and retake):
            if idx == 0 and not form_ok:
                return {**base, "stage": "needs_form", "round": _public_round(r, idx),
                        "form_required": True, "form_fields": form_fields}
            if date_state == "none":
                return {**base, "stage": "no_date"}
            if date_state in ("before", "after"):
                return {**base, "stage": "scheduled", "round": _public_round(r, idx), "is_next": idx > 0}
            return {**base, "stage": "round", "round": _public_round(r, idx),
                    "is_retake": bool(retake), "is_next": idx > 0,
                    "neutral_message": (NEUTRAL_NEXT if idx > 0 else "")}
        # terminal, no retake → use effective decision to decide progression
        eff = await C.effective_decision(pid, rid, latest.get("shortlisted"))
        if eff != "shortlisted":
            return {**base, "stage": "completed", "neutral_message": NEUTRAL_DONE}
    # all rounds finished and progressed
    return {**base, "stage": "completed", "neutral_message": NEUTRAL_DONE}


def _attempt_state(a: Dict[str, Any]) -> Dict[str, Any]:
    deadline = C.parse_dt(a.get("deadline_at"))
    remaining = 0
    if deadline:
        remaining = max(0, int((deadline - C.now_utc()).total_seconds()))
    answers = a.get("answers", {}) or {}
    status = a.get("status")
    # candidate-facing status is neutral: never reveal the finalization cause
    neutral_status = "in_progress" if status == "in_progress" else "submitted"
    return {
        "id": C.sid(a["_id"]),
        "round_id": a.get("round_id"),
        "status": neutral_status,
        "attempt_number": a.get("attempt_number"),
        "remaining_seconds": remaining if status == "in_progress" else 0,
        "duration_seconds": a.get("duration_seconds_allowed"),
        "activity_enforced": a.get("activity_enforced", False),
        "inactivity_threshold": a.get("inactivity_threshold", 5),
        "questions": [C.question_for_candidate(q, answers.get(q["q_id"])) for q in a.get("questions", [])],
    }


async def _resolve_participation(db, camp, cand, *, is_first_round, round_id):
    """Return (participation_doc, authz_or_None). New (uncommitted) participations
    carry a pre-generated _id and _is_new=True; commit only after allocation."""
    cid = C.sid(camp["_id"]); candid = C.sid(cand["_id"])
    if not is_first_round:
        p = await C.latest_participation(cid, candid)
        if not p:
            raise HTTPException(403, "Please start from the first round.")
        return p, None
    existing_here = await C.latest_participation(cid, candid)
    person_count = await C.person_participation_count(cand.get("email"))
    authz = None
    if person_count == 0:
        part_number = 1
        test_date = cand.get("test_date")
    elif existing_here:
        authz = await db.at_authorizations.find_one(
            {"campaign_id": cid, "candidate_id": candid, "type": "repeat_same_campaign", "consumed": False})
        if not authz:
            raise HTTPException(403, "You have already participated in this assessment. Another full participation needs administrator approval.")
        part_number = existing_here.get("participation_number", 1) + 1
        test_date = authz.get("test_date") or cand.get("test_date")
    else:
        authz = await db.at_authorizations.find_one(
            {"campaign_id": cid, "candidate_id": candid, "type": "different_campaign", "consumed": False})
        if not authz:
            raise HTTPException(403, "You are already registered for another assessment. Participating here needs administrator approval.")
        part_number = 1
        test_date = authz.get("test_date") or cand.get("test_date")
    new_p = {
        "_id": ObjectId(), "campaign_id": cid, "candidate_id": candid,
        "participation_number": part_number, "test_date": C.valid_date_str(test_date),
        "status": "in_progress", "started_at": C.now_utc(), "created_at": C.now_utc(),
        "authorization_id": C.sid(authz["_id"]) if authz else None,
        "authorized_by": authz.get("admin") if authz else None,
        "authorization_reason": authz.get("reason") if authz else None,
        "_is_new": True,
    }
    return new_p, authz


async def _commit_participation(db, participation, authz):
    if participation.get("_is_new"):
        doc = {k: v for k, v in participation.items() if k != "_is_new"}
        try:
            await db.at_participations.insert_one(doc)
        except DuplicateKeyError:
            pass
        if authz:
            await db.at_authorizations.update_one(
                {"_id": authz["_id"], "consumed": False},
                {"$set": {"consumed": True, "consumed_at": C.now_utc(),
                          "participation_id": C.sid(participation["_id"])}})


@candidate_router.post("/candidate/rounds/{rid}/start")
async def start_round(rid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    await _assert_open(db, camp)
    cid = C.sid(camp["_id"])
    candid = C.sid(cand["_id"])
    rnd = await db.at_rounds.find_one({"_id": C.oid(rid), "status": "published", "active": True})
    if not rnd or rid not in ((camp.get("round_ids")) or []):
        raise HTTPException(404, "Round not available")

    # resume active attempt (idempotent) — allowed any time, finishes under its timer
    active = await db.at_attempts.find_one({"campaign_id": cid, "round_id": rid, "candidate_id": candid, "status": "in_progress"})
    if active:
        active = await C.maybe_expire(active)
        if active.get("status") == "in_progress":
            return _attempt_state(active)

    # fail-closed recording gate (no-op unless RECORDING_ENABLED) — recording must be
    # active before the form is even reachable, so this precedes the form check
    from .recording import enforce_recording_for_start
    await enforce_recording_for_start(candid, rid)

    form = await db.at_form_responses.find_one({"campaign_id": cid, "candidate_id": candid})
    form_fields = await _first_round_form(db, cid)
    if not _form_ok(form_fields, form):
        raise HTTPException(400, "Please complete the registration form first")

    rounds = await _published_rounds(db, cid)
    idx = next((i for i, r in enumerate(rounds) if C.sid(r["_id"]) == rid), None)
    if idx is None:
        raise HTTPException(404, "Round not available")
    is_first_round = (idx == 0)

    # A pending admin-approved retake for THIS round stays inside the existing
    # participation (even for Round 1); otherwise resolve/create a participation.
    retake = await db.at_retakes.find_one(
        {"campaign_id": cid, "round_id": rid, "candidate_id": candid, "consumed": False})
    if retake:
        participation = await C.participation_for_attempt(cid, candid, rid)
        if not participation:
            raise HTTPException(409, "No participation found for this retake.")
        part_authz = None
    else:
        participation, part_authz = await _resolve_participation(
            db, camp, cand, is_first_round=is_first_round, round_id=rid)
    pid = C.sid(participation["_id"])

    # round-progression eligibility (scoped to this participation; skipped for a
    # retake of an already-reached round). Uses the EFFECTIVE decision — an Admin
    # manual shortlist/reject override governs eligibility over the automatic result.
    if idx > 0 and not retake:
        prev = rounds[idx - 1]
        prev_rid = C.sid(prev["_id"])
        prev_latest = await db.at_attempts.find_one(
            {"campaign_id": cid, "round_id": prev_rid, "candidate_id": candid, "participation_id": pid},
            sort=[("attempt_number", -1)])
        if not prev_latest or prev_latest.get("status") not in C.TERMINAL:
            raise HTTPException(403, "You are not eligible for this round yet")
        eff = await C.effective_decision(pid, prev_rid, prev_latest.get("shortlisted"))
        if eff != "shortlisted":
            raise HTTPException(403, "You are not eligible for this round yet")

    # per-participation attempt count for this round
    part_existing = await db.at_attempts.find(
        {"campaign_id": cid, "round_id": rid, "candidate_id": candid, "participation_id": pid}).to_list(100)
    if retake:
        attempt_number = retake.get("new_attempt_number") or ((max((a.get("attempt_number", 1) for a in part_existing), default=1)) + 1)
    elif part_existing:
        raise HTTPException(403, "You have already attempted this round. A new attempt needs admin approval.")
    else:
        attempt_number = 1

    # IST test-date gate — a round may only START on the assigned date
    if retake and C.valid_date_str(retake.get("test_date")):
        test_date = C.valid_date_str(retake.get("test_date"))
    else:
        test_date = participation.get("test_date")
    if not test_date:
        raise HTTPException(403, "No test date has been assigned yet. Please contact the administrator.")
    today = C.ist_today_str()
    if today < test_date:
        raise HTTPException(403, f"Your assessment is scheduled for {test_date} (IST). You cannot start before this date.")
    if today > test_date:
        raise HTTPException(403, f"Your scheduled test date ({test_date} IST) has passed. Please contact the administrator.")

    # allocate BEFORE consuming any authorization so a shortage never burns it
    questions = await C.allocate_questions(rnd, cid, candid)  # may raise 409 shortage

    await _commit_participation(db, participation, part_authz)
    if retake:
        consumed = await db.at_retakes.find_one_and_update(
            {"_id": retake["_id"], "consumed": False},
            {"$set": {"consumed": True, "consumed_at": C.now_utc(), "participation_id": pid}})
        if not consumed:
            raise HTTPException(409, "This retake authorization was already used.")

    started = C.now_utc()
    duration = int(rnd.get("duration_minutes", 30)) * 60
    doc = {
        "campaign_id": cid, "round_id": rid, "candidate_id": candid,
        "participation_id": pid, "participation_number": participation.get("participation_number", 1),
        "attempt_number": attempt_number, "status": "in_progress",
        "started_at": started, "deadline_at": started + timedelta(seconds=duration),
        "duration_seconds_allowed": duration,
        "questions": questions, "answers": {},
        "activity_enforced": bool(rnd.get("activity_enforcement", True)),
        "inactivity_threshold": int(rnd.get("inactivity_threshold_seconds", 5)),
        "inactivity_start": None,
        "shortlist_threshold": int(rnd.get("shortlist_threshold", 0)),
        "round_snapshot": {"name": rnd.get("name"), "version": rnd.get("version", 1)},
        "created_at": started, "updated_at": started,
    }
    try:
        res = await db.at_attempts.insert_one(doc)
    except DuplicateKeyError:
        again = await db.at_attempts.find_one({"campaign_id": cid, "round_id": rid, "candidate_id": candid, "status": "in_progress"})
        if again:
            return _attempt_state(again)
        raise HTTPException(409, "Could not start attempt. Please refresh.")
    doc["_id"] = res.inserted_id
    from .recording import link_session_to_attempt
    await link_session_to_attempt(candid, rid, C.sid(res.inserted_id), attempt_number)
    return _attempt_state(doc)


async def _get_live_attempt(db, aid: str, candid: str) -> Dict[str, Any]:
    a = await db.at_attempts.find_one({"_id": C.oid(aid)})
    if not a or a.get("candidate_id") != candid:
        raise HTTPException(404, "Attempt not found")
    return await C.maybe_expire(a)


@candidate_router.get("/candidate/attempts/{aid}")
async def get_candidate_attempt(aid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    a = await _get_live_attempt(db, aid, C.sid(cand["_id"]))
    return _attempt_state(a)


@candidate_router.post("/candidate/attempts/{aid}/answer")
async def save_answer(aid: str, body: AnswerIn, request: Request):
    db, cand, camp = await _load_ctx(request)
    a = await _get_live_attempt(db, aid, C.sid(cand["_id"]))
    if a.get("status") != "in_progress":
        raise HTTPException(409, "This attempt is already finalized")
    valid_ids = {q["q_id"] for q in a.get("questions", [])}
    if body.q_id not in valid_ids:
        raise HTTPException(400, "Unknown question")
    ans = {"updated_at": C.iso(C.now_utc())}
    q = next(q for q in a["questions"] if q["q_id"] == body.q_id)
    # out-of-order / delayed save protection: ignore a save that is older than
    # the one already stored for this question.
    if body.client_ts is not None:
        prev = (a.get("answers") or {}).get(body.q_id) or {}
        prev_ts = prev.get("client_ts")
        if prev_ts is not None and float(body.client_ts) < float(prev_ts):
            return {"ok": True, "saved": False, "stale": True}
        ans["client_ts"] = float(body.client_ts)
    if q["type"] == "mcq":
        if body.selected_option_id is not None:
            if body.selected_option_id not in {o["id"] for o in q.get("options", [])}:
                raise HTTPException(400, "Invalid option")
        ans["selected_option_id"] = body.selected_option_id
    else:
        ans["text"] = body.text
    await db.at_attempts.update_one({"_id": a["_id"], "status": "in_progress"},
                                    {"$set": {f"answers.{body.q_id}": ans, "updated_at": C.now_utc()}})
    return {"ok": True, "saved": True}


@candidate_router.get("/candidate/attempts/{aid}/summary")
async def attempt_summary(aid: str, request: Request):
    """Pre-submission summary: answered / unanswered counts (no answer keys)."""
    db, cand, camp = await _load_ctx(request)
    a = await _get_live_attempt(db, aid, C.sid(cand["_id"]))
    answers = a.get("answers", {}) or {}
    items = []
    answered = 0
    for q in a.get("questions", []):
        av = answers.get(q["q_id"]) or {}
        is_ans = bool(av.get("selected_option_id") or (av.get("text") not in (None, "")))
        if is_ans:
            answered += 1
        items.append({"q_id": q["q_id"], "number": q["display_order"],
                      "category": q.get("category", ""), "answered": is_ans})
    total = len(a.get("questions", []))
    return {"total": total, "answered": answered, "unanswered": total - answered, "items": items}


@candidate_router.get("/public/preview/{token}")
async def public_preview(token: str, request: Request):
    """Secure, tokenized read-only preview of a round. Creates no attempt,
    stores nothing, and returns no answer keys."""
    if not C.ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Not found")
    payload = C.decode_preview_token(token)
    db = C.get_db()
    rid = payload.get("rid")
    if not rid:
        raise HTTPException(404, "Preview not found")
    rnd = await db.at_rounds.find_one({"_id": C.oid(rid)})
    if not rnd:
        raise HTTPException(404, "Round not found")
    data = await C.preview_questions(rnd)
    return {
        "preview": True,
        "round": {"id": rid, "name": rnd.get("name"), "instructions": rnd.get("instructions", ""),
                  "duration_minutes": rnd.get("duration_minutes"), "max_questions": rnd.get("max_questions"),
                  "activity_enforcement": rnd.get("activity_enforcement", True),
                  "inactivity_threshold_seconds": rnd.get("inactivity_threshold_seconds", 5)},
        **data,
    }


@candidate_router.post("/candidate/attempts/{aid}/activity")
async def report_activity(aid: str, body: ActivityIn, request: Request):
    db, cand, camp = await _load_ctx(request)
    a = await _get_live_attempt(db, aid, C.sid(cand["_id"]))
    if a.get("status") != "in_progress":
        return {"status": a.get("status"), "auto_submitted": a.get("status") == "auto_submitted_inactive"}
    enforced = a.get("activity_enforced", False)
    threshold = int(a.get("inactivity_threshold", 5))
    now = C.now_utc()
    ev = body.event
    if ev in ("hidden", "blur"):
        if not a.get("inactivity_start"):
            await db.at_attempts.update_one({"_id": a["_id"]}, {"$set": {"inactivity_start": now}})
        return {"status": "in_progress", "auto_submitted": False}
    if ev in ("visible", "focus"):
        ina = C.parse_dt(a.get("inactivity_start"))
        if not ina:
            return {"status": "in_progress", "auto_submitted": False}
        dur = (now - ina).total_seconds()
        await db.at_attempts.update_one({"_id": a["_id"]}, {"$set": {"inactivity_start": None}})
        outcome = "returned"
        auto = False
        if enforced and dur > threshold:
            outcome = "auto_submitted"
            auto = True
        await db.at_incidents.insert_one({
            "attempt_id": aid, "campaign_id": a["campaign_id"], "round_id": a["round_id"],
            "candidate_id": a["candidate_id"], "event_type": "focus_loss",
            "detected_at": now, "inactivity_start": ina, "return_at": now,
            "duration_seconds": int(dur), "threshold": threshold, "outcome": outcome,
            "source": "browser_visibility",
            "submission_reason": "AUTO_SUBMITTED_SCREEN_INACTIVE" if auto else None,
        })
        if auto:
            fa = await db.at_attempts.find_one({"_id": a["_id"]})
            fa = await C.finalize_attempt(fa, "inactive")
            await C.log_review("inactivity_auto_submit", a["campaign_id"], candidate_id=a["candidate_id"],
                               round_id=a["round_id"], attempt_id=aid, severity="warning",
                               detail=f"Auto-submitted: left screen for {int(dur)}s (threshold {threshold}s).")
            return {"status": fa.get("status"), "auto_submitted": True}
        return {"status": "in_progress", "auto_submitted": False, "away_seconds": int(dur)}
    raise HTTPException(400, "Unknown event")


async def _sync_participation(db, cid: str, candid: str, pid: Optional[str]):
    """Mark a participation completed once its final round is terminal, or as
    soon as a round ends not-shortlisted (candidate cannot progress)."""
    if not pid:
        return
    p = await db.at_participations.find_one({"_id": C.oid(pid)})
    if not p or p.get("status") == "completed":
        return
    rounds = await _published_rounds(db, cid)
    status = "completed"
    for r in rounds:
        a = await db.at_attempts.find_one(
            {"participation_id": pid, "round_id": C.sid(r["_id"])}, sort=[("attempt_number", -1)])
        if not a or a.get("status") not in C.TERMINAL:
            status = "in_progress"
            break
        if a.get("shortlisted") is False:
            status = "completed"
            break
    if status == "completed":
        await db.at_participations.update_one(
            {"_id": p["_id"]}, {"$set": {"status": "completed", "completed_at": C.now_utc()}})


@candidate_router.post("/candidate/attempts/{aid}/submit")
async def submit_attempt(aid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    a = await _get_live_attempt(db, aid, C.sid(cand["_id"]))
    if a.get("status") != "in_progress":
        # already finalized (e.g. timer/inactivity) — return its state
        await _sync_participation(db, C.sid(camp["_id"]), C.sid(cand["_id"]), a.get("participation_id"))
        return {"ok": True, **(await _result(db, a))}
    fa = await C.finalize_attempt(a, "submitted")
    await _sync_participation(db, C.sid(camp["_id"]), C.sid(cand["_id"]), fa.get("participation_id"))
    return {"ok": True, **(await _result(db, fa))}


NEUTRAL_DONE = "Thank you for completing your assessment. Your responses have been submitted successfully."
NEUTRAL_NEXT = "Your next assessment round is available."


async def _result(db, a: Dict[str, Any]) -> Dict[str, Any]:
    """Candidate-facing submission acknowledgement. Never exposes score,
    percentage, correct answers, shortlist threshold or the shortlist/reject
    decision — only a neutral acknowledgement."""
    return {
        "attempt_id": C.sid(a["_id"]),
        "submitted": True,
        "status": "submitted",
        "message": NEUTRAL_DONE,
    }


@candidate_router.get("/candidate/rounds/{rid}/result")
async def round_result(rid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    cid = C.sid(camp["_id"])
    candid = C.sid(cand["_id"])
    # attempt_number restarts per participation -> tie-break on _id (newest attempt)
    a = await db.at_attempts.find_one({"campaign_id": cid, "round_id": rid, "candidate_id": candid},
                                      sort=[("_id", -1)])
    if not a:
        raise HTTPException(404, "No attempt found")
    a = await C.maybe_expire(a)
    await _sync_participation(db, cid, candid, a.get("participation_id"))
    res = await _result(db, a)
    # next-round availability is decided server-side from the EFFECTIVE decision;
    # the mere existence of a Continue action is allowed, but no score/decision is shown.
    rounds = await _published_rounds(db, cid)
    idx = next((i for i, r in enumerate(rounds) if C.sid(r["_id"]) == rid), None)
    eff = await C.effective_decision(a.get("participation_id"), rid, a.get("shortlisted"))
    has_next = (idx is not None and (idx + 1) < len(rounds) and eff == "shortlisted"
                and a.get("status") in C.TERMINAL)
    rnd = await db.at_rounds.find_one({"_id": C.oid(rid)}) or {}
    res["has_next_round"] = bool(has_next)
    res["continue_label"] = rnd.get("continue_label", "Continue to Next Round")
    res["final_label"] = rnd.get("final_label", "Finish")
    if has_next:
        res["message"] = NEUTRAL_NEXT
        res["next_round"] = {"id": C.sid(rounds[idx + 1]["_id"]), "name": rounds[idx + 1].get("name")}
    return res
