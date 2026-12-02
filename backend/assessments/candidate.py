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

from . import common as C

candidate_router = APIRouter(prefix="/api/assess", tags=["AssessmentCandidate"])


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
    method = c.get("login_method", "password")
    GENERIC = "Invalid credentials. Please check your details and try again."

    if not cand:
        raise HTTPException(401, GENERIC)

    if method == "phone":
        if C.norm_phone(body.phone) != C.norm_phone(cand.get("phone")):
            raise HTTPException(401, GENERIC)
    elif method == "password":
        if not body.password or not C.verify_password(body.password, cand.get("password_hash", "")):
            raise HTTPException(401, GENERIC)
    elif method == "otp":
        rec = await db.at_otps.find_one({"campaign_id": body.campaign_id, "email": email})
        if not rec or not body.otp:
            raise HTTPException(401, GENERIC)
        if rec.get("attempts", 0) >= 5:
            raise HTTPException(429, "Too many incorrect codes. Please request a new one.")
        if C.now_utc().timestamp() > rec.get("expires_at", 0):
            raise HTTPException(401, "The code has expired. Please request a new one.")
        if str(body.otp).strip() != rec.get("code"):
            await db.at_otps.update_one({"_id": rec["_id"]}, {"$inc": {"attempts": 1}})
            raise HTTPException(401, GENERIC)
        await db.at_otps.delete_one({"_id": rec["_id"]})   # single-use (replay prevention)
    else:
        raise HTTPException(400, "Unsupported login method")

    token = C.issue_candidate_token(C.sid(cand["_id"]), body.campaign_id)
    return {"token": token, "candidate": {"id": C.sid(cand["_id"]), "name": cand.get("name"),
                                          "email": cand.get("email")},
            "campaign": {"id": body.campaign_id, "name": c.get("name")}}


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
    return {
        "candidate": {"id": C.sid(cand["_id"]), "name": cand.get("name"), "email": cand.get("email")},
        "campaign": {"id": cid, "name": camp.get("name"), "description": camp.get("description", ""),
                     "job_role": camp.get("job_role", ""), "general_instructions": camp.get("general_instructions", ""),
                     "form_fields": form_fields},
        "form_submitted": bool(form),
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


@candidate_router.get("/candidate/rounds")
async def candidate_rounds(request: Request):
    db, cand, camp = await _load_ctx(request)
    cid = C.sid(camp["_id"])
    candid = C.sid(cand["_id"])
    form = await db.at_form_responses.find_one({"campaign_id": cid, "candidate_id": candid})
    form_fields = await _first_round_form(db, cid)
    form_ok = _form_ok(form_fields, form)
    rounds = await _published_rounds(db, cid)
    out = []
    prev_ok = True  # first round gated only by form
    for idx, r in enumerate(rounds):
        rid = C.sid(r["_id"])
        attempts = await db.at_attempts.find({"campaign_id": cid, "round_id": rid, "candidate_id": candid}).sort("attempt_number", -1).to_list(100)
        latest = None
        if attempts:
            latest = await C.maybe_expire(attempts[0])
        retake = await db.at_retakes.find_one({"campaign_id": cid, "round_id": rid, "candidate_id": candid, "consumed": False})
        shortlisted = None
        active_attempt_id = None
        if latest and latest.get("status") == "in_progress":
            state = "in_progress"
            active_attempt_id = C.sid(latest["_id"])
        elif latest and latest.get("status") in C.TERMINAL:
            shortlisted = latest.get("shortlisted")
            state = "retake_available" if retake else "completed"
        elif idx > 0 and not prev_ok:
            state = "locked"
        elif not form_ok:
            state = "needs_form"
        else:
            state = "available"
        out.append({
            "id": rid, "name": r.get("name"), "description": r.get("description", ""),
            "instructions": r.get("instructions", ""), "order": idx + 1,
            "duration_minutes": r.get("duration_minutes"),
            "max_questions": r.get("max_questions"),
            "activity_enforcement": r.get("activity_enforcement", True),
            "inactivity_threshold_seconds": r.get("inactivity_threshold_seconds", 5),
            "has_next_round": r.get("has_next_round", False) or (idx + 1 < len(rounds)),
            "state": state, "shortlisted": shortlisted,
            "active_attempt_id": active_attempt_id,
            "shortlist_message": r.get("shortlist_message", ""),
            "not_shortlisted_message": r.get("not_shortlisted_message", ""),
            "score": latest.get("score") if latest else None,
            "max_score": latest.get("max_score") if latest else None,
        })
        # next round unlocks only if this round completed AND shortlisted
        prev_ok = bool(latest and latest.get("status") in C.TERMINAL and latest.get("shortlisted"))
    return {"rounds": out}


def _attempt_state(a: Dict[str, Any]) -> Dict[str, Any]:
    deadline = C.parse_dt(a.get("deadline_at"))
    remaining = 0
    if deadline:
        remaining = max(0, int((deadline - C.now_utc()).total_seconds()))
    answers = a.get("answers", {}) or {}
    return {
        "id": C.sid(a["_id"]),
        "round_id": a.get("round_id"),
        "status": a.get("status"),
        "attempt_number": a.get("attempt_number"),
        "remaining_seconds": remaining if a.get("status") == "in_progress" else 0,
        "duration_seconds": a.get("duration_seconds_allowed"),
        "activity_enforced": a.get("activity_enforced", False),
        "inactivity_threshold": a.get("inactivity_threshold", 5),
        "questions": [C.question_for_candidate(q, answers.get(q["q_id"])) for q in a.get("questions", [])],
        "score": a.get("score"), "max_score": a.get("max_score"),
        "shortlisted": a.get("shortlisted"),
        "submission_reason": a.get("submission_reason"),
    }


@candidate_router.post("/candidate/rounds/{rid}/start")
async def start_round(rid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    await _assert_open(db, camp)
    cid = C.sid(camp["_id"])
    candid = C.sid(cand["_id"])
    rnd = await db.at_rounds.find_one({"_id": C.oid(rid), "status": "published", "active": True})
    if not rnd or rid not in ((camp.get("round_ids")) or []):
        raise HTTPException(404, "Round not available")
    form = await db.at_form_responses.find_one({"campaign_id": cid, "candidate_id": candid})
    form_fields = await _first_round_form(db, cid)
    if not _form_ok(form_fields, form):
        raise HTTPException(400, "Please complete the registration form first")

    # resume active attempt (idempotent)
    active = await db.at_attempts.find_one({"campaign_id": cid, "round_id": rid, "candidate_id": candid, "status": "in_progress"})
    if active:
        active = await C.maybe_expire(active)
        if active.get("status") == "in_progress":
            return _attempt_state(active)

    # eligibility: prior rounds must be completed+shortlisted
    rounds = await _published_rounds(db, cid)
    idx = next((i for i, r in enumerate(rounds) if C.sid(r["_id"]) == rid), None)
    if idx is None:
        raise HTTPException(404, "Round not available")
    if idx > 0:
        prev = rounds[idx - 1]
        prev_latest = await db.at_attempts.find_one(
            {"campaign_id": cid, "round_id": C.sid(prev["_id"]), "candidate_id": candid},
            sort=[("attempt_number", -1)])
        if not prev_latest or prev_latest.get("status") not in C.TERMINAL or not prev_latest.get("shortlisted"):
            raise HTTPException(403, "You are not eligible for this round yet")

    # attempt-count enforcement (allocate BEFORE consuming the retake so a
    # question shortage doesn't burn the authorization)
    existing = await db.at_attempts.find({"campaign_id": cid, "round_id": rid, "candidate_id": candid}).to_list(100)
    retake = None
    if existing:
        retake = await db.at_retakes.find_one(
            {"campaign_id": cid, "round_id": rid, "candidate_id": candid, "consumed": False})
        if not retake:
            raise HTTPException(403, "You have already attempted this round. A new attempt needs admin approval.")
        attempt_number = retake.get("new_attempt_number") or (max(a.get("attempt_number", 1) for a in existing) + 1)
    else:
        attempt_number = 1

    questions = await C.allocate_questions(rnd, cid, candid)  # may raise 409 shortage (before consuming)

    if retake:
        consumed = await db.at_retakes.find_one_and_update(
            {"_id": retake["_id"], "consumed": False},
            {"$set": {"consumed": True, "consumed_at": C.now_utc()}})
        if not consumed:
            raise HTTPException(409, "This retake authorization was already used.")

    started = C.now_utc()
    duration = int(rnd.get("duration_minutes", 30)) * 60
    doc = {
        "campaign_id": cid, "round_id": rid, "candidate_id": candid,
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
            return {"status": fa.get("status"), "auto_submitted": True}
        return {"status": "in_progress", "auto_submitted": False, "away_seconds": int(dur)}
    raise HTTPException(400, "Unknown event")


@candidate_router.post("/candidate/attempts/{aid}/submit")
async def submit_attempt(aid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    a = await _get_live_attempt(db, aid, C.sid(cand["_id"]))
    if a.get("status") != "in_progress":
        # already finalized (e.g. timer/inactivity) — return its state
        return {"ok": True, **(await _result(db, a))}
    fa = await C.finalize_attempt(a, "submitted")
    return {"ok": True, **(await _result(db, fa))}


async def _result(db, a: Dict[str, Any]) -> Dict[str, Any]:
    rnd = await db.at_rounds.find_one({"_id": C.oid(a["round_id"])})
    shortlisted = a.get("shortlisted")
    msg = ""
    if rnd:
        msg = rnd.get("shortlist_message") if shortlisted else rnd.get("not_shortlisted_message")
    return {
        "attempt_id": C.sid(a["_id"]),
        "status": a.get("status"), "submission_reason": a.get("submission_reason"),
        "score": a.get("score"), "max_score": a.get("max_score"), "percentage": a.get("percentage"),
        "shortlisted": shortlisted, "message": msg,
    }


@candidate_router.get("/candidate/rounds/{rid}/result")
async def round_result(rid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    cid = C.sid(camp["_id"])
    candid = C.sid(cand["_id"])
    a = await db.at_attempts.find_one({"campaign_id": cid, "round_id": rid, "candidate_id": candid},
                                      sort=[("attempt_number", -1)])
    if not a:
        raise HTTPException(404, "No attempt found")
    a = await C.maybe_expire(a)
    res = await _result(db, a)
    # next round availability
    rounds = await _published_rounds(db, cid)
    idx = next((i for i, r in enumerate(rounds) if C.sid(r["_id"]) == rid), None)
    has_next = idx is not None and (idx + 1) < len(rounds)
    res["has_next_round"] = bool(has_next and res.get("shortlisted"))
    rnd = await db.at_rounds.find_one({"_id": C.oid(rid)}) or {}
    res["continue_label"] = rnd.get("continue_label", "Continue to Next Round")
    res["final_label"] = rnd.get("final_label", "Finish")
    if res["has_next_round"]:
        res["next_round"] = {"id": C.sid(rounds[idx + 1]["_id"]), "name": rounds[idx + 1].get("name")}
    else:
        # passed the final round → show the completion/thank-you message
        if res.get("shortlisted"):
            res["message"] = rnd.get("thank_you_message") or res.get("message")
    return res
