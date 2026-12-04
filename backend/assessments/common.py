"""Shared state, helpers and background worker for the assessment module."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import random
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import jwt
from bson import ObjectId
from fastapi import HTTPException, Request
import bcrypt

log = logging.getLogger("assessments")

# Fail-safe default: when the env var is ABSENT the module stays DISABLED, so a
# production environment that never sets it can never silently enable assessments.
# Development enables it explicitly via backend/.env (ASSESSMENTS_ENABLED="true").
ASSESSMENTS_ENABLED = os.environ.get("ASSESSMENTS_ENABLED", "false").lower() == "true"
_JWT_SECRET = os.environ.get("JWT_SECRET", "")
_JWT_ALG = "HS256"
_CAND_TOKEN_HOURS = 8

# Module-level handles set by init_assessments()
_db = None
_admin_auth = None  # async fn(request) -> admin username


def init_assessments(db, admin_auth_fn):
    global _db, _admin_auth
    _db = db
    _admin_auth = admin_auth_fn


def get_db():
    return _db


async def require_admin(request: Request) -> str:
    if not ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Assessment module is disabled")
    return await _admin_auth(request)


# ─────────────────────────── time helpers ───────────────────────────
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: Optional[datetime]) -> Optional[str]:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def parse_dt(v) -> Optional[datetime]:
    if not v:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        s = str(v).replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


IST = timezone(timedelta(hours=5, minutes=30))


def to_ist(dt: Optional[datetime]) -> Optional[str]:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")


def ist_today_str() -> str:
    """Current calendar date in Asia/Kolkata as YYYY-MM-DD."""
    return now_utc().astimezone(IST).strftime("%Y-%m-%d")


def ist_date_str(dt: Optional[datetime]) -> Optional[str]:
    d = parse_dt(dt)
    return d.astimezone(IST).strftime("%Y-%m-%d") if d else None


def valid_date_str(v) -> Optional[str]:
    """Accept 'YYYY-MM-DD' (IST calendar date). Returns normalised string or None."""
    if not v:
        return None
    try:
        d = datetime.strptime(str(v).strip()[:10], "%Y-%m-%d")
        return d.strftime("%Y-%m-%d")
    except Exception:
        return None


def base_url() -> str:
    """Canonical public base URL from configured env (no trailing slash)."""
    b = os.environ.get("PUBLIC_BASE_URL") or os.environ.get("FRONTEND_URL") or ""
    return b.rstrip("/")


# ─────────────────────────── id helpers ───────────────────────────
def oid(v) -> ObjectId:
    try:
        return v if isinstance(v, ObjectId) else ObjectId(str(v))
    except Exception:
        raise HTTPException(400, "Invalid id")


def sid(v) -> str:
    return str(v)


def new_logical_id() -> str:
    return uuid.uuid4().hex


async def resolve_campaign(db, id_or_slug: str):
    """Resolve a campaign by Mongo ObjectId OR human-readable slug. Preserves the
    existing ID-based links while enabling readable /assessment/{slug} URLs."""
    if not id_or_slug:
        return None
    try:
        c = await db.at_campaigns.find_one({"_id": ObjectId(str(id_or_slug))})
        if c:
            return c
    except Exception:
        pass
    return await db.at_campaigns.find_one({"slug": str(id_or_slug).strip().lower()})


def norm_email(v) -> str:
    return (v or "").strip().lower()


def norm_phone(v) -> str:
    digits = re.sub(r"\D", "", str(v or ""))
    return digits[-10:] if len(digits) >= 10 else digits


async def identity_conflicts(email_norm: str, phone_norm: str):
    """Global duplicate-identity check across ALL assessment candidates (every
    campaign, including archived). Returns [{fields:[...], candidate:{...}}] for
    each existing candidate whose normalized email OR phone matches."""
    clauses = []
    if email_norm:
        clauses.append({"email": email_norm})
    if phone_norm:
        clauses.append({"phone": phone_norm})
    if not clauses:
        return []
    out = []
    async for c in _db.at_candidates.find({"$or": clauses}):
        fields = []
        if email_norm and c.get("email") == email_norm:
            fields.append("email")
        if phone_norm and c.get("phone") == phone_norm:
            fields.append("phone")
        if not fields:
            continue
        out.append({"fields": fields,
                    "candidate": {"id": sid(c["_id"]), "name": c.get("name", ""),
                                  "email": c.get("email", ""), "phone": c.get("phone", ""),
                                  "campaign_id": c.get("campaign_id"), "archived": bool(c.get("archived"))}})
    return out


# ─────────────────────────── candidate auth tokens ───────────────────────────
def issue_candidate_token(candidate_id: str, campaign_id: str) -> str:
    payload = {
        "cid": candidate_id,
        "camp": campaign_id,
        "type": "assess_candidate",
        "exp": now_utc() + timedelta(hours=_CAND_TOKEN_HOURS),
    }
    return jwt.encode(payload, _JWT_SECRET, algorithm=_JWT_ALG)


def issue_preview_token(round_id: Optional[str], campaign_id: Optional[str]) -> str:
    payload = {
        "rid": round_id, "camp": campaign_id, "type": "assess_preview",
        "exp": now_utc() + timedelta(hours=24),
    }
    return jwt.encode(payload, _JWT_SECRET, algorithm=_JWT_ALG)


def decode_preview_token(token: str) -> Dict[str, Any]:
    try:
        payload = jwt.decode(token, _JWT_SECRET, algorithms=[_JWT_ALG])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Preview link has expired")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid preview link")
    if payload.get("type") != "assess_preview":
        raise HTTPException(401, "Invalid preview link")
    return payload


async def require_candidate(request: Request) -> Dict[str, str]:
    if not ASSESSMENTS_ENABLED:
        raise HTTPException(404, "Assessment module is disabled")
    token = None
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:]
    if not token:
        token = request.cookies.get("assess_candidate_token")
    if not token:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = jwt.decode(token, _JWT_SECRET, algorithms=[_JWT_ALG])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Session expired")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid session")
    if payload.get("type") != "assess_candidate":
        raise HTTPException(401, "Invalid session")
    return {"candidate_id": payload["cid"], "campaign_id": payload["camp"]}


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode("utf-8")[:72], (hashed or "").encode("utf-8"))
    except Exception:
        return False


def gen_password(n: int = 8) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789abcdefghijkmnpqrstuvwxyz"
    return "".join(secrets.choice(alphabet) for _ in range(n))


# ─────────────────────────── rate limiting (login/otp) ───────────────────────────
async def check_rate_limit(key: str, limit: int, window_sec: int) -> None:
    """Simple MongoDB-backed fixed-window limiter."""
    coll = _db.at_rate_limits
    cutoff = now_utc() - timedelta(seconds=window_sec)
    await coll.delete_many({"ts": {"$lt": cutoff}})
    count = await coll.count_documents({"key": key, "ts": {"$gte": cutoff}})
    if count >= limit:
        raise HTTPException(429, "Too many attempts. Please wait and try again.")
    await coll.insert_one({"key": key, "ts": now_utc()})


# ─────────────────────────── scoring ───────────────────────────
def score_answer(question: Dict[str, Any], answer: Optional[Dict[str, Any]]) -> int:
    """Fully-automatic, exact-match scoring. 1 mark per question, else 0."""
    if not answer:
        return 0
    qtype = question.get("type")
    if qtype == "mcq":
        sel = answer.get("selected_option_id")
        return 1 if sel and sel == question.get("_correct_option_id") else 0
    # non-MCQ — case-sensitive EXACT match, no trim/normalise
    typed = answer.get("text")
    if typed is None:
        return 0
    return 1 if str(typed) == str(question.get("_correct_answer", "")) else 0


def finalize_scoring(attempt: Dict[str, Any]) -> Dict[str, Any]:
    questions = attempt.get("questions", [])
    answers = attempt.get("answers", {}) or {}
    total = 0
    for q in questions:
        total += score_answer(q, answers.get(q["q_id"]))
    max_score = len(questions)
    pct = round((total / max_score) * 100, 2) if max_score else 0.0
    return {"score": total, "max_score": max_score, "percentage": pct}


# ─────────────────────────── question allocation ───────────────────────────
async def seen_logical_ids(campaign_id: str, candidate_id: str) -> set:
    """All logical question IDs ever allocated to this candidate in the
    campaign (across every round & attempt) — the no-repeat ledger."""
    seen = set()
    cursor = _db.at_attempts.find(
        {"campaign_id": campaign_id, "candidate_id": candidate_id},
        {"questions.logical_id": 1},
    )
    async for a in cursor:
        for q in a.get("questions", []):
            if q.get("logical_id"):
                seen.add(q["logical_id"])
    return seen


async def allocate_questions(round_doc: Dict[str, Any], campaign_id: str,
                             candidate_id: str) -> List[Dict[str, Any]]:
    """Atomically pick the question snapshot for a new attempt, honouring
    category quotas and the per-candidate no-repeat ledger. Raises 409 with
    a precise shortage message when not enough unseen questions remain."""
    seen = await seen_logical_ids(campaign_id, candidate_id)
    quotas = round_doc.get("category_quotas") or []
    max_q = int(round_doc.get("max_questions") or 0)

    async def _pool(category: Optional[str]) -> List[Dict[str, Any]]:
        q = {"round_id": sid(round_doc["_id"]), "active": True}
        if category:
            q["category"] = category
        docs = await _db.at_questions.find(q).to_list(length=100000)
        return [d for d in docs if d.get("logical_id") not in seen]

    picks: List[Dict[str, Any]] = []
    if quotas:
        shortages = []
        for item in quotas:
            cat = item.get("category")
            need = int(item.get("count") or 0)
            if need <= 0:
                continue
            avail = await _pool(cat)
            if len(avail) < need:
                shortages.append(f"'{cat}': need {need}, only {len(avail)} unseen available")
                continue
            picks.extend(random.sample(avail, need))
        if shortages:
            await log_review("question_shortage", campaign_id, candidate_id=candidate_id,
                             round_id=sid(round_doc["_id"]), severity="warning",
                             detail="Insufficient unseen questions: " + "; ".join(shortages))
            raise HTTPException(409, "Not enough unseen questions to start this attempt — "
                                     + "; ".join(shortages)
                                     + ". Add more questions to the affected categories.")
    else:
        avail = await _pool(None)
        if len(avail) < max_q:
            await log_review("question_shortage", campaign_id, candidate_id=candidate_id,
                             round_id=sid(round_doc["_id"]), severity="warning",
                             detail=f"Insufficient unseen questions: need {max_q}, only {len(avail)} unseen.")
            raise HTTPException(409, f"Not enough unseen questions to start this attempt — "
                                     f"need {max_q}, only {len(avail)} unseen available. "
                                     f"Add {max_q - len(avail)} more questions.")
        picks = random.sample(avail, max_q)

    if round_doc.get("shuffle_questions"):
        random.shuffle(picks)

    snapshot = []
    for idx, q in enumerate(picks):
        options = q.get("options") or []
        if q.get("type") == "mcq" and round_doc.get("shuffle_options"):
            options = options[:]
            random.shuffle(options)
        snapshot.append({
            "q_id": q.get("logical_id"),            # candidate-facing stable id for answers
            "logical_id": q.get("logical_id"),
            "question_version": int(q.get("version") or 1),
            "source_id": sid(q["_id"]),
            "type": q.get("type"),
            "category": q.get("category") or "",
            "text": q.get("text") or "",
            "image_url": q.get("image_url") or "",
            "options": [{"id": o.get("id"), "text": o.get("text"), "image_url": o.get("image_url", "")}
                        for o in options],
            "marks": 1,
            "display_order": idx + 1,
            # Protected answer key — stripped before any candidate serialization.
            "_correct_option_id": q.get("correct_option_id"),
            "_correct_answer": q.get("correct_answer"),
        })
    return snapshot


# ─────────────────────────── serialization ───────────────────────────
def question_for_candidate(q: Dict[str, Any], answer: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = {
        "q_id": q["q_id"],
        "number": q["display_order"],
        "type": q["type"],
        "category": q.get("category", ""),
        "text": q["text"],
        "image_url": q.get("image_url", ""),
        "options": [{"id": o["id"], "text": o["text"], "image_url": o.get("image_url", "")}
                    for o in q.get("options", [])],
        "answer": None,
    }
    if answer:
        if q["type"] == "mcq":
            out["answer"] = {"selected_option_id": answer.get("selected_option_id")}
        else:
            out["answer"] = {"text": answer.get("text")}
    return out


def question_for_admin_review(q: Dict[str, Any], answer: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = {
        "q_id": q["q_id"],
        "logical_id": q.get("logical_id"),
        "number": q["display_order"],
        "category": q.get("category", ""),
        "type": q["type"],
        "text": q["text"],
        "image_url": q.get("image_url", ""),
        "options": [{"id": o["id"], "text": o["text"]} for o in q.get("options", [])],
        "correct_option_id": q.get("_correct_option_id"),
        "correct_answer": q.get("_correct_answer"),
        "marks": q.get("marks", 1),
        "answered": False,
        "candidate_selected_option_id": None,
        "candidate_text": None,
        "awarded": 0,
    }
    if answer:
        if q["type"] == "mcq":
            out["candidate_selected_option_id"] = answer.get("selected_option_id")
            out["answered"] = answer.get("selected_option_id") is not None
        else:
            out["candidate_text"] = answer.get("text")
            out["answered"] = answer.get("text") is not None
    out["awarded"] = score_answer(q, answer)
    return out


# ─────────────────────────── finalization ───────────────────────────
TERMINAL = {"submitted", "auto_submitted_time", "auto_submitted_inactive", "abandoned"}


async def finalize_attempt(attempt: Dict[str, Any], reason: str) -> Dict[str, Any]:
    """Idempotent, race-safe finalization. Flips status atomically FIRST so
    no late /answer write can slip in, THEN scores the returned document."""
    if attempt.get("status") in TERMINAL:
        return attempt
    start = parse_dt(attempt.get("started_at"))
    ended = now_utc()
    time_taken = int((ended - start).total_seconds()) if start else 0
    allowed = int(attempt.get("duration_seconds_allowed") or 0)
    remaining = max(0, allowed - time_taken)
    status = {"submitted": "submitted", "time": "auto_submitted_time",
              "inactive": "auto_submitted_inactive", "abandoned": "abandoned"}.get(reason, "submitted")
    reason_code = {"submitted": "SUBMITTED", "time": "TIME_EXPIRED",
                   "inactive": "AUTO_SUBMITTED_SCREEN_INACTIVE", "abandoned": "ABANDONED"}.get(reason, "SUBMITTED")
    # Step 1 — atomic status flip (closes the answer window).
    locked = await _db.at_attempts.find_one_and_update(
        {"_id": attempt["_id"], "status": {"$nin": list(TERMINAL)}},
        {"$set": {"status": status, "submission_reason": reason_code, "submitted_at": ended,
                  "time_taken_seconds": time_taken, "remaining_seconds": remaining, "updated_at": ended}},
        return_document=True,
    )
    if not locked:
        return await _db.at_attempts.find_one({"_id": attempt["_id"]}) or attempt
    # Step 2 — score the authoritative post-flip document.
    sc = finalize_scoring(locked)
    threshold = locked.get("shortlist_threshold")
    shortlisted = sc["score"] >= int(threshold) if threshold is not None else None
    await _db.at_attempts.update_one(
        {"_id": locked["_id"]},
        {"$set": {"score": sc["score"], "max_score": sc["max_score"],
                  "percentage": sc["percentage"], "shortlisted": shortlisted}},
    )
    locked.update({"score": sc["score"], "max_score": sc["max_score"],
                   "percentage": sc["percentage"], "shortlisted": shortlisted})
    return locked


async def maybe_expire(attempt: Dict[str, Any]) -> Dict[str, Any]:
    """Lazy server-authoritative timer enforcement on read."""
    if attempt.get("status") in TERMINAL:
        return attempt
    deadline = parse_dt(attempt.get("deadline_at"))
    if deadline and now_utc() >= deadline:
        return await finalize_attempt(attempt, "time")
    return attempt


# ─────────────────────────── background sweeper ───────────────────────────
_sweeper_task = None


async def _sweep_once():
    now = now_utc()
    # 1) expire overdue in-progress attempts
    cursor = _db.at_attempts.find({"status": "in_progress"})
    async for a in cursor:
        deadline = parse_dt(a.get("deadline_at"))
        if deadline and now >= deadline:
            await finalize_attempt(a, "time")
            await log_review("time_auto_submit", a.get("campaign_id"),
                             candidate_id=a.get("candidate_id"), round_id=a.get("round_id"),
                             attempt_id=sid(a["_id"]), severity="info",
                             detail="Attempt auto-submitted: time expired.")
            continue
        # 2) screen-inactivity: an open inactivity window that exceeds threshold
        ina = parse_dt(a.get("inactivity_start"))
        if ina and a.get("activity_enforced"):
            thr = int(a.get("inactivity_threshold") or 5)
            if (now - ina).total_seconds() > thr:
                await _db.at_incidents.insert_one({
                    "attempt_id": sid(a["_id"]),
                    "campaign_id": a["campaign_id"],
                    "round_id": a["round_id"],
                    "candidate_id": a["candidate_id"],
                    "event_type": "inactivity_exceeded",
                    "detected_at": now,
                    "inactivity_start": ina,
                    "return_at": None,
                    "duration_seconds": int((now - ina).total_seconds()),
                    "threshold": thr,
                    "outcome": "auto_submitted",
                    "source": "server_sweep",
                    "submission_reason": "AUTO_SUBMITTED_SCREEN_INACTIVE",
                })
                await finalize_attempt(a, "inactive")
                await log_review("inactivity_auto_submit", a.get("campaign_id"),
                                 candidate_id=a.get("candidate_id"), round_id=a.get("round_id"),
                                 attempt_id=sid(a["_id"]), severity="warning",
                                 detail=f"Auto-submitted after {int((now - ina).total_seconds())}s away (threshold {thr}s).")


async def _sweep_loop():
    while True:
        try:
            await _sweep_once()
        except Exception:
            log.exception("assessment sweeper error")
        await asyncio.sleep(10)


async def start_sweeper():
    global _sweeper_task
    if not ASSESSMENTS_ENABLED:
        return
    if _sweeper_task is None:
        _sweeper_task = asyncio.create_task(_sweep_loop())
        log.info("assessment sweeper started")


# ─────────────────────────── indexes ───────────────────────────
async def ensure_assess_indexes():
    if not ASSESSMENTS_ENABLED or _db is None:
        return
    try:
        await _db.at_questions.create_index([("campaign_id", 1), ("category", 1), ("active", 1)])
        await _db.at_questions.create_index([("round_id", 1), ("category", 1), ("active", 1)])
        await _db.at_questions.create_index([("logical_id", 1), ("version", -1)])
        await _db.at_rounds.create_index([("campaign_id", 1), ("order", 1)])
        await _db.at_rounds.create_index([("active", 1), ("status", 1)])
        await _db.at_candidates.create_index([("campaign_id", 1), ("email", 1)], unique=True)
        await _db.at_candidates.create_index([("campaign_id", 1), ("phone", 1)])
        await _db.at_candidates.create_index([("email", 1)])
        await _db.at_candidates.create_index([("phone", 1)])
        await _db.at_recordings.create_index([("session_id", 1), ("recording_type", 1)])
        await _db.at_recordings.create_index([("candidate_id", 1), ("round_id", 1), ("status", 1)])
        await _db.at_recordings.create_index([("campaign_id", 1), ("participation_key", 1)])
        await _db.at_recordings.create_index([("attempt_id", 1)])
        await _db.at_recordings.create_index([("retention_deadline", 1)])
        # attempts unique key now includes participation_number (multi-participation support)
        try:
            await _db.at_attempts.drop_index("campaign_id_1_round_id_1_candidate_id_1_attempt_number_1")
        except Exception:
            pass
        await _db.at_attempts.create_index(
            [("campaign_id", 1), ("round_id", 1), ("candidate_id", 1),
             ("participation_number", 1), ("attempt_number", 1)],
            unique=True, name="attempt_unique_v2",
        )
        await _db.at_attempts.create_index([("participation_id", 1)])
        await _db.at_attempts.create_index([("status", 1)])
        await _db.at_attempts.create_index([("candidate_id", 1), ("campaign_id", 1)])
        await _db.at_participations.create_index(
            [("campaign_id", 1), ("candidate_id", 1), ("participation_number", 1)], unique=True)
        await _db.at_participations.create_index([("campaign_id", 1)])
        await _db.at_participations.create_index([("candidate_id", 1)])
        await _db.at_authorizations.create_index(
            [("campaign_id", 1), ("candidate_id", 1), ("type", 1), ("consumed", 1)])
        await _db.at_review_queue.create_index([("campaign_id", 1), ("resolved", 1), ("created_at", -1)])
        await _db.at_images.create_index([("round_id", 1), ("filename", 1)])
        await _db.at_images.create_index([("round_slug", 1), ("filename", 1)])
        await _db.at_security_log.create_index([("campaign_id", 1), ("ts", -1)])
        await _db.at_decisions.create_index([("participation_id", 1), ("round_id", 1), ("created_at", -1)])
        await _db.at_decisions.create_index([("campaign_id", 1), ("candidate_id", 1)])
        await _db.at_candidates.create_index([("campaign_id", 1), ("archived", 1)])
        await _db.at_incidents.create_index([("campaign_id", 1), ("candidate_id", 1)])
        await _db.at_form_responses.create_index([("campaign_id", 1), ("candidate_id", 1)], unique=True)
        await _db.at_rate_limits.create_index([("ts", 1)])
        log.info("assessment indexes ensured")
    except Exception:
        log.exception("ensure_assess_indexes failed")


# ─────────────────────────── participations & authorizations ───────────────────────────
async def sibling_candidate_ids(email: str) -> List[str]:
    """All candidate record ids sharing this email (same person across campaigns)."""
    email = norm_email(email)
    ids = []
    async for c in _db.at_candidates.find({"email": email}, {"_id": 1}):
        ids.append(sid(c["_id"]))
    return ids


async def person_participation_count(email: str) -> int:
    ids = await sibling_candidate_ids(email)
    if not ids:
        return 0
    return await _db.at_participations.count_documents({"candidate_id": {"$in": ids}})


async def latest_participation(campaign_id: str, candidate_id: str) -> Optional[Dict[str, Any]]:
    return await _db.at_participations.find_one(
        {"campaign_id": campaign_id, "candidate_id": candidate_id},
        sort=[("participation_number", -1)],
    )


async def participation_for_attempt(campaign_id: str, candidate_id: str, round_id: str) -> Optional[Dict[str, Any]]:
    """The participation that owns the most recent attempt of this round (for retakes),
    else the latest participation."""
    a = await _db.at_attempts.find_one(
        {"campaign_id": campaign_id, "candidate_id": candidate_id, "round_id": round_id,
         "participation_id": {"$ne": None}},
        sort=[("_id", -1)],  # attempt_number restarts per participation
    )
    if a and a.get("participation_id"):
        p = await _db.at_participations.find_one({"_id": oid(a["participation_id"])})
        if p:
            return p
    return await latest_participation(campaign_id, candidate_id)


# ─────────────────────────── operational review queue ───────────────────────────
async def log_review(kind: str, campaign_id: Optional[str], *, candidate_id: Optional[str] = None,
                     round_id: Optional[str] = None, attempt_id: Optional[str] = None,
                     detail: str = "", severity: str = "info", meta: Optional[Dict[str, Any]] = None):
    """Centralised operational queue entry (inactivity, interruptions, retake
    issues, question shortages, assessment errors). Never grades anything."""
    try:
        await _db.at_review_queue.insert_one({
            "kind": kind, "campaign_id": campaign_id, "candidate_id": candidate_id,
            "round_id": round_id, "attempt_id": attempt_id, "detail": detail,
            "severity": severity, "meta": meta or {}, "created_at": now_utc(), "resolved": False,
        })
    except Exception:
        log.exception("log_review failed")


# ─────────────────────────── preview (no writes, no answer keys) ───────────────────────────
async def preview_questions(round_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Build a sample question set for an admin preview. Honours quotas/shuffle,
    ignores the no-repeat ledger, creates NO attempt and leaks NO answer keys."""
    quotas = round_doc.get("category_quotas") or []
    max_q = int(round_doc.get("max_questions") or 0)
    rid = sid(round_doc["_id"])

    async def _pool(category):
        q = {"round_id": rid, "active": True}
        if category:
            q["category"] = category
        return await _db.at_questions.find(q).to_list(length=100000)

    picks, warnings = [], []
    if quotas:
        for item in quotas:
            cat, need = item.get("category"), int(item.get("count") or 0)
            if need <= 0:
                continue
            avail = await _pool(cat)
            if len(avail) < need:
                warnings.append(f"'{cat}': need {need}, only {len(avail)} available")
            picks.extend(random.sample(avail, min(need, len(avail))))
    else:
        avail = await _pool(None)
        if len(avail) < max_q:
            warnings.append(f"need {max_q}, only {len(avail)} available")
        picks.extend(random.sample(avail, min(max_q, len(avail))))

    if round_doc.get("shuffle_questions"):
        random.shuffle(picks)
    out = []
    for idx, q in enumerate(picks):
        options = q.get("options") or []
        if q.get("type") == "mcq" and round_doc.get("shuffle_options"):
            options = options[:]
            random.shuffle(options)
        out.append({
            "q_id": q.get("logical_id"), "number": idx + 1, "type": q.get("type"),
            "category": q.get("category") or "", "text": q.get("text") or "",
            "image_url": q.get("image_url") or "",
            "options": [{"id": o.get("id"), "text": o.get("text"), "image_url": o.get("image_url", "")}
                        for o in options],
            "answer": None,
        })
    return {"questions": out, "warnings": warnings}


async def audit(action: str, admin: str, **extra):
    try:
        await _db.at_audit.insert_one({
            "action": action, "admin": admin, "ts": now_utc(), **extra,
        })
    except Exception:
        pass


def effective_login_method(cand: Dict[str, Any], campaign: Dict[str, Any]) -> str:
    """Per-candidate YES/NO override wins over the campaign default.
    True -> 'phone' (registered phone as password); False -> 'password'
    (separate test password); None -> campaign default (incl. 'otp')."""
    ov = cand.get("use_phone_as_password")
    if ov is True:
        return "phone"
    if ov is False:
        return "password"
    return campaign.get("login_method", "password")


async def match_campaign(campaign_id: Optional[str], campaign_name: Optional[str]):
    """Resolve a campaign from an id and/or a name (case-insensitive, trimmed).
    Returns (campaign_doc, error_str). Never creates a campaign."""
    cid = (campaign_id or "").strip()
    cname = (campaign_name or "").strip()
    by_id = None
    if cid:
        try:
            by_id = await _db.at_campaigns.find_one({"_id": oid(cid)})
        except Exception:
            by_id = None
        if not by_id:
            return None, f"Campaign ID '{cid}' not found"
    if cname:
        matches = await _db.at_campaigns.find(
            {"name": {"$regex": f"^{re.escape(cname)}$", "$options": "i"}}).to_list(10)
        if by_id:
            if not any(sid(m["_id"]) == sid(by_id["_id"]) for m in matches) and matches:
                return None, "Campaign ID and name do not match"
            return by_id, None
        if len(matches) == 0:
            return None, f"Campaign name '{cname}' not found"
        if len(matches) > 1:
            return None, f"Campaign name '{cname}' is ambiguous — provide the campaign ID"
        return matches[0], None
    if by_id:
        return by_id, None
    return None, "A campaign ID or campaign name is required"


async def log_security(kind: str, *, campaign_id=None, candidate_id=None, email_hash=None,
                       ip=None, outcome="", meta=None):
    """Security audit for auth attempts — NEVER stores passwords/phones/OTPs/tokens."""
    try:
        await _db.at_security_log.insert_one({
            "kind": kind, "campaign_id": campaign_id, "candidate_id": candidate_id,
            "email_hash": email_hash, "ip": ip, "outcome": outcome, "meta": meta or {},
            "ts": now_utc(),
        })
    except Exception:
        pass


def email_fingerprint(email: str) -> str:
    return hashlib.sha256((email or "").encode()).hexdigest()[:16]


def slugify(s: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return out or "round"


# ─────────────────────────── admin final-decision overrides ───────────────────────────
async def latest_decision(participation_id: str, round_id: str) -> Optional[Dict[str, Any]]:
    """Most recent manual Admin decision event for a (participation, round), or None."""
    if not participation_id or not round_id:
        return None
    return await _db.at_decisions.find_one(
        {"participation_id": participation_id, "round_id": round_id},
        sort=[("created_at", -1)])


def automatic_decision(automatic_shortlisted) -> Optional[str]:
    """Map the frozen automatic shortlist flag to a decision string."""
    if automatic_shortlisted is True:
        return "shortlisted"
    if automatic_shortlisted is False:
        return "rejected"
    return None


async def effective_decision(participation_id: str, round_id: str, automatic_shortlisted) -> Optional[str]:
    """The decision that governs eligibility: a manual override if one exists,
    otherwise the automatic result. Returns 'shortlisted' | 'rejected' | None."""
    d = await latest_decision(participation_id, round_id)
    if d:
        return d.get("decision")
    return automatic_decision(automatic_shortlisted)
