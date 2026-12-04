"""Admin API for the assessment module. Reuses existing admin auth."""
from __future__ import annotations

import base64
import csv
import io
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import common as C

admin_router = APIRouter(prefix="/api/assess/admin", tags=["AssessmentAdmin"])


def _slugify(name: str) -> str:
    import re as _re
    s = _re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "round"


async def _unique_campaign_slug(db, base: str, exclude_id: Optional[str] = None) -> str:
    """Normalize + guarantee a unique campaign slug (appends -2, -3 … on collision)."""
    root = _slugify(base) or "assessment"
    slug, n = root, 1
    while True:
        clash = await db.at_campaigns.find_one({"slug": slug})
        if not clash or (exclude_id and C.sid(clash["_id"]) == exclude_id):
            return slug
        n += 1
        slug = f"{root}-{n}"


async def _known_job_roles(db) -> Dict[str, str]:
    """Catalog of recognized Hiring Website job roles (lowercase name -> canonical).
    Empty in environments without a catalog, in which case any role is accepted."""
    out: Dict[str, str] = {}
    try:
        async for r in db.bb_job_roles.find({}, {"_id": 0, "name": 1}):
            nm = (r.get("name") or "").strip()
            if nm:
                out[nm.lower()] = nm
    except Exception:
        pass
    return out


def _validate_job_role(raw: str, catalog: Dict[str, str]):
    """Returns (canonical_role, error). Job role is optional; when the catalog is
    non-empty an unrecognized role yields a row-specific error."""
    v = (raw or "").strip()
    if not v:
        return "", None
    if not catalog:
        return v, None
    hit = catalog.get(v.lower())
    if hit:
        return hit, None
    return v, f"Unrecognized job role '{v}'. Use a role from the Hiring Website catalog."


# ═══════════════════════════ models ═══════════════════════════
class FormField(BaseModel):
    key: str
    label: str
    type: str = "text"            # text|email|phone|number|date|select|radio|checkbox|textarea
    required: bool = False
    placeholder: str = ""
    help_text: str = ""
    options: List[str] = []
    order: int = 0


class CampaignIn(BaseModel):
    name: str
    description: str = ""
    job_role: str = ""
    slug: str = ""
    job_opening_id: Optional[str] = None
    opens_at: Optional[str] = None
    closes_at: Optional[str] = None
    login_method: str = "password"   # password|phone|otp
    general_instructions: str = ""
    form_fields: List[FormField] = []
    round_ids: List[str] = []


class CategoryQuota(BaseModel):
    category: str
    count: int


class RoundIn(BaseModel):
    name: str
    description: str = ""
    instructions: str = ""
    order: int = 0
    duration_minutes: int = 30
    max_questions: int = 10
    category_quotas: List[CategoryQuota] = []
    shuffle_questions: bool = True
    shuffle_options: bool = True
    shortlist_threshold: int = 0
    shortlist_message: str = "Congratulations! You have been shortlisted."
    not_shortlisted_message: str = "Thank you for your participation."
    thank_you_message: str = "Thank you for completing the assessment."
    continue_label: str = "Continue to Next Round"
    final_label: str = "Finish"
    has_next_round: bool = False
    next_round_id: Optional[str] = None
    activity_enforcement: bool = True
    inactivity_threshold_seconds: int = 5
    form_fields: List[FormField] = []
    slug: str = ""


class QuestionOption(BaseModel):
    id: str
    text: str
    image_url: str = ""


class QuestionIn(BaseModel):
    round_id: str
    text: str
    type: str = "mcq"                # mcq|short_text|long_text|numeric|exact_text
    category: str = "General"
    image_url: str = ""
    options: List[QuestionOption] = []
    correct_option_id: Optional[str] = None
    correct_answer: Optional[str] = None


class CandidateIn(BaseModel):
    name: str
    email: str
    phone: str = ""
    job_role: str = ""
    test_date: Optional[str] = None     # IST calendar date YYYY-MM-DD
    use_phone_as_password: Optional[bool] = None   # True=phone, False=separate password, None=campaign default
    password: Optional[str] = None      # required when use_phone_as_password is False
    applicant_ref: Optional[str] = None
    metadata: Dict[str, Any] = {}


class CandidateEditIn(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    job_role: Optional[str] = None
    test_date: Optional[str] = None
    use_phone_as_password: Optional[bool] = None
    password: Optional[str] = None      # when provided, resets the separate password


class StatusIn(BaseModel):
    status: str


class TestDateIn(BaseModel):
    test_date: str                      # IST calendar date YYYY-MM-DD


class RetakeIn(BaseModel):
    campaign_id: str
    round_id: str
    candidate_id: str
    reason: str
    test_date: Optional[str] = None


class AuthorizationIn(BaseModel):
    type: str                           # repeat_same_campaign | different_campaign | round_retake
    campaign_id: str
    candidate_id: str
    round_id: Optional[str] = None      # required for round_retake
    test_date: Optional[str] = None     # IST date for the new participation/attempt
    reason: str


class DecisionIn(BaseModel):
    campaign_id: str
    candidate_id: str
    participation_id: str
    round_id: str
    decision: str                       # shortlisted | rejected
    reason: str


# ═══════════════════════════ serializers ═══════════════════════════
def _campaign_out(c: Dict[str, Any]) -> Dict[str, Any]:
    base = C.base_url()
    slug = c.get("slug", "")
    return {
        "id": C.sid(c["_id"]),
        "name": c.get("name"),
        "description": c.get("description", ""),
        "job_role": c.get("job_role", ""),
        "slug": slug,
        "candidate_url": (f"{base}/assessment/{slug}" if base and slug else
                          (f"/assessment/{slug}" if slug else f"/assessment/{C.sid(c['_id'])}")),
        "job_opening_id": c.get("job_opening_id"),
        "opens_at": C.iso(c.get("opens_at")),
        "closes_at": C.iso(c.get("closes_at")),
        "login_method": c.get("login_method", "password"),
        "general_instructions": c.get("general_instructions", ""),
        "form_fields": c.get("form_fields", []),
        "round_ids": c.get("round_ids", []),
        "status": c.get("status", "draft"),
        "version": c.get("version", 1),
        "created_at": C.iso(c.get("created_at")),
    }


def _round_out(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": C.sid(r["_id"]),
        "campaign_id": r.get("campaign_id"),
        "name": r.get("name"),
        "description": r.get("description", ""),
        "instructions": r.get("instructions", ""),
        "order": r.get("order", 0),
        "duration_minutes": r.get("duration_minutes", 30),
        "max_questions": r.get("max_questions", 0),
        "category_quotas": r.get("category_quotas", []),
        "shuffle_questions": r.get("shuffle_questions", True),
        "shuffle_options": r.get("shuffle_options", True),
        "shortlist_threshold": r.get("shortlist_threshold", 0),
        "shortlist_message": r.get("shortlist_message", ""),
        "not_shortlisted_message": r.get("not_shortlisted_message", ""),
        "thank_you_message": r.get("thank_you_message", ""),
        "continue_label": r.get("continue_label", "Continue to Next Round"),
        "final_label": r.get("final_label", "Finish"),
        "form_fields": r.get("form_fields", []),
        "slug": r.get("slug", ""),
        "active": r.get("active", True),
        "has_next_round": r.get("has_next_round", False),
        "next_round_id": r.get("next_round_id"),
        "activity_enforcement": r.get("activity_enforcement", True),
        "inactivity_threshold_seconds": r.get("inactivity_threshold_seconds", 5),
        "status": r.get("status", "draft"),
        "version": r.get("version", 1),
    }


def _question_out(q: Dict[str, Any], include_answer: bool = True) -> Dict[str, Any]:
    out = {
        "id": C.sid(q["_id"]),
        "round_id": q.get("round_id"),
        "logical_id": q.get("logical_id"),
        "version": q.get("version", 1),
        "text": q.get("text", ""),
        "type": q.get("type", "mcq"),
        "category": q.get("category", ""),
        "image_url": q.get("image_url", ""),
        "options": q.get("options", []),
        "active": q.get("active", True),
    }
    if include_answer:
        out["correct_option_id"] = q.get("correct_option_id")
        out["correct_answer"] = q.get("correct_answer")
    return out


# ═══════════════════════════ campaigns ═══════════════════════════
@admin_router.post("/campaigns")
async def create_campaign(body: CampaignIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    jr_cat = await _known_job_roles(db)
    job_role, jr_err = _validate_job_role(body.job_role, jr_cat)
    if jr_err:
        raise HTTPException(400, jr_err)
    doc = {
        "name": body.name, "description": body.description, "job_role": job_role,
        "slug": await _unique_campaign_slug(db, body.slug or body.name),
        "job_opening_id": body.job_opening_id,
        "opens_at": C.parse_dt(body.opens_at), "closes_at": C.parse_dt(body.closes_at),
        "login_method": body.login_method, "general_instructions": body.general_instructions,
        "form_fields": [f.dict() for f in body.form_fields],
        "round_ids": body.round_ids,
        "status": "draft", "version": 1,
        "created_at": C.now_utc(), "created_by": admin, "updated_at": C.now_utc(),
    }
    res = await db.at_campaigns.insert_one(doc)
    doc["_id"] = res.inserted_id
    await C.audit("campaign.create", admin, campaign_id=C.sid(res.inserted_id))
    return _campaign_out(doc)


@admin_router.get("/campaigns")
async def list_campaigns(request: Request):
    await C.require_admin(request)
    db = C.get_db()
    docs = await db.at_campaigns.find({"status": {"$ne": "archived"}}).sort("created_at", -1).to_list(1000)
    cand_counts = {d["_id"]: d["n"] async for d in db.at_candidates.aggregate(
        [{"$group": {"_id": "$campaign_id", "n": {"$sum": 1}}}])}
    out = []
    for c in docs:
        o = _campaign_out(c)
        o["candidate_count"] = cand_counts.get(C.sid(c["_id"]), 0)
        o["round_count"] = len(c.get("round_ids") or [])
        out.append(o)
    return {"campaigns": out}


@admin_router.get("/campaigns/{cid}")
async def get_campaign(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    c = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not c:
        raise HTTPException(404, "Campaign not found")
    rids = c.get("round_ids") or []
    rounds = []
    for rid in rids:
        r = await db.at_rounds.find_one({"_id": C.oid(rid)})
        if r:
            rounds.append(r)
    out = _campaign_out(c)
    out["rounds"] = [_round_out(r) for r in rounds]
    return out


@admin_router.put("/campaigns/{cid}")
async def update_campaign(cid: str, body: CampaignIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    c = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not c:
        raise HTTPException(404, "Campaign not found")
    jr_cat = await _known_job_roles(db)
    job_role, jr_err = _validate_job_role(body.job_role, jr_cat)
    if jr_err:
        raise HTTPException(400, jr_err)
    upd = {
        "name": body.name, "description": body.description, "job_role": job_role,
        "job_opening_id": body.job_opening_id,
        "opens_at": C.parse_dt(body.opens_at), "closes_at": C.parse_dt(body.closes_at),
        "login_method": body.login_method, "general_instructions": body.general_instructions,
        "form_fields": [f.dict() for f in body.form_fields], "round_ids": body.round_ids, "updated_at": C.now_utc(),
    }
    # Slug is only (re)generated when the admin explicitly edits it — a published
    # slug is never silently changed just because the campaign name changed.
    if not c.get("slug"):
        upd["slug"] = await _unique_campaign_slug(db, body.slug or body.name, exclude_id=cid)
    elif body.slug and _slugify(body.slug) != c.get("slug"):
        upd["slug"] = await _unique_campaign_slug(db, body.slug, exclude_id=cid)
    await db.at_campaigns.update_one({"_id": C.oid(cid)}, {"$set": upd})
    await C.audit("campaign.update", admin, campaign_id=cid)
    c = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    return _campaign_out(c)


@admin_router.post("/campaigns/{cid}/status")
async def set_campaign_status(cid: str, body: StatusIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    c = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not c:
        raise HTTPException(404, "Campaign not found")
    status = body.status
    if status not in ("draft", "published", "paused", "closed", "archived"):
        raise HTTPException(400, "Invalid status")
    if status == "published":
        rids = c.get("round_ids") or []
        if not rids:
            raise HTTPException(400, "Select at least one round before publishing the campaign")
        pub = await db.at_rounds.count_documents({"_id": {"$in": [C.oid(r) for r in rids]}, "status": "published", "active": True})
        if pub == 0:
            raise HTTPException(400, "Selected rounds must be published and active")
        # freeze the version of each selected round at publish time
        snap = {}
        for rid in rids:
            rd = await db.at_rounds.find_one({"_id": C.oid(rid)}, {"version": 1})
            if rd:
                snap[rid] = rd.get("version", 1)
        await db.at_campaigns.update_one({"_id": C.oid(cid)}, {"$set": {"status": status, "frozen_round_versions": snap, "updated_at": C.now_utc()}, "$inc": {"version": 1}})
    else:
        await db.at_campaigns.update_one({"_id": C.oid(cid)}, {"$set": {"status": status, "updated_at": C.now_utc()}})
    await C.audit("campaign.status", admin, campaign_id=cid, status=status)
    c = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    return _campaign_out(c)


# ═══════════════════════════ rounds ═══════════════════════════
def _validate_round(body: RoundIn):
    if body.duration_minutes <= 0:
        raise HTTPException(400, "Duration must be greater than 0")
    if body.max_questions <= 0:
        raise HTTPException(400, "Max questions must be greater than 0")
    if body.category_quotas:
        total = sum(q.count for q in body.category_quotas)
        if total != body.max_questions:
            raise HTTPException(400, f"Category quotas sum ({total}) must equal max questions ({body.max_questions})")
    if body.inactivity_threshold_seconds < 1:
        raise HTTPException(400, "Inactivity threshold must be at least 1 second")


@admin_router.post("/rounds")
async def create_round(body: RoundIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    _validate_round(body)
    doc = body.dict()
    doc["category_quotas"] = [q.dict() for q in body.category_quotas]
    doc["form_fields"] = [f.dict() for f in body.form_fields]
    doc["slug"] = body.slug or _slugify(body.name)
    doc.update({"campaign_id": None, "is_template": True, "active": True, "status": "draft",
                "version": 1, "created_at": C.now_utc(), "created_by": admin, "updated_at": C.now_utc()})
    res = await db.at_rounds.insert_one(doc)
    doc["_id"] = res.inserted_id
    await C.audit("round.create", admin, round_id=C.sid(res.inserted_id))
    return _round_out(doc)


@admin_router.get("/rounds")
async def list_rounds(request: Request, include_archived: bool = Query(False)):
    await C.require_admin(request)
    db = C.get_db()
    q = {} if include_archived else {"status": {"$ne": "archived"}}
    docs = await db.at_rounds.find(q).sort("updated_at", -1).to_list(5000)
    qcounts = {d["_id"]: d["n"] async for d in db.at_questions.aggregate(
        [{"$match": {"active": True}}, {"$group": {"_id": "$round_id", "n": {"$sum": 1}}}])}
    ucounts = {d["_id"]: d["n"] async for d in db.at_campaigns.aggregate(
        [{"$unwind": "$round_ids"}, {"$group": {"_id": "$round_ids", "n": {"$sum": 1}}}])}
    out = []
    for r in docs:
        o = _round_out(r)
        rid = C.sid(r["_id"])
        o["question_count"] = qcounts.get(rid, 0)
        o["usage_count"] = ucounts.get(rid, 0)
        out.append(o)
    return {"rounds": out}


@admin_router.get("/rounds-available")
async def rounds_available(request: Request):
    """Active, published round templates selectable when building a campaign."""
    await C.require_admin(request)
    db = C.get_db()
    docs = await db.at_rounds.find({"active": True, "status": "published"}).sort("name", 1).to_list(5000)
    out = []
    for r in docs:
        o = _round_out(r)
        rid = C.sid(r["_id"])
        o["question_count"] = await db.at_questions.count_documents({"round_id": rid, "active": True})
        out.append(o)
    return {"rounds": out}


@admin_router.post("/rounds/{rid}/duplicate")
async def duplicate_round(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    if not r:
        raise HTTPException(404, "Round not found")
    r.pop("_id", None)
    r["name"] = (r.get("name") or "") + " (copy)"
    r["slug"] = _slugify(r["name"])
    r["status"] = "draft"
    r["version"] = 1
    r["active"] = True
    r["created_at"] = r["updated_at"] = C.now_utc()
    res = await db.at_rounds.insert_one(r)
    new_rid = C.sid(res.inserted_id)
    # copy the round's question bank into the new round (new logical IDs)
    async for q in db.at_questions.find({"round_id": rid}):
        q.pop("_id", None)
        q["round_id"] = new_rid
        q["logical_id"] = C.new_logical_id()
        q["version"] = 1
        q["created_at"] = q["updated_at"] = C.now_utc()
        await db.at_questions.insert_one(q)
    r["_id"] = res.inserted_id
    await C.audit("round.duplicate", admin, round_id=new_rid, source=rid)
    return _round_out(r)


@admin_router.post("/rounds/{rid}/activate")
async def activate_round(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    await db.at_rounds.update_one({"_id": C.oid(rid)}, {"$set": {"active": True, "updated_at": C.now_utc()}})
    await C.audit("round.activate", admin, round_id=rid)
    return {"ok": True}


@admin_router.post("/rounds/{rid}/deactivate")
async def deactivate_round(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    await db.at_rounds.update_one({"_id": C.oid(rid)}, {"$set": {"active": False, "updated_at": C.now_utc()}})
    await C.audit("round.deactivate", admin, round_id=rid)
    return {"ok": True}


@admin_router.get("/rounds/{rid}")
async def get_round(rid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    if not r:
        raise HTTPException(404, "Round not found")
    return _round_out(r)


@admin_router.put("/rounds/{rid}")
async def update_round(rid: str, body: RoundIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    if not r:
        raise HTTPException(404, "Round not found")
    _validate_round(body)
    # circular next-round guard
    if body.has_next_round and body.next_round_id:
        if body.next_round_id == rid:
            raise HTTPException(400, "A round cannot point to itself as next round")
        if await _creates_cycle(db, rid, body.next_round_id):
            raise HTTPException(400, "Next-round selection creates a circular chain")
    upd = body.dict()
    upd["category_quotas"] = [q.dict() for q in body.category_quotas]
    upd["form_fields"] = [f.dict() for f in body.form_fields]
    if not body.slug:
        upd.pop("slug", None)
    else:
        upd["slug"] = _slugify(body.slug)
    upd["updated_at"] = C.now_utc()
    await db.at_rounds.update_one({"_id": C.oid(rid)}, {"$set": upd})
    await C.audit("round.update", admin, round_id=rid)
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    return _round_out(r)


async def _creates_cycle(db, start_rid: str, next_rid: str) -> bool:
    seen = {start_rid}
    cur = next_rid
    for _ in range(50):
        if cur in seen:
            return True
        seen.add(cur)
        nxt = await db.at_rounds.find_one({"_id": C.oid(cur)}, {"next_round_id": 1, "has_next_round": 1})
        if not nxt or not nxt.get("has_next_round") or not nxt.get("next_round_id"):
            return False
        cur = nxt["next_round_id"]
    return True


@admin_router.post("/rounds/{rid}/publish")
async def publish_round(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    if not r:
        raise HTTPException(404, "Round not found")
    await db.at_rounds.update_one({"_id": C.oid(rid)},
                                  {"$set": {"status": "published", "published_at": C.now_utc()},
                                   "$inc": {"version": 1}})
    await C.audit("round.publish", admin, round_id=rid)
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    return _round_out(r)


@admin_router.delete("/rounds/{rid}")
async def delete_round(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    await db.at_rounds.update_one({"_id": C.oid(rid)}, {"$set": {"status": "archived", "updated_at": C.now_utc()}})
    await C.audit("round.archive", admin, round_id=rid)
    return {"ok": True}


# ═══════════════════════════ questions ═══════════════════════════
def _validate_question(body: QuestionIn):
    if not body.text.strip():
        raise HTTPException(400, "Question text is required")
    if body.type == "mcq":
        if len(body.options) < 2:
            raise HTTPException(400, "MCQ needs at least 2 options")
        ids = [o.id for o in body.options]
        if not body.correct_option_id or body.correct_option_id not in ids:
            raise HTTPException(400, "Select a valid correct option")
    else:
        if body.correct_answer is None or body.correct_answer == "":
            raise HTTPException(400, "Correct answer is required for non-MCQ questions")


@admin_router.post("/questions")
async def create_question(body: QuestionIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    _validate_question(body)
    doc = {
        "round_id": body.round_id, "logical_id": C.new_logical_id(), "version": 1,
        "text": body.text, "type": body.type, "category": body.category or "General",
        "image_url": body.image_url, "options": [o.dict() for o in body.options],
        "correct_option_id": body.correct_option_id, "correct_answer": body.correct_answer,
        "marks": 1, "active": True,
        "created_at": C.now_utc(), "created_by": admin, "updated_at": C.now_utc(),
    }
    res = await db.at_questions.insert_one(doc)
    doc["_id"] = res.inserted_id
    await C.audit("question.create", admin, question_id=C.sid(res.inserted_id))
    return _question_out(doc)


@admin_router.get("/questions")
async def list_questions(request: Request, round_id: str = Query(...),
                         category: str = Query(""), include_inactive: bool = Query(False)):
    await C.require_admin(request)
    db = C.get_db()
    q: Dict[str, Any] = {"round_id": round_id}
    if category:
        q["category"] = category
    if not include_inactive:
        q["active"] = True
    docs = await db.at_questions.find(q).sort("created_at", -1).to_list(100000)
    return {"questions": [_question_out(d) for d in docs]}


@admin_router.get("/rounds/{rid}/categories")
async def round_categories(rid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    cats = await db.at_questions.distinct("category", {"round_id": rid, "active": True})
    out = []
    for cat in sorted(c for c in cats if c):
        n = await db.at_questions.count_documents({"round_id": rid, "category": cat, "active": True})
        out.append({"category": cat, "count": n})
    return {"categories": out}


@admin_router.put("/questions/{qid}")
async def update_question(qid: str, body: QuestionIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    q = await db.at_questions.find_one({"_id": C.oid(qid)})
    if not q:
        raise HTTPException(404, "Question not found")
    _validate_question(body)
    upd = {
        "text": body.text, "type": body.type, "category": body.category or "General",
        "image_url": body.image_url, "options": [o.dict() for o in body.options],
        "correct_option_id": body.correct_option_id, "correct_answer": body.correct_answer,
        "updated_at": C.now_utc(),
    }
    # Preserve stable logical_id; bump version (historical attempts keep their snapshot).
    await db.at_questions.update_one({"_id": C.oid(qid)}, {"$set": upd, "$inc": {"version": 1}})
    await C.audit("question.update", admin, question_id=qid)
    q = await db.at_questions.find_one({"_id": C.oid(qid)})
    return _question_out(q)


@admin_router.post("/questions/{qid}/duplicate")
async def duplicate_question(qid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    q = await db.at_questions.find_one({"_id": C.oid(qid)})
    if not q:
        raise HTTPException(404, "Question not found")
    q.pop("_id", None)
    q["logical_id"] = C.new_logical_id()
    q["version"] = 1
    q["text"] = (q.get("text") or "") + " (copy)"
    q["created_at"] = q["updated_at"] = C.now_utc()
    res = await db.at_questions.insert_one(q)
    q["_id"] = res.inserted_id
    return _question_out(q)


@admin_router.delete("/questions/{qid}")
async def delete_question(qid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    await db.at_questions.update_one({"_id": C.oid(qid)}, {"$set": {"active": False, "updated_at": C.now_utc()}})
    await C.audit("question.archive", admin, question_id=qid)
    return {"ok": True}


@admin_router.post("/questions/bulk-import")
async def bulk_import_questions(request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    payload = await request.json()
    round_id = payload.get("round_id")
    rows = payload.get("questions", [])
    if not round_id:
        raise HTTPException(400, "round_id is required")
    created, errors = 0, []
    for i, row in enumerate(rows):
        try:
            body = QuestionIn(round_id=round_id, **row)
            _validate_question(body)
            doc = {
                "round_id": round_id, "logical_id": C.new_logical_id(), "version": 1,
                "text": body.text, "type": body.type, "category": body.category or "General",
                "image_url": body.image_url, "options": [o.dict() for o in body.options],
                "correct_option_id": body.correct_option_id, "correct_answer": body.correct_answer,
                "marks": 1, "active": True,
                "created_at": C.now_utc(), "created_by": admin, "updated_at": C.now_utc(),
            }
            await db.at_questions.insert_one(doc)
            created += 1
        except Exception as e:
            errors.append({"row": i + 1, "error": str(getattr(e, "detail", e))})
    return {"created": created, "errors": errors}


@admin_router.post("/upload-image")
async def upload_image(request: Request):
    """Validate & return an inline data-URL (no external storage dependency)."""
    await C.require_admin(request)
    payload = await request.json()
    data_url = payload.get("data_url", "")
    if not data_url.startswith("data:image/"):
        raise HTTPException(400, "Invalid image")
    try:
        header, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
    except Exception:
        raise HTTPException(400, "Invalid image encoding")
    if len(raw) > 800 * 1024:
        raise HTTPException(400, "Image too large (max 800KB)")
    fmt = header.split("/")[1].split(";")[0].lower()
    if fmt not in ("png", "jpeg", "jpg", "webp", "gif"):
        raise HTTPException(400, "Unsupported image format")
    return {"image_url": data_url}


# ═══════════════════════════ candidates ═══════════════════════════
def _candidate_out(c: Dict[str, Any], plain_password: Optional[str] = None) -> Dict[str, Any]:
    out = {
        "id": C.sid(c["_id"]),
        "campaign_id": c.get("campaign_id"),
        "name": c.get("name"), "email": c.get("email"), "phone": c.get("phone", ""),
        "job_role": c.get("job_role", ""), "applicant_ref": c.get("applicant_ref"),
        "test_date": c.get("test_date"),
        "use_phone_as_password": c.get("use_phone_as_password"),
        "archived": bool(c.get("archived")),
        "created_at": C.iso(c.get("created_at")),
        "has_password": bool(c.get("password_hash")),
    }
    if plain_password:
        out["temp_password"] = plain_password
    return out


async def _create_candidate(db, campaign_id: str, body: CandidateIn, login_method: str, admin: str,
                            allow_identity_reuse: bool = False):
    email = C.norm_email(body.email)
    phone = C.norm_phone(body.phone)
    if not email:
        raise HTTPException(400, "Email is required")
    if "@" not in email:
        raise HTTPException(400, f"Invalid email: {body.email}")
    # global duplicate-identity rule: a new candidate is rejected if the
    # normalized email OR phone already belongs to any existing candidate.
    # The dedicated "Allow Another Test → different campaign" flow reuses the
    # canonical identity and is the only exempt path.
    if not allow_identity_reuse:
        conflicts = await C.identity_conflicts(email, phone)
        if conflicts:
            raise HTTPException(409, detail={
                "error": "duplicate_identity",
                "message": "A candidate with this email or phone already exists. To let an existing candidate take another campaign, use 'Allow Another Test'.",
                "conflicts": conflicts})
    job_role, jr_err = _validate_job_role(body.job_role, await _known_job_roles(db))
    if jr_err:
        raise HTTPException(400, jr_err)
    doc = {
        "campaign_id": campaign_id, "name": body.name, "email": email, "phone": phone,
        "job_role": job_role, "applicant_ref": body.applicant_ref,
        "test_date": C.valid_date_str(body.test_date),
        "use_phone_as_password": body.use_phone_as_password,
        "archived": False,
        "metadata": body.metadata, "created_at": C.now_utc(), "created_by": admin,
    }
    # effective method: candidate override wins over campaign default
    if body.use_phone_as_password is True:
        method = "phone"
    elif body.use_phone_as_password is False:
        method = "password"
    else:
        method = login_method
    plain = None
    if method == "phone":
        if not phone:
            raise HTTPException(400, "A registered phone number is required for phone-as-password login")
    elif method == "password":
        if body.password:
            doc["password_hash"] = C.hash_password(body.password)
        elif body.use_phone_as_password is False:
            raise HTTPException(400, "A separate password is required when 'Use phone as password' is No")
        else:
            plain = C.gen_password()
            doc["password_hash"] = C.hash_password(plain)
    res = await db.at_candidates.insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc, plain


@admin_router.post("/campaigns/{cid}/candidates")
async def add_candidate(cid: str, body: CandidateIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    camp = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    doc, plain = await _create_candidate(db, cid, body, camp.get("login_method", "password"), admin)
    await C.audit("candidate.create", admin, campaign_id=cid, candidate_id=C.sid(doc["_id"]))
    return _candidate_out(doc, plain)


@admin_router.post("/campaigns/{cid}/candidates/bulk")
async def bulk_candidates(cid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    camp = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    payload = await request.json()
    rows = payload.get("candidates", [])
    created, skipped, errors = [], 0, []
    for i, row in enumerate(rows):
        try:
            body = CandidateIn(**row)
            doc, plain = await _create_candidate(db, cid, body, camp.get("login_method", "password"), admin)
            created.append(_candidate_out(doc, plain))
        except HTTPException as e:
            if e.status_code == 409:
                skipped += 1
            else:
                errors.append({"row": i + 1, "error": e.detail})
        except Exception as e:
            errors.append({"row": i + 1, "error": str(e)})
    await C.audit("candidate.bulk", admin, campaign_id=cid, created=len(created))
    return {"created": created, "created_count": len(created), "skipped": skipped, "errors": errors}


@admin_router.get("/campaigns/{cid}/candidates")
async def list_candidates(cid: str, request: Request, q: str = Query(""), status: str = Query(""),
                          job_role: str = Query(""),
                          date_from: str = Query(""), date_to: str = Query(""),
                          include_archived: bool = Query(False),
                          sort_by: str = Query("created_at"), sort_dir: str = Query("desc"),
                          page: int = Query(1), page_size: int = Query(25)):
    await C.require_admin(request)
    db = C.get_db()
    query: Dict[str, Any] = {"campaign_id": cid}
    if not include_archived:
        query["archived"] = {"$ne": True}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"name": rx}, {"email": rx}, {"phone": rx}, {"job_role": rx}]
    if job_role:
        query["job_role"] = {"$regex": re.escape(job_role.strip()), "$options": "i"}
    if date_from or date_to:
        dr = {}
        if C.valid_date_str(date_from):
            dr["$gte"] = C.valid_date_str(date_from)
        if C.valid_date_str(date_to):
            dr["$lte"] = C.valid_date_str(date_to)
        if dr:
            query["test_date"] = dr
    docs = await db.at_candidates.find(query).to_list(100000)
    att_counts = {d["_id"]: d["n"] async for d in db.at_attempts.aggregate(
        [{"$match": {"campaign_id": cid}}, {"$group": {"_id": "$candidate_id", "n": {"$sum": 1}}}])}
    part_counts = {d["_id"]: d["n"] async for d in db.at_participations.aggregate(
        [{"$match": {"campaign_id": cid}}, {"$group": {"_id": "$candidate_id", "n": {"$sum": 1}}}])}
    part_status = {}
    async for p in db.at_participations.find({"campaign_id": cid}):
        part_status.setdefault(p["candidate_id"], []).append(p.get("status"))
    rows = []
    for c in docs:
        o = _candidate_out(c)
        cidr = C.sid(c["_id"])
        o["attempt_count"] = att_counts.get(cidr, 0)
        o["participation_count"] = part_counts.get(cidr, 0)
        statuses = part_status.get(cidr, [])
        o["attended"] = bool(statuses)  # Round 1 started -> participation exists
        o["status"] = ("completed" if statuses and all(s == "completed" for s in statuses)
                       else "in_progress" if statuses else "not_started")
        rows.append(o)
    if status:
        rows = [r for r in rows if (r["attended"] if status == "attended"
                else (not r["attended"]) if status == "not_attended" else r["status"] == status)]
    rk = sort_by if sort_by in ("name", "email", "test_date", "created_at", "status") else "created_at"
    rows.sort(key=lambda r: (r.get(rk) or ""), reverse=(sort_dir == "desc"))
    total = len(rows)
    page = max(1, page); page_size = max(1, min(200, page_size))
    start = (page - 1) * page_size
    return {"candidates": rows[start:start + page_size], "total": total, "page": page, "page_size": page_size}


@admin_router.patch("/candidates/{cand_id}")
async def update_candidate(cand_id: str, body: CandidateEditIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    c = await db.at_candidates.find_one({"_id": C.oid(cand_id)})
    if not c:
        raise HTTPException(404, "Candidate not found")
    upd: Dict[str, Any] = {"updated_at": C.now_utc()}
    changed_cred = False
    if body.name is not None:
        upd["name"] = body.name
    if body.email is not None:
        em = C.norm_email(body.email)
        if em != c.get("email") and await db.at_candidates.find_one({"campaign_id": c["campaign_id"], "email": em}):
            raise HTTPException(409, "Another candidate with that email is already in this campaign")
        upd["email"] = em
    if body.phone is not None:
        upd["phone"] = C.norm_phone(body.phone)
    if body.job_role is not None:
        jr, jr_err = _validate_job_role(body.job_role, await _known_job_roles(db))
        if jr_err:
            raise HTTPException(400, jr_err)
        upd["job_role"] = jr
    if body.test_date is not None:
        upd["test_date"] = C.valid_date_str(body.test_date)
    if body.use_phone_as_password is not None and body.use_phone_as_password != c.get("use_phone_as_password"):
        upd["use_phone_as_password"] = body.use_phone_as_password
        changed_cred = True
        if body.use_phone_as_password is False and not body.password and not c.get("password_hash"):
            raise HTTPException(400, "A separate password is required when switching to 'No'")
        if body.use_phone_as_password is True and not (upd.get("phone") or c.get("phone")):
            raise HTTPException(400, "A registered phone number is required for phone-as-password")
    if body.password:
        upd["password_hash"] = C.hash_password(body.password)
        changed_cred = True
    await db.at_candidates.update_one({"_id": C.oid(cand_id)}, {"$set": upd})
    if changed_cred:
        # invalidate stale candidate sessions for this campaign+email
        await C.audit("candidate.cred_change", admin, candidate_id=cand_id)
    await C.audit("candidate.update", admin, candidate_id=cand_id, fields=list(upd.keys()))
    doc = await db.at_candidates.find_one({"_id": C.oid(cand_id)})
    return _candidate_out(doc)


@admin_router.post("/candidates/{cand_id}/archive")
async def archive_candidate(cand_id: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    c = await db.at_candidates.find_one({"_id": C.oid(cand_id)})
    if not c:
        raise HTTPException(404, "Candidate not found")
    has_history = await db.at_attempts.count_documents({"candidate_id": cand_id}) > 0
    await db.at_candidates.update_one({"_id": C.oid(cand_id)},
                                      {"$set": {"archived": True, "archived_at": C.now_utc(), "archived_by": admin}})
    await C.audit("candidate.archive", admin, candidate_id=cand_id, had_history=has_history)
    return {"ok": True, "archived": True, "history_preserved": has_history}


@admin_router.delete("/candidates/{cand_id}")
async def delete_candidate(cand_id: str, request: Request):
    """Permanently remove ONLY an unused assignment (no attempts). Otherwise archive."""
    admin = await C.require_admin(request)
    db = C.get_db()
    c = await db.at_candidates.find_one({"_id": C.oid(cand_id)})
    if not c:
        raise HTTPException(404, "Candidate not found")
    if await db.at_attempts.count_documents({"candidate_id": cand_id}) > 0:
        raise HTTPException(409, "Candidate has assessment history — archive instead to preserve records")
    await db.at_candidates.delete_one({"_id": C.oid(cand_id)})
    await db.at_participations.delete_many({"candidate_id": cand_id})
    await C.audit("candidate.delete_unused", admin, candidate_id=cand_id)
    return {"ok": True, "deleted": True}


@admin_router.post("/candidates/{cand_id}/test-date")
async def set_candidate_test_date(cand_id: str, body: TestDateIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    d = C.valid_date_str(body.test_date)
    if not d:
        raise HTTPException(400, "Provide a valid date (YYYY-MM-DD)")
    c = await db.at_candidates.find_one({"_id": C.oid(cand_id)})
    if not c:
        raise HTTPException(404, "Candidate not found")
    await db.at_candidates.update_one({"_id": C.oid(cand_id)}, {"$set": {"test_date": d, "updated_at": C.now_utc()}})
    await C.audit("candidate.set_test_date", admin, candidate_id=cand_id, test_date=d)
    return {"ok": True, "test_date": d}


@admin_router.post("/candidates/{cand_id}/reissue-password")
async def reissue_password(cand_id: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    c = await db.at_candidates.find_one({"_id": C.oid(cand_id)})
    if not c:
        raise HTTPException(404, "Candidate not found")
    plain = C.gen_password()
    await db.at_candidates.update_one({"_id": C.oid(cand_id)},
                                      {"$set": {"password_hash": C.hash_password(plain), "updated_at": C.now_utc()}})
    await C.audit("candidate.reissue_password", admin, candidate_id=cand_id)
    return {"temp_password": plain}


# ═══════════════════════════ results / attempts ═══════════════════════════
def _attempt_row(a: Dict[str, Any], cand: Dict[str, Any], rnd: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": C.sid(a["_id"]),
        "candidate_id": a.get("candidate_id"),
        "candidate_name": (cand or {}).get("name", ""),
        "candidate_email": (cand or {}).get("email", ""),
        "candidate_phone": (cand or {}).get("phone", ""),
        "campaign_id": a.get("campaign_id"),
        "round_id": a.get("round_id"),
        "round_name": (rnd or {}).get("name", ""),
        "job_role": (cand or {}).get("job_role", ""),
        "attempt_number": a.get("attempt_number"),
        "status": a.get("status"),
        "submission_reason": a.get("submission_reason"),
        "started_at": C.to_ist(C.parse_dt(a.get("started_at"))),
        "submitted_at": C.to_ist(C.parse_dt(a.get("submitted_at"))),
        "duration_allowed_min": round((a.get("duration_seconds_allowed") or 0) / 60, 1),
        "time_taken_sec": a.get("time_taken_seconds"),
        "remaining_sec": a.get("remaining_seconds"),
        "score": a.get("score"),
        "max_score": a.get("max_score"),
        "percentage": a.get("percentage"),
        "shortlisted": a.get("shortlisted"),
    }


@admin_router.get("/campaigns/{cid}/results")
async def campaign_results(cid: str, request: Request,
                           round_id: str = Query(""), status: str = Query(""),
                           shortlisted: str = Query("")):
    await C.require_admin(request)
    db = C.get_db()
    q: Dict[str, Any] = {"campaign_id": cid}
    if round_id:
        q["round_id"] = round_id
    if status:
        q["status"] = status
    if shortlisted in ("true", "false"):
        q["shortlisted"] = (shortlisted == "true")
    attempts = await db.at_attempts.find(q).sort("started_at", -1).to_list(100000)
    cand_cache, round_cache = {}, {}
    rows = []
    for a in attempts:
        a = await C.maybe_expire(a)
        cid_ = a.get("candidate_id")
        rid_ = a.get("round_id")
        if cid_ not in cand_cache:
            cand_cache[cid_] = await db.at_candidates.find_one({"_id": C.oid(cid_)}) if cid_ else None
        if rid_ not in round_cache:
            round_cache[rid_] = await db.at_rounds.find_one({"_id": C.oid(rid_)}) if rid_ else None
        rows.append(_attempt_row(a, cand_cache[cid_], round_cache[rid_]))
    return {"results": rows}


@admin_router.get("/attempts/{aid}")
async def get_attempt(aid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    a = await db.at_attempts.find_one({"_id": C.oid(aid)})
    if not a:
        raise HTTPException(404, "Attempt not found")
    a = await C.maybe_expire(a)
    cand = await db.at_candidates.find_one({"_id": C.oid(a["candidate_id"])})
    rnd = await db.at_rounds.find_one({"_id": C.oid(a["round_id"])})
    answers = a.get("answers", {}) or {}
    review = [C.question_for_admin_review(q, answers.get(q["q_id"])) for q in a.get("questions", [])]
    incidents = await db.at_incidents.find({"attempt_id": aid}).sort("detected_at", 1).to_list(1000)
    row = _attempt_row(a, cand, rnd)
    row["questions"] = review
    row["incidents"] = [{
        "event_type": i.get("event_type"), "detected_at": C.to_ist(C.parse_dt(i.get("detected_at"))),
        "duration_seconds": i.get("duration_seconds"), "threshold": i.get("threshold"),
        "outcome": i.get("outcome"), "source": i.get("source"),
    } for i in incidents]
    return row


@admin_router.get("/campaigns/{cid}/incidents")
async def campaign_incidents(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    docs = await db.at_incidents.find({"campaign_id": cid}).sort("detected_at", -1).to_list(100000)
    cand_cache = {}
    out = []
    for i in docs:
        cid_ = i.get("candidate_id")
        if cid_ not in cand_cache:
            cand_cache[cid_] = await db.at_candidates.find_one({"_id": C.oid(cid_)}) if cid_ else None
        c = cand_cache[cid_] or {}
        out.append({
            "candidate_name": c.get("name", ""), "candidate_email": c.get("email", ""),
            "round_id": i.get("round_id"), "event_type": i.get("event_type"),
            "detected_at": C.to_ist(C.parse_dt(i.get("detected_at"))),
            "duration_seconds": i.get("duration_seconds"), "threshold": i.get("threshold"),
            "outcome": i.get("outcome"), "source": i.get("source"),
        })
    return {"incidents": out}


@admin_router.post("/retakes")
async def authorize_retake(body: RetakeIn, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    if not body.reason.strip():
        raise HTTPException(400, "A reason is required to authorize another attempt")
    attempts = await db.at_attempts.find(
        {"campaign_id": body.campaign_id, "round_id": body.round_id, "candidate_id": body.candidate_id}
    ).to_list(1000)
    if not attempts:
        raise HTTPException(400, "Candidate has no prior attempt for this round")
    active = [a for a in attempts if a.get("status") == "in_progress"]
    if active:
        raise HTTPException(409, "Candidate has an attempt still in progress")
    prev_numbers = sorted(a.get("attempt_number", 1) for a in attempts)
    # Unconsumed existing authorization?
    pend = await db.at_retakes.find_one({"campaign_id": body.campaign_id, "round_id": body.round_id,
                                         "candidate_id": body.candidate_id, "consumed": False})
    if pend:
        raise HTTPException(409, "An unused retake authorization already exists for this candidate/round")
    doc = {
        "campaign_id": body.campaign_id, "round_id": body.round_id, "candidate_id": body.candidate_id,
        "reason": body.reason, "admin": admin, "approved_at": C.now_utc(),
        "test_date": C.valid_date_str(body.test_date),
        "previous_attempt_numbers": prev_numbers, "new_attempt_number": (prev_numbers[-1] + 1) if prev_numbers else 2,
        "consumed": False,
    }
    res = await db.at_retakes.insert_one(doc)
    await C.audit("retake.authorize", admin, candidate_id=body.candidate_id, round_id=body.round_id, reason=body.reason)
    return {"id": C.sid(res.inserted_id), "new_attempt_number": doc["new_attempt_number"]}


# ═══════════════════════════ authorizations (participation + retake) ═══════════════════════════
AUTHZ_TYPES = {"repeat_same_campaign", "different_campaign", "round_retake"}


@admin_router.post("/authorizations")
async def create_authorization(body: AuthorizationIn, request: Request):
    """Explicit, audited Admin authorization for an additional participation or
    a round retake. One unconsumed authorization of a type per candidate/campaign."""
    admin = await C.require_admin(request)
    db = C.get_db()
    if body.type not in AUTHZ_TYPES:
        raise HTTPException(400, "Invalid authorization type")
    if not body.reason.strip():
        raise HTTPException(400, "A reason is required")
    cand = await db.at_candidates.find_one({"_id": C.oid(body.candidate_id)})
    if not cand:
        raise HTTPException(404, "Candidate not found")
    camp = await db.at_campaigns.find_one({"_id": C.oid(body.campaign_id)})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    test_date = C.valid_date_str(body.test_date)

    if body.type == "round_retake":
        if not body.round_id:
            raise HTTPException(400, "round_id is required for a round retake")
        # delegate to the retake ledger (consumed at round start)
        attempts = await db.at_attempts.find(
            {"campaign_id": body.campaign_id, "round_id": body.round_id, "candidate_id": body.candidate_id}).to_list(1000)
        if not attempts:
            raise HTTPException(400, "Candidate has no prior attempt for this round")
        if any(a.get("status") == "in_progress" for a in attempts):
            raise HTTPException(409, "Candidate has an attempt still in progress")
        if await db.at_retakes.find_one({"campaign_id": body.campaign_id, "round_id": body.round_id,
                                         "candidate_id": body.candidate_id, "consumed": False}):
            raise HTTPException(409, "An unused retake authorization already exists for this candidate/round")
        prev_numbers = sorted(a.get("attempt_number", 1) for a in attempts)
        doc = {"campaign_id": body.campaign_id, "round_id": body.round_id, "candidate_id": body.candidate_id,
               "reason": body.reason, "admin": admin, "approved_at": C.now_utc(), "test_date": test_date,
               "previous_attempt_numbers": prev_numbers,
               "new_attempt_number": (prev_numbers[-1] + 1) if prev_numbers else 2, "consumed": False}
        res = await db.at_retakes.insert_one(doc)
        await C.audit("authorize.round_retake", admin, candidate_id=body.candidate_id,
                      round_id=body.round_id, reason=body.reason)
        return {"id": C.sid(res.inserted_id), "type": body.type, "new_attempt_number": doc["new_attempt_number"]}

    # participation-level authorization (repeat_same_campaign / different_campaign)
    # For a different campaign, body.campaign_id is the TARGET campaign. We reuse
    # the candidate's CANONICAL identity: if no record exists in the target
    # campaign yet, create one from the source identity (exempt from the global
    # duplicate rule — this is the sanctioned multi-campaign path, not a new
    # identity). The candidate's test date for that campaign is set here.
    if body.type == "different_campaign":
        if body.campaign_id == cand.get("campaign_id"):
            raise HTTPException(400, "Choose a different campaign from the candidate's current one")
        tgt = await db.at_candidates.find_one(
            {"campaign_id": body.campaign_id, "email": C.norm_email(cand.get("email", ""))})
        if not tgt:
            new_doc = {
                "campaign_id": body.campaign_id, "name": cand.get("name"),
                "email": C.norm_email(cand.get("email", "")), "phone": C.norm_phone(cand.get("phone", "")),
                "job_role": cand.get("job_role", ""), "applicant_ref": cand.get("applicant_ref"),
                "test_date": test_date or cand.get("test_date"),
                "use_phone_as_password": cand.get("use_phone_as_password"),
                "password_hash": cand.get("password_hash"),
                "archived": False, "created_at": C.now_utc(), "created_by": admin,
                "canonical_of": C.sid(cand["_id"]),
            }
            ins = await db.at_candidates.insert_one(new_doc)
            target_candidate_id = C.sid(ins.inserted_id)
        else:
            target_candidate_id = C.sid(tgt["_id"])
            if test_date:
                await db.at_candidates.update_one({"_id": tgt["_id"]}, {"$set": {"test_date": test_date}})
    else:
        target_candidate_id = body.candidate_id
    if await db.at_participations.find_one({"campaign_id": body.campaign_id, "candidate_id": target_candidate_id,
                                            "status": "in_progress"}):
        raise HTTPException(409, "Candidate still has a participation in progress in this campaign")
    if await db.at_authorizations.find_one({"campaign_id": body.campaign_id, "candidate_id": target_candidate_id,
                                            "type": body.type, "consumed": False}):
        raise HTTPException(409, "An unused authorization of this type already exists for this candidate")
    doc = {"type": body.type, "campaign_id": body.campaign_id, "candidate_id": target_candidate_id,
           "round_id": None, "test_date": test_date, "reason": body.reason, "admin": admin,
           "created_at": C.now_utc(), "consumed": False}
    res = await db.at_authorizations.insert_one(doc)
    await C.audit(f"authorize.{body.type}", admin, candidate_id=target_candidate_id,
                  campaign_id=body.campaign_id, reason=body.reason, test_date=test_date)
    return {"id": C.sid(res.inserted_id), "type": body.type}


@admin_router.get("/campaigns/{cid}/authorizations")
async def list_authorizations(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    cand_cache = {}

    async def cname(cand_id):
        if cand_id not in cand_cache:
            cand_cache[cand_id] = await db.at_candidates.find_one({"_id": C.oid(cand_id)}) if cand_id else None
        c = cand_cache[cand_id] or {}
        return c.get("name", ""), c.get("email", "")

    items = []
    async for d in db.at_authorizations.find({"campaign_id": cid}).sort("created_at", -1):
        nm, em = await cname(d.get("candidate_id"))
        items.append({"id": C.sid(d["_id"]), "type": d.get("type"), "candidate_id": d.get("candidate_id"),
                      "candidate_name": nm, "candidate_email": em, "reason": d.get("reason"),
                      "admin": d.get("admin"), "test_date": d.get("test_date"),
                      "created_at": C.to_ist(C.parse_dt(d.get("created_at"))), "consumed": d.get("consumed")})
    async for d in db.at_retakes.find({"campaign_id": cid}).sort("approved_at", -1):
        nm, em = await cname(d.get("candidate_id"))
        items.append({"id": C.sid(d["_id"]), "type": "round_retake", "candidate_id": d.get("candidate_id"),
                      "candidate_name": nm, "candidate_email": em, "round_id": d.get("round_id"),
                      "reason": d.get("reason"), "admin": d.get("admin"), "test_date": d.get("test_date"),
                      "created_at": C.to_ist(C.parse_dt(d.get("approved_at"))), "consumed": d.get("consumed"),
                      "new_attempt_number": d.get("new_attempt_number")})
    return {"authorizations": items}


@admin_router.get("/campaigns/{cid}/retakes")
async def list_retakes(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    docs = await db.at_retakes.find({"campaign_id": cid}).sort("approved_at", -1).to_list(10000)
    return {"retakes": [{
        "id": C.sid(d["_id"]), "candidate_id": d.get("candidate_id"), "round_id": d.get("round_id"),
        "reason": d.get("reason"), "admin": d.get("admin"), "approved_at": C.to_ist(C.parse_dt(d.get("approved_at"))),
        "new_attempt_number": d.get("new_attempt_number"), "consumed": d.get("consumed"),
    } for d in docs]}


# ═══════════════════════════ dashboard ═══════════════════════════
@admin_router.get("/dashboard")
async def dashboard(request: Request):
    await C.require_admin(request)
    db = C.get_db()
    campaigns = await db.at_campaigns.count_documents({"status": {"$ne": "archived"}})
    published = await db.at_campaigns.count_documents({"status": "published"})
    candidates = await db.at_candidates.count_documents({})
    attempts = await db.at_attempts.count_documents({})
    completed = await db.at_attempts.count_documents({"status": {"$in": list(C.TERMINAL)}})
    shortlisted = await db.at_attempts.count_documents({"shortlisted": True})
    incidents = await db.at_incidents.count_documents({})
    return {
        "campaigns": campaigns, "published_campaigns": published, "candidates": candidates,
        "attempts": attempts, "completed_attempts": completed,
        "shortlisted": shortlisted, "incidents": incidents,
    }


# ═══════════════════════════ exports ═══════════════════════════
def _san(v) -> str:
    s = "" if v is None else str(v)
    if s and s[0] in ("=", "+", "-", "@"):
        return "'" + s
    return s


def _csv_response(headers: List[str], rows: List[List[Any]], filename: str) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    for r in rows:
        w.writerow([_san(x) for x in r])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@admin_router.get("/campaigns/{cid}/export/results.csv")
async def export_results(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    attempts = await db.at_attempts.find({"campaign_id": cid}).sort("started_at", -1).to_list(100000)
    cand_cache, round_cache = {}, {}
    rows = []
    for a in attempts:
        a = await C.maybe_expire(a)
        cid_, rid_ = a.get("candidate_id"), a.get("round_id")
        if cid_ not in cand_cache:
            cand_cache[cid_] = await db.at_candidates.find_one({"_id": C.oid(cid_)}) if cid_ else None
        if rid_ not in round_cache:
            round_cache[rid_] = await db.at_rounds.find_one({"_id": C.oid(rid_)}) if rid_ else None
        c = cand_cache[cid_] or {}
        r = round_cache[rid_] or {}
        answered = sum(1 for q in a.get("questions", []) if (a.get("answers") or {}).get(q["q_id"]))
        rows.append([
            cid_, c.get("name", ""), c.get("email", ""), c.get("phone", ""),
            r.get("name", ""), a.get("attempt_number"),
            C.to_ist(C.parse_dt(a.get("started_at"))), C.to_ist(C.parse_dt(a.get("submitted_at"))),
            round((a.get("duration_seconds_allowed") or 0) / 60, 1),
            a.get("time_taken_seconds"), a.get("remaining_seconds"),
            a.get("score"), a.get("max_score"), a.get("percentage"),
            ("Shortlisted" if a.get("shortlisted") else "Not Shortlisted") if a.get("shortlisted") is not None else "Pending",
            a.get("submission_reason"), answered, len(a.get("questions", [])) - answered,
        ])
    headers = ["Candidate ID", "Name", "Email", "Phone", "Round", "Attempt",
               "Start (IST)", "End (IST)", "Allowed (min)", "Time Taken (s)", "Remaining (s)",
               "Score", "Max", "Percentage", "Shortlist", "Submission Reason",
               "Answered", "Unanswered"]
    return _csv_response(headers, rows, f"results_{cid}.csv")


@admin_router.get("/campaigns/{cid}/export/answers.csv")
async def export_answers(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    # honour the same active filters as the consolidated view — only export
    # answers for the participations that match the current filter set
    _data, frows = await _filtered_consolidated(db, cid, request)
    allowed = {r["participation_id"] for r in frows}
    attempts = await db.at_attempts.find({"campaign_id": cid}).sort("started_at", -1).to_list(100000)
    cand_cache, round_cache = {}, {}
    rows = []
    for a in attempts:
        pkey = a.get("participation_id") or f'{a.get("candidate_id")}:{a.get("participation_number", 1)}'
        if pkey not in allowed:
            continue
        cid_ = a.get("candidate_id")
        rid_ = a.get("round_id")
        if cid_ not in cand_cache:
            cand_cache[cid_] = await db.at_candidates.find_one({"_id": C.oid(cid_)}) if cid_ else None
        if rid_ not in round_cache:
            round_cache[rid_] = await db.at_rounds.find_one({"_id": C.oid(rid_)}) if rid_ else None
        c = cand_cache[cid_] or {}
        rnd = round_cache[rid_] or {}
        answers = a.get("answers", {}) or {}
        for q in a.get("questions", []):
            rev = C.question_for_admin_review(q, answers.get(q["q_id"]))
            given = rev["candidate_selected_option_id"] if q["type"] == "mcq" else rev["candidate_text"]
            correct = q.get("_correct_option_id") if q["type"] == "mcq" else q.get("_correct_answer")
            rows.append([c.get("email", ""), rnd.get("name", ""), a.get("participation_number", 1),
                         a.get("attempt_number"), q["display_order"],
                         q.get("category", ""), q.get("text", ""), q.get("type"),
                         given, correct, rev["awarded"]])
    headers = ["Email", "Round", "Participation #", "Attempt", "Q#", "Category", "Question", "Type",
               "Candidate Answer", "Correct Answer", "Marks"]
    return _csv_response(headers, rows, f"answers_{cid}.csv")


# ═══════════════════════════ consolidated results (one row per participation) ═══════════════════════════
async def _consolidated_rows(db, cid: str) -> Dict[str, Any]:
    camp = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    round_ids = camp.get("round_ids") or []
    round_defs = []
    for rid in round_ids:
        r = await db.at_rounds.find_one({"_id": C.oid(rid)}, {"name": 1})
        round_defs.append({"id": rid, "name": (r or {}).get("name", "Round")})

    parts = await db.at_participations.find({"campaign_id": cid}).to_list(100000)
    # fallback: synthesize participations from attempts missing participation_id
    orphan = await db.at_attempts.find({"campaign_id": cid, "participation_id": None}).to_list(100000)
    cand_cache = {}
    # latest manual Admin decision per (participation_id, round_id)
    dec_map: Dict[tuple, Dict[str, Any]] = {}
    async for d in db.at_decisions.find({"campaign_id": cid}).sort("created_at", 1):
        dec_map[(d.get("participation_id"), d.get("round_id"))] = d

    async def cand(cid_):
        if cid_ not in cand_cache:
            cand_cache[cid_] = await db.at_candidates.find_one({"_id": C.oid(cid_)}) if cid_ else None
        return cand_cache[cid_] or {}

    rows = []

    def _cell(a):
        return {
            "attempt_id": C.sid(a["_id"]), "round_id": a.get("round_id"),
            "attempt_number": a.get("attempt_number"), "status": a.get("status"),
            "submission_reason": a.get("submission_reason"),
            "score": a.get("score"), "max_score": a.get("max_score"), "percentage": a.get("percentage"),
            "shortlisted": a.get("shortlisted"),
            "started_at": C.to_ist(C.parse_dt(a.get("started_at"))),
            "submitted_at": C.to_ist(C.parse_dt(a.get("submitted_at"))),
            "time_taken_sec": a.get("time_taken_seconds"), "remaining_sec": a.get("remaining_seconds"),
        }

    async def build_row(cand_id, pnum, part_doc, attempts):
        c = await cand(cand_id)
        pid = C.sid(part_doc["_id"]) if part_doc else f"{cand_id}:{pnum}"
        by_round = {}
        all_hist = {}
        for a in attempts:
            a = await C.maybe_expire(a)
            rid = a.get("round_id")
            all_hist.setdefault(rid, []).append(_cell(a))
            cur = by_round.get(rid)
            # prefer the latest terminal attempt; else the highest attempt number
            better = (cur is None
                      or (a.get("status") in C.TERMINAL and cur.get("status") not in C.TERMINAL)
                      or (a.get("attempt_number", 0) >= (cur.get("attempt_number") or 0)
                          and (a.get("status") in C.TERMINAL or cur.get("status") not in C.TERMINAL)))
            if better:
                by_round[rid] = _cell(a)
        # overlay automatic vs final (manual override) decision per round
        for rid, cell in by_round.items():
            auto = cell.get("shortlisted")
            dec = dec_map.get((pid, rid))
            cell["automatic_shortlisted"] = auto
            cell["automatic_result"] = C.automatic_decision(auto)
            cell["final_decision"] = dec.get("decision") if dec else C.automatic_decision(auto)
            cell["overridden"] = bool(dec)
            cell["decision_reason"] = dec.get("reason") if dec else None
            cell["decided_by"] = dec.get("admin") if dec else None
            cell["decided_at"] = C.to_ist(C.parse_dt(dec.get("created_at"))) if dec else None
        any_override = any(cell.get("overridden") for cell in by_round.values())
        # overall outcome along the campaign's round order — uses EFFECTIVE decision
        outcome = "not_started"
        if attempts:
            outcome = "in_progress"
            last_eff = None
            for rd in round_defs:
                cell = by_round.get(rd["id"])
                if not cell or cell.get("status") not in C.TERMINAL:
                    outcome = "in_progress"; last_eff = None; break
                last_eff = cell.get("final_decision")
                if last_eff == "rejected":
                    outcome = "rejected"; break
            else:
                outcome = "shortlisted" if last_eff == "shortlisted" else ("rejected" if last_eff == "rejected" else "completed")
        started = None
        if part_doc:
            started = part_doc.get("started_at")
        if not started and attempts:
            started = min((C.parse_dt(a.get("started_at")) for a in attempts if a.get("started_at")), default=None)
        return {
            "participation_id": pid,
            "candidate_id": cand_id, "candidate_name": c.get("name", ""),
            "candidate_email": c.get("email", ""), "candidate_phone": c.get("phone", ""),
            "job_role": c.get("job_role", ""),
            "participation_number": pnum,
            "test_date": (part_doc or {}).get("test_date") or c.get("test_date"),
            "started_at": C.to_ist(C.parse_dt(started)) if started else None,
            "authorized_by": (part_doc or {}).get("authorized_by"),
            "authorization_reason": (part_doc or {}).get("authorization_reason"),
            "rounds": by_round, "history": all_hist, "final_outcome": outcome,
            "has_override": any_override,
        }

    for p in parts:
        pid = C.sid(p["_id"])
        attempts = await db.at_attempts.find({"participation_id": pid}).to_list(100000)
        rows.append(await build_row(p.get("candidate_id"), p.get("participation_number", 1), p, attempts))

    # orphan attempts (pre-migration) grouped by candidate+participation_number
    if orphan:
        groups: Dict[tuple, list] = {}
        for a in orphan:
            groups.setdefault((a.get("candidate_id"), a.get("participation_number", 1)), []).append(a)
        for (cand_id, pnum), atts in groups.items():
            rows.append(await build_row(cand_id, pnum, None, atts))

    return {"rounds": round_defs, "rows": rows, "campaign_name": camp.get("name", "")}


def _filter_consolidated(rows, *, q="", outcome="", attended="", date_from="", date_to="",
                         round_id="", shortlisted="", submission_reason="", job_role=""):
    if q:
        ql = q.strip().lower()
        rows = [r for r in rows if ql in (r["candidate_name"] or "").lower()
                or ql in (r["candidate_email"] or "").lower() or ql in (r.get("candidate_phone") or "").lower()
                or ql in (r.get("job_role") or "").lower()]
    if job_role:
        jl = job_role.strip().lower()
        rows = [r for r in rows if jl in (r.get("job_role") or "").lower()]
    if outcome:
        rows = [r for r in rows if r["final_outcome"] == outcome]
    if attended == "attended":
        rows = [r for r in rows if r["final_outcome"] != "not_started"]
    elif attended == "not_attended":
        rows = [r for r in rows if r["final_outcome"] == "not_started"]
    elif attended == "in_progress":
        rows = [r for r in rows if r["final_outcome"] == "in_progress"]
    elif attended == "completed":
        rows = [r for r in rows if r["final_outcome"] in ("completed", "shortlisted", "rejected")]
    df, dt = C.valid_date_str(date_from), C.valid_date_str(date_to)
    if df:
        rows = [r for r in rows if (r.get("test_date") or "") >= df]
    if dt:
        rows = [r for r in rows if (r.get("test_date") or "") <= dt]
    if round_id:
        rows = [r for r in rows if (r.get("rounds") or {}).get(round_id)]
    if shortlisted in ("true", "false"):
        want = "shortlisted" if shortlisted == "true" else "rejected"
        rows = [r for r in rows if any((c or {}).get("final_decision") == want for c in (r.get("rounds") or {}).values())]
    if submission_reason:
        rows = [r for r in rows if any((c or {}).get("submission_reason") == submission_reason for c in (r.get("rounds") or {}).values())]
    return rows


@admin_router.get("/campaigns/{cid}/results-consolidated")
async def results_consolidated(cid: str, request: Request,
                               q: str = Query(""), outcome: str = Query(""),
                               date_from: str = Query(""), date_to: str = Query(""),
                               round_id: str = Query(""), shortlisted: str = Query(""),
                               submission_reason: str = Query(""), attended: str = Query(""),
                               job_role: str = Query(""),
                               sort_by: str = Query("candidate_name"), sort_dir: str = Query("asc"),
                               page: int = Query(1), page_size: int = Query(25)):
    await C.require_admin(request)
    db = C.get_db()
    data = await _consolidated_rows(db, cid)
    rows = _filter_consolidated(data["rows"], q=q, outcome=outcome, attended=attended,
                                date_from=date_from, date_to=date_to, round_id=round_id,
                                shortlisted=shortlisted, submission_reason=submission_reason,
                                job_role=job_role)
    def _key(r):
        if sort_by == "participation_number":
            return r.get("participation_number") or 0
        if sort_by == "test_date":
            return r.get("test_date") or ""
        if sort_by == "outcome":
            return r.get("final_outcome") or ""
        return (r.get(sort_by) or "").lower() if isinstance(r.get(sort_by), str) else (r.get(sort_by) or "")
    rows = sorted(rows, key=_key, reverse=(sort_dir == "desc"))
    total = len(rows)
    page = max(1, page); page_size = max(1, min(200, page_size))
    start = (page - 1) * page_size
    paged = rows[start:start + page_size]
    return {"rounds": data["rounds"], "campaign_name": data["campaign_name"],
            "total": total, "page": page, "page_size": page_size, "rows": paged}


def _round_cols():
    return ["Score", "Max", "%", "Status", "Automatic Result", "Final Decision", "Admin Override",
            "Decision Reason", "Start (IST)", "End (IST)",
            "Time Taken (s)", "Remaining (s)", "Submission Reason", "Attempt"]


def _consolidated_record(r, round_defs):
    base = [r["candidate_name"], r["candidate_email"], r["candidate_phone"], r["job_role"],
            r["participation_number"], r["test_date"] or "", r["started_at"] or "",
            r["final_outcome"]]
    for rd in round_defs:
        cell = (r.get("rounds") or {}).get(rd["id"])
        if cell:
            base += [cell.get("score"), cell.get("max_score"), cell.get("percentage"), cell.get("status"),
                     cell.get("automatic_result") or "pending", cell.get("final_decision") or "pending",
                     ("Yes" if cell.get("overridden") else "No"), cell.get("decision_reason") or "",
                     cell.get("started_at") or "", cell.get("submitted_at") or "",
                     cell.get("time_taken_sec"), cell.get("remaining_sec"),
                     cell.get("submission_reason") or "", cell.get("attempt_number")]
        else:
            base += ["", "", "", "not_attempted", "", "", "", "", "", "", "", "", "", ""]
    return base


def _consolidated_headers(round_defs):
    headers = ["Candidate", "Email", "Phone", "Job Role", "Participation #", "Test Date (IST)",
               "Started (IST)", "Outcome"]
    for rd in round_defs:
        headers += [f"{rd['name']} · {c}" for c in _round_cols()]
    return headers


async def _filtered_consolidated(db, cid, request):
    """Shared by exports: build consolidated rows then apply the same URL filters."""
    data = await _consolidated_rows(db, cid)
    qp = request.query_params
    rows = _filter_consolidated(data["rows"],
                                q=qp.get("q", ""), outcome=qp.get("outcome", ""),
                                attended=qp.get("attended", ""), date_from=qp.get("date_from", ""),
                                date_to=qp.get("date_to", ""), round_id=qp.get("round_id", ""),
                                shortlisted=qp.get("shortlisted", ""),
                                submission_reason=qp.get("submission_reason", ""),
                                job_role=qp.get("job_role", ""))
    return data, rows


@admin_router.get("/campaigns/{cid}/export/consolidated.csv")
async def export_consolidated_csv(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    data, rows = await _filtered_consolidated(db, cid, request)
    headers = _consolidated_headers(data["rounds"])
    out = [_consolidated_record(r, data["rounds"]) for r in rows]
    return _csv_response(headers, out, f"consolidated_{cid}.csv")


@admin_router.get("/campaigns/{cid}/export/consolidated.xlsx")
async def export_consolidated_xlsx(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    data, rows = await _filtered_consolidated(db, cid, request)
    headers = _consolidated_headers(data["rounds"])
    wb = Workbook()
    ws = wb.active
    ws.title = "Consolidated Results"
    ws.append(headers)
    hf = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="4F46E5")
    for cell in ws[1]:
        cell.font = hf
        cell.fill = fill
    for r in rows:
        ws.append([_san(x) for x in _consolidated_record(r, data["rounds"])])
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return Response(content=buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="consolidated_{cid}.xlsx"'})


# ═══════════════════════════ full result (one participation, all rounds/attempts) ═══════════════════════════
@admin_router.get("/campaigns/{cid}/full-result")
async def full_result(cid: str, request: Request,
                      candidate_id: str = Query(...), participation_number: int = Query(1)):
    """Complete history for ONE campaign participation: candidate + campaign info,
    every round in configured order, every attempt (with question-wise review and
    incidents) and the full Admin decision history. Historical snapshots are
    returned exactly as stored — nothing is recomputed from the live question bank."""
    await C.require_admin(request)
    db = C.get_db()
    camp = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    cand = await db.at_candidates.find_one({"_id": C.oid(candidate_id)})
    if not cand:
        raise HTTPException(404, "Candidate not found")
    part = await db.at_participations.find_one(
        {"campaign_id": cid, "candidate_id": candidate_id, "participation_number": participation_number})
    pid = C.sid(part["_id"]) if part else f"{candidate_id}:{participation_number}"
    # attempts for this participation (real pid or orphan fallback)
    if part:
        attempts = await db.at_attempts.find({"participation_id": pid}).to_list(100000)
    else:
        attempts = await db.at_attempts.find(
            {"campaign_id": cid, "candidate_id": candidate_id,
             "participation_number": participation_number, "participation_id": None}).to_list(100000)

    round_ids = camp.get("round_ids") or []
    round_cache = {}
    by_round_attempts: Dict[str, List[Dict[str, Any]]] = {}
    for a in attempts:
        a2 = await C.maybe_expire(a)
        by_round_attempts.setdefault(a2.get("round_id"), []).append(a2)

    async def _attempt_full(a):
        answers = a.get("answers", {}) or {}
        qs = a.get("questions", []) or []
        review = [C.question_for_admin_review(q, answers.get(q["q_id"])) for q in qs]
        answered = sum(1 for q in qs if answers.get(q["q_id"]))
        correct = sum(1 for r in review if r.get("awarded"))
        incidents = await db.at_incidents.find({"attempt_id": C.sid(a["_id"])}).sort("detected_at", 1).to_list(1000)
        retake_info = None
        if (a.get("attempt_number") or 1) > 1:
            rt = await db.at_retakes.find_one(
                {"campaign_id": cid, "round_id": a.get("round_id"), "candidate_id": candidate_id,
                 "new_attempt_number": a.get("attempt_number")})
            if rt:
                retake_info = {"reason": rt.get("reason"), "admin": rt.get("admin")}
        return {
            "attempt_id": C.sid(a["_id"]), "attempt_number": a.get("attempt_number"),
            "status": a.get("status"), "submission_reason": a.get("submission_reason"),
            "started_at": C.to_ist(C.parse_dt(a.get("started_at"))),
            "submitted_at": C.to_ist(C.parse_dt(a.get("submitted_at"))),
            "duration_allowed_min": round((a.get("duration_seconds_allowed") or 0) / 60, 1),
            "time_taken_sec": a.get("time_taken_seconds"), "remaining_sec": a.get("remaining_seconds"),
            "score": a.get("score"), "max_score": a.get("max_score"), "percentage": a.get("percentage"),
            "correct": correct, "incorrect": answered - correct, "unanswered": len(qs) - answered,
            "automatic_shortlisted": a.get("shortlisted"),
            "retake_authorization": retake_info,
            "questions": review,
            "incidents": [{
                "event_type": i.get("event_type"), "detected_at": C.to_ist(C.parse_dt(i.get("detected_at"))),
                "duration_seconds": i.get("duration_seconds"), "threshold": i.get("threshold"),
                "outcome": i.get("outcome"), "source": i.get("source")} for i in incidents],
        }

    rounds_out = []
    for order, rid in enumerate(round_ids, start=1):
        if rid not in round_cache:
            round_cache[rid] = await db.at_rounds.find_one({"_id": C.oid(rid)})
        rnd = round_cache[rid] or {}
        atts = sorted(by_round_attempts.get(rid, []), key=lambda x: x.get("attempt_number", 1))
        latest = None
        for a in atts:
            if a.get("status") in C.TERMINAL:
                latest = a
        if latest is None and atts:
            latest = atts[-1]
        auto = latest.get("shortlisted") if latest else None
        dec = await C.latest_decision(pid, rid)
        dec_hist = await db.at_decisions.find(
            {"participation_id": pid, "round_id": rid}).sort("created_at", 1).to_list(1000)
        rounds_out.append({
            "round_id": rid, "round_number": order, "round_name": rnd.get("name", "Round"),
            "duration_minutes": rnd.get("duration_minutes"),
            "shortlist_threshold": rnd.get("shortlist_threshold"),
            "status": (latest or {}).get("status") if latest else "not_attempted",
            "automatic_result": C.automatic_decision(auto),
            "final_decision": dec.get("decision") if dec else C.automatic_decision(auto),
            "overridden": bool(dec),
            "attempts": [await _attempt_full(a) for a in atts],
            "decision_history": [{
                "decision": d.get("decision"), "previous_effective": d.get("previous_effective"),
                "automatic_result": d.get("automatic_result"), "reason": d.get("reason"),
                "admin": d.get("admin"), "created_at": C.to_ist(C.parse_dt(d.get("created_at")))}
                for d in dec_hist],
        })

    started = (part or {}).get("started_at")
    if not started and attempts:
        started = min((C.parse_dt(a.get("started_at")) for a in attempts if a.get("started_at")), default=None)
    overall = "not_started"
    if attempts:
        overall = "in_progress"
        last_eff = None
        for rr in rounds_out:
            if rr["status"] not in C.TERMINAL:
                overall = "in_progress"; last_eff = None; break
            last_eff = rr["final_decision"]
            if last_eff == "rejected":
                overall = "rejected"; break
        else:
            overall = "shortlisted" if last_eff == "shortlisted" else ("rejected" if last_eff == "rejected" else "completed")
    return {
        "candidate": {"id": candidate_id, "name": cand.get("name"), "email": cand.get("email"),
                      "phone": cand.get("phone", ""), "job_role": cand.get("job_role", "")},
        "campaign": {"id": cid, "name": camp.get("name")},
        "participation_id": pid, "participation_number": participation_number,
        "test_date": (part or {}).get("test_date") or cand.get("test_date"),
        "participation_status": (part or {}).get("status") or overall,
        "started_at": C.to_ist(C.parse_dt(started)) if started else None,
        "final_outcome": overall,
        "authorized_by": (part or {}).get("authorized_by"),
        "authorization_reason": (part or {}).get("authorization_reason"),
        "rounds": rounds_out,
    }


# ═══════════════════════════ admin shortlist/reject decision override ═══════════════════════════
@admin_router.post("/decisions")
async def create_decision(body: DecisionIn, request: Request):
    """Record an Admin shortlist/reject override for ONE round of ONE participation.
    Automatic scores are never touched — only the recruitment/eligibility decision.
    Every event is appended immutably with the mandatory reason and admin identity."""
    admin = await C.require_admin(request)
    db = C.get_db()
    if body.decision not in ("shortlisted", "rejected"):
        raise HTTPException(400, "Decision must be 'shortlisted' or 'rejected'")
    if not body.reason.strip():
        raise HTTPException(400, "A reason is required for a decision override")
    cand = await db.at_candidates.find_one({"_id": C.oid(body.candidate_id)})
    if not cand:
        raise HTTPException(404, "Candidate not found")
    rnd = await db.at_rounds.find_one({"_id": C.oid(body.round_id)})
    if not rnd:
        raise HTTPException(404, "Round not found")
    # resolve the frozen automatic result for this round/participation
    if body.participation_id and ":" not in body.participation_id:
        latest_attempt = await db.at_attempts.find_one(
            {"participation_id": body.participation_id, "round_id": body.round_id,
             "status": {"$in": list(C.TERMINAL)}}, sort=[("attempt_number", -1)])
    else:
        latest_attempt = await db.at_attempts.find_one(
            {"campaign_id": body.campaign_id, "candidate_id": body.candidate_id, "round_id": body.round_id,
             "status": {"$in": list(C.TERMINAL)}}, sort=[("attempt_number", -1)])
    automatic = C.automatic_decision((latest_attempt or {}).get("shortlisted"))
    prev = await C.latest_decision(body.participation_id, body.round_id)
    previous_effective = prev.get("decision") if prev else automatic
    # idempotency: ignore an identical decision re-submitted within 10s (double-click)
    if prev and prev.get("decision") == body.decision and (prev.get("reason") or "") == body.reason.strip():
        age = (C.now_utc() - C.parse_dt(prev.get("created_at"))).total_seconds() if prev.get("created_at") else 999
        if age < 10:
            return {"id": C.sid(prev["_id"]), "decision": body.decision, "automatic_result": automatic,
                    "previous_effective": prev.get("previous_effective"), "progression_conflict": False,
                    "idempotent": True}
    doc = {
        "campaign_id": body.campaign_id, "candidate_id": body.candidate_id,
        "participation_id": body.participation_id, "round_id": body.round_id,
        "decision": body.decision, "automatic_result": automatic,
        "previous_effective": previous_effective, "reason": body.reason.strip(),
        "admin": admin, "created_at": C.now_utc(),
    }
    res = await db.at_decisions.insert_one(doc)
    # flag a progression conflict if a later round was already attempted and this is a rejection
    conflict = False
    if body.decision == "rejected":
        camp = await db.at_campaigns.find_one({"_id": C.oid(body.campaign_id)})
        rids = (camp or {}).get("round_ids") or []
        if body.round_id in rids:
            later = rids[rids.index(body.round_id) + 1:]
            if later:
                q = {"campaign_id": body.campaign_id, "candidate_id": body.candidate_id,
                     "round_id": {"$in": later}}
                if body.participation_id and ":" not in body.participation_id:
                    q["participation_id"] = body.participation_id
                conflict = await db.at_attempts.count_documents(q) > 0
    if conflict:
        await C.log_review("decision_progression_conflict", body.campaign_id,
                           candidate_id=body.candidate_id, round_id=body.round_id, severity="warning",
                           detail="Candidate was rejected for a round after a later round was already attempted — review progression.")
    await C.audit("decision.override", admin, candidate_id=body.candidate_id, campaign_id=body.campaign_id,
                  round_id=body.round_id, decision=body.decision, automatic=automatic, reason=body.reason.strip())
    return {"id": C.sid(res.inserted_id), "decision": body.decision, "automatic_result": automatic,
            "previous_effective": previous_effective, "progression_conflict": conflict}



# ═══════════════════════════ operational review queue ═══════════════════════════
@admin_router.get("/review-queue")
async def review_queue(request: Request, campaign_id: str = Query(""),
                       include_resolved: bool = Query(False)):
    await C.require_admin(request)
    db = C.get_db()
    q: Dict[str, Any] = {}
    if campaign_id:
        q["campaign_id"] = campaign_id
    if not include_resolved:
        q["resolved"] = False
    docs = await db.at_review_queue.find(q).sort("created_at", -1).to_list(5000)
    cand_cache = {}
    out = []
    for d in docs:
        cid_ = d.get("candidate_id")
        if cid_ and cid_ not in cand_cache:
            cand_cache[cid_] = await db.at_candidates.find_one({"_id": C.oid(cid_)})
        c = cand_cache.get(cid_) or {}
        out.append({"id": C.sid(d["_id"]), "kind": d.get("kind"), "campaign_id": d.get("campaign_id"),
                    "candidate_name": c.get("name", ""), "candidate_email": c.get("email", ""),
                    "round_id": d.get("round_id"), "attempt_id": d.get("attempt_id"),
                    "detail": d.get("detail"), "severity": d.get("severity"),
                    "created_at": C.to_ist(C.parse_dt(d.get("created_at"))), "resolved": d.get("resolved")})
    return {"items": out}


@admin_router.post("/review-queue/{item_id}/resolve")
async def resolve_review(item_id: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    await db.at_review_queue.update_one({"_id": C.oid(item_id)},
                                        {"$set": {"resolved": True, "resolved_by": admin, "resolved_at": C.now_utc()}})
    await C.audit("review.resolve", admin, item_id=item_id)
    return {"ok": True}


# ═══════════════════════════ admin preview (no writes, no answer keys) ═══════════════════════════
@admin_router.get("/rounds/{rid}/preview")
async def admin_round_preview(rid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    if not r:
        raise HTTPException(404, "Round not found")
    data = await C.preview_questions(r)
    return {"round": _round_out(r), **data}


@admin_router.post("/rounds/{rid}/preview-link")
async def round_preview_link(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    r = await db.at_rounds.find_one({"_id": C.oid(rid)})
    if not r:
        raise HTTPException(404, "Round not found")
    token = C.issue_preview_token(rid, None)
    base = C.base_url()
    await C.audit("round.preview_link", admin, round_id=rid)
    return {"token": token, "url": (f"{base}/assessment/preview/{token}" if base else f"/assessment/preview/{token}")}


@admin_router.get("/campaigns/{cid}/preview")
async def admin_campaign_preview(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    camp = await db.at_campaigns.find_one({"_id": C.oid(cid)})
    if not camp:
        raise HTTPException(404, "Campaign not found")
    rounds = []
    for rid in (camp.get("round_ids") or []):
        r = await db.at_rounds.find_one({"_id": C.oid(rid)})
        if r:
            data = await C.preview_questions(r)
            rounds.append({"round": _round_out(r), **data})
    return {"campaign": _campaign_out(camp), "rounds": rounds}


@admin_router.get("/config")
async def assess_config(request: Request):
    await C.require_admin(request)
    base = C.base_url()
    return {"base_url": base,
            "candidate_url_template": f"{base}/assessment/{{slug}}" if base else "/assessment/{slug}",
            "candidate_id_url_template": f"{base}/assessment/{{campaign_id}}" if base else "/assessment/{campaign_id}"}


# ═══════════════════════════ persistent image storage (MongoDB-backed) ═══════════════════════════
@admin_router.post("/questions/upload-image-file")
async def upload_image_persistent(request: Request):
    """Store an admin-uploaded question image in MongoDB (persistent, survives
    redeploys — no dependency on ephemeral deployment filesystem). Organised by
    round/question. Returns a relative URL served by GET /api/assess/image/{id}."""
    admin = await C.require_admin(request)
    db = C.get_db()
    payload = await request.json()
    data_url = payload.get("data_url", "")
    round_id = payload.get("round_id")
    question_logical_id = payload.get("question_logical_id")
    if not data_url.startswith("data:image/"):
        raise HTTPException(400, "Invalid image")
    try:
        header, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
    except Exception:
        raise HTTPException(400, "Invalid image encoding")
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(400, "Image too large (max 2MB)")
    fmt = header.split("/")[1].split(";")[0].lower()
    if fmt not in ("png", "jpeg", "jpg", "webp", "gif"):
        raise HTTPException(400, "Unsupported image format")
    content_type = "image/" + ("jpeg" if fmt == "jpg" else fmt)
    from bson.binary import Binary
    rnd = await db.at_rounds.find_one({"_id": C.oid(round_id)}) if round_id else None
    slug = C.slugify((rnd or {}).get("name", "")) if rnd else "round"
    filename = (payload.get("filename") or "").strip()
    if filename:
        # round image library: reject duplicate filename (never silently overwrite)
        if await db.at_images.find_one({"round_id": round_id, "filename": filename}):
            raise HTTPException(409, f"An image named '{filename}' already exists in this round. Rename it or remove the existing one.")
    doc = {"round_id": round_id, "round_slug": slug, "filename": filename or None,
           "question_logical_id": question_logical_id,
           "content_type": content_type, "size": len(raw), "data": Binary(raw),
           "created_at": C.now_utc(), "created_by": admin}
    res = await db.at_images.insert_one(doc)
    iid = C.sid(res.inserted_id)
    url = (f"/api/assess/assets/rounds/{slug}/images/{filename}" if filename else f"/api/assess/image/{iid}")
    await C.audit("image.upload", admin, image_id=iid, round_id=round_id, filename=filename or None)
    return {"image_url": url, "image_id": iid, "filename": filename or None}


@admin_router.delete("/rounds/{rid}/images/{image_id}")
async def delete_round_image(rid: str, image_id: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    res = await db.at_images.delete_one({"_id": C.oid(image_id), "round_id": rid})
    if not res.deleted_count:
        raise HTTPException(404, "Image not found")
    await C.audit("image.delete", admin, image_id=image_id, round_id=rid)
    return {"ok": True}


@admin_router.get("/rounds/{rid}/images")
async def list_round_images(rid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    out = []
    async for d in db.at_images.find({"round_id": rid}).sort("created_at", -1):
        iid = C.sid(d["_id"])
        fn = d.get("filename")
        slug = d.get("round_slug") or "round"
        out.append({"id": iid, "filename": fn, "size": d.get("size"),
                    "url": (f"/api/assess/assets/rounds/{slug}/images/{fn}" if fn else f"/api/assess/image/{iid}")})
    return {"images": out}


# ═══════════════════════════ bulk question upload (CSV / XLSX) ═══════════════════════════
def _norm_qtext(s: str) -> str:
    return " ".join(str(s or "").split()).lower()


def _parse_question_rows(filename: str, raw: bytes) -> List[Dict[str, Any]]:
    name = (filename or "").lower()
    records: List[Dict[str, str]] = []
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(h or "").strip().lower() for h in rows[0]]
        for r in rows[1:]:
            if r is None or all(v in (None, "") for v in r):
                continue
            records.append({headers[i]: ("" if i >= len(r) or r[i] is None else str(r[i])) for i in range(len(headers))})
    else:
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        for r in reader:
            records.append({(k or "").strip().lower(): (v or "") for k, v in r.items()})
    return records


@admin_router.post("/questions/bulk-upload-file")
async def bulk_upload_questions_file(request: Request):
    """Row-level validated CSV/XLSX question import with duplicate detection.
    Columns: text, type, category, option1..option6, correct_option (1-based,
    MCQ), correct_answer (non-MCQ)."""
    admin = await C.require_admin(request)
    db = C.get_db()
    payload = await request.json()
    round_id = payload.get("round_id")
    filename = payload.get("filename", "upload.csv")
    content_b64 = payload.get("content_b64", "")
    if not round_id:
        raise HTTPException(400, "round_id is required")
    if not await db.at_rounds.find_one({"_id": C.oid(round_id)}):
        raise HTTPException(404, "Round not found")
    try:
        raw = base64.b64decode(content_b64.split(",", 1)[-1])
    except Exception:
        raise HTTPException(400, "Could not decode the uploaded file")
    try:
        records = _parse_question_rows(filename, raw)
    except Exception as e:
        raise HTTPException(400, f"Could not parse file: {e}")
    if not records:
        raise HTTPException(400, "The file has no data rows")

    existing_keys = set()
    async for q in db.at_questions.find({"round_id": round_id, "active": True}, {"text": 1, "type": 1}):
        existing_keys.add((_norm_qtext(q.get("text")), q.get("type")))

    created, errors, dup_skipped = 0, [], 0
    seen_in_file = set()
    for i, row in enumerate(records):
        rn = i + 2  # account for header row
        try:
            text = (row.get("text") or row.get("question") or "").strip()
            qtype = (row.get("type") or "mcq").strip().lower()
            category = (row.get("category") or "General").strip() or "General"
            if not text:
                errors.append({"row": rn, "error": "Missing question text"}); continue
            key = (_norm_qtext(text), qtype)
            if key in seen_in_file:
                dup_skipped += 1; errors.append({"row": rn, "error": "Duplicate of an earlier row in this file"}); continue
            if key in existing_keys:
                dup_skipped += 1; errors.append({"row": rn, "error": "Already exists in this round"}); continue
            opts, correct_option_id, correct_answer = [], None, None
            if qtype == "mcq":
                for n in range(1, 7):
                    v = (row.get(f"option{n}") or "").strip()
                    if v:
                        opts.append({"id": f"o{n}", "text": v, "image_url": ""})
                if len(opts) < 2:
                    errors.append({"row": rn, "error": "MCQ needs at least 2 options"}); continue
                co = (row.get("correct_option") or row.get("correct") or "").strip()
                if not co.isdigit() or not (1 <= int(co) <= len(opts)):
                    errors.append({"row": rn, "error": f"correct_option must be 1..{len(opts)}"}); continue
                correct_option_id = f"o{int(co)}"
            else:
                correct_answer = (row.get("correct_answer") or row.get("answer") or "")
                if correct_answer == "":
                    errors.append({"row": rn, "error": "correct_answer is required for non-MCQ"}); continue
            image_url = ""
            img_fn = (row.get("image_filename") or "").strip()
            if img_fn:
                imgdoc = await db.at_images.find_one({"round_id": round_id, "filename": img_fn})
                if not imgdoc:
                    errors.append({"row": rn, "error": f"Image '{img_fn}' is not in this round's image library"}); continue
                image_url = f"/api/assess/assets/rounds/{imgdoc.get('round_slug') or 'round'}/images/{img_fn}"
            body = QuestionIn(round_id=round_id, text=text, type=qtype, category=category,
                              options=[QuestionOption(**o) for o in opts],
                              correct_option_id=correct_option_id, correct_answer=correct_answer)
            _validate_question(body)
            await db.at_questions.insert_one({
                "round_id": round_id, "logical_id": C.new_logical_id(), "version": 1,
                "text": body.text, "type": body.type, "category": body.category,
                "image_url": image_url, "options": [o.dict() for o in body.options],
                "correct_option_id": body.correct_option_id, "correct_answer": body.correct_answer,
                "marks": 1, "active": True,
                "created_at": C.now_utc(), "created_by": admin, "updated_at": C.now_utc(),
            })
            seen_in_file.add(key)
            existing_keys.add(key)
            created += 1
        except Exception as e:
            errors.append({"row": rn, "error": str(getattr(e, "detail", e))})
    await C.audit("question.bulk_upload", admin, round_id=round_id, created=created)
    return {"created": created, "duplicates_skipped": dup_skipped, "errors": errors,
            "total_rows": len(records)}


# ═══════════════════════════ candidate CSV/XLSX import (validate → confirm) ═══════════════════════════
CANDIDATE_COLUMNS = ["name", "email", "phone", "campaign_id", "campaign_name", "test_date",
                     "use_phone_as_password", "password", "job_role"]


def _parse_rows(filename: str, raw: bytes) -> List[Dict[str, str]]:
    name = (filename or "").lower()
    records: List[Dict[str, str]] = []
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        headers = [str(h or "").strip().lower() for h in rows[0]]
        for r in rows[1:]:
            if r is None or all(v in (None, "") for v in r):
                continue
            records.append({headers[i]: ("" if i >= len(r) or r[i] is None else str(r[i])) for i in range(len(headers))})
    else:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace")))
        for r in reader:
            records.append({(k or "").strip().lower(): (v or "") for k, v in r.items()})
    return records


def _yesno(v) -> Optional[bool]:
    s = str(v or "").strip().lower()
    if s in ("yes", "y", "true", "1"):
        return True
    if s in ("no", "n", "false", "0"):
        return False
    return None


async def _validate_candidate_rows(db, records):
    """Returns (valid_rows, errors). Never writes. Masks passwords in previews.
    Rejects duplicates by normalized email OR phone — both against other rows in
    the same file (both conflicting rows flagged) and against every existing
    assessment candidate (global, incl. archived)."""
    # pass 1: parse + basic validation
    jr_cat = await _known_job_roles(db)
    parsed = []
    for i, row in enumerate(records):
        rn = i + 2
        p = {"row": rn, "error": None}
        name = (row.get("name") or "").strip()
        email = C.norm_email(row.get("email") or "")
        phone = C.norm_phone(row.get("phone") or "")
        test_date = C.valid_date_str(row.get("test_date"))
        upap = _yesno(row.get("use_phone_as_password"))
        password = (row.get("password") or "").strip()
        raw_upap = str(row.get("use_phone_as_password") or "").strip()
        job_role, jr_err = _validate_job_role(row.get("job_role") or "", jr_cat)
        camp = cerr = None
        if not name:
            p["error"] = "Missing candidate name"
        elif "@" not in email:
            p["error"] = "Invalid email"
        elif jr_err:
            p["error"] = jr_err
        else:
            camp, cerr = await C.match_campaign(row.get("campaign_id"), row.get("campaign_name"))
            if cerr:
                p["error"] = cerr
            elif not test_date:
                p["error"] = "Invalid or missing test_date (YYYY-MM-DD)"
            elif raw_upap and upap is None:
                p["error"] = "use_phone_as_password must be YES or NO"
            elif upap is True and not phone:
                p["error"] = "Phone is required when use_phone_as_password is YES"
            elif upap is False and not password:
                p["error"] = "Password required because use_phone_as_password is NO"
        p.update({"name": name, "email": email, "phone": phone, "test_date": test_date,
                  "use_phone_as_password": upap, "password": password, "job_role": job_role,
                  "campaign": camp})
        parsed.append(p)

    # pass 2: within-file duplicate groups (normalized email / phone), global across the file
    email_rows, phone_rows = {}, {}
    for p in parsed:
        if p["error"]:
            continue
        if p["email"]:
            email_rows.setdefault(p["email"], []).append(p["row"])
        if p["phone"]:
            phone_rows.setdefault(p["phone"], []).append(p["row"])
    dup_email_rows = {r for rows in email_rows.values() if len(rows) > 1 for r in rows}
    dup_phone_rows = {r for rows in phone_rows.values() if len(rows) > 1 for r in rows}

    valid, errors = [], []
    for p in parsed:
        rn = p["row"]
        if p["error"]:
            errors.append({"row": rn, "error": p["error"]})
            continue
        file_errs = []
        if rn in dup_email_rows:
            others = [r for r in email_rows[p["email"]] if r != rn]
            file_errs.append(f"Duplicate email in file (also row{'s' if len(others) > 1 else ''} {', '.join(map(str, others))})")
        if rn in dup_phone_rows:
            others = [r for r in phone_rows[p["phone"]] if r != rn]
            file_errs.append(f"Duplicate phone in file (also row{'s' if len(others) > 1 else ''} {', '.join(map(str, others))})")
        # global DB conflict
        conflicts = await C.identity_conflicts(p["email"], p["phone"])
        for cf in conflicts:
            c = cf["candidate"]
            file_errs.append(f"{'/'.join(cf['fields'])} already exists: {c['name']} <{c['email']}> {c['phone']}")
        if file_errs:
            errors.append({"row": rn, "error": "; ".join(file_errs),
                           "conflicts": conflicts})
            continue
        camp = p["campaign"]
        valid.append({"row": rn, "name": p["name"], "email": p["email"], "phone": p["phone"],
                      "campaign_id": C.sid(camp["_id"]), "campaign_name": camp.get("name"),
                      "test_date": p["test_date"], "use_phone_as_password": p["use_phone_as_password"],
                      "_password": p["password"], "job_role": p.get("job_role", ""),
                      "password_masked": ("•" * 8 if p["password"] else "")})
    return valid, errors


@admin_router.post("/candidates/import/validate")
async def import_validate(request: Request):
    await C.require_admin(request)
    db = C.get_db()
    payload = await request.json()
    try:
        raw = base64.b64decode((payload.get("content_b64") or "").split(",", 1)[-1])
    except Exception:
        raise HTTPException(400, "Could not decode the uploaded file")
    try:
        records = _parse_rows(payload.get("filename", "c.csv"), raw)
    except Exception as e:
        raise HTTPException(400, f"Could not parse file: {e}")
    if not records:
        raise HTTPException(400, "The file has no data rows")
    valid, errors = await _validate_candidate_rows(db, records)
    preview = [{k: v for k, v in r.items() if k != "_password"} for r in valid]
    return {"valid_count": len(valid), "error_count": len(errors), "total_rows": len(records),
            "valid": preview, "errors": errors}


@admin_router.post("/candidates/import/confirm")
async def import_confirm(request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    payload = await request.json()
    try:
        raw = base64.b64decode((payload.get("content_b64") or "").split(",", 1)[-1])
    except Exception:
        raise HTTPException(400, "Could not decode the uploaded file")
    records = _parse_rows(payload.get("filename", "c.csv"), raw)
    valid, errors = await _validate_candidate_rows(db, records)
    created = 0
    for r in valid:
        body = CandidateIn(name=r["name"], email=r["email"], phone=r["phone"], test_date=r["test_date"],
                           use_phone_as_password=r["use_phone_as_password"],
                           password=r["_password"] or None, job_role=r.get("job_role", ""))
        try:
            camp = await db.at_campaigns.find_one({"_id": C.oid(r["campaign_id"])})
            await _create_candidate(db, r["campaign_id"], body, camp.get("login_method", "password"), admin)
            created += 1
        except HTTPException as e:
            errors.append({"row": r["row"], "error": e.detail})
    await C.audit("candidate.import_confirm", admin, created=created)
    return {"created": created, "errors": errors}


@admin_router.post("/candidates/bulk-update")
async def bulk_update_candidates(request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    payload = await request.json()
    ids = [C.oid(x) for x in payload.get("candidate_ids", [])]
    action = payload.get("action")
    updated = 0
    if action == "set_test_date":
        d = C.valid_date_str(payload.get("test_date"))
        if not d:
            raise HTTPException(400, "Valid test_date required")
        updated = (await db.at_candidates.update_many({"_id": {"$in": ids}}, {"$set": {"test_date": d}})).modified_count
    elif action == "archive":
        updated = (await db.at_candidates.update_many({"_id": {"$in": ids}}, {"$set": {"archived": True, "archived_at": C.now_utc()}})).modified_count
    elif action == "unarchive":
        updated = (await db.at_candidates.update_many({"_id": {"$in": ids}}, {"$set": {"archived": False}})).modified_count
    else:
        raise HTTPException(400, "Unsupported bulk action")
    await C.audit("candidate.bulk_update", admin, action=action, count=updated)
    return {"ok": True, "updated": updated}


# ═══════════════════════════ sample templates ═══════════════════════════
def _xlsx_response(headers, rows, filename):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active; ws.append(headers)
    for r in rows:
        ws.append([_san(x) for x in r])
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    return Response(content=buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


_CAND_SAMPLE = [
    ["Arun Kumar", "arun@example.com", "9876543210", "", "Software Developer Assessment", "2026-12-10", "YES", "", "Software Developer"],
    ["Priya S", "priya@example.com", "9876543211", "", "Support Executive Assessment", "2026-12-10", "NO", "ExampleTemporaryPassword123!", "Support Executive"],
]
_Q_SAMPLE = [
    ["MCQ", "Aptitude", "Which option is correct?", "Option A", "Option B", "Option C", "Option D", "2", "", "image-1.jpg"],
    ["NON_MCQ", "Technical", "Type the required answer", "", "", "", "", "", "Python", "image-2.jpg"],
]
_Q_HEADERS = ["type", "category", "question", "option1", "option2", "option3", "option4", "correct_option", "correct_answer", "image_filename"]


@admin_router.get("/candidates/sample.csv")
async def cand_sample_csv(request: Request):
    await C.require_admin(request)
    return _csv_response(CANDIDATE_COLUMNS, _CAND_SAMPLE, "candidate_import_sample.csv")


@admin_router.get("/candidates/sample.xlsx")
async def cand_sample_xlsx(request: Request):
    await C.require_admin(request)
    return _xlsx_response(CANDIDATE_COLUMNS, _CAND_SAMPLE, "candidate_import_sample.xlsx")


@admin_router.get("/questions/sample.csv")
async def q_sample_csv(request: Request):
    await C.require_admin(request)
    return _csv_response(_Q_HEADERS, _Q_SAMPLE, "question_import_sample.csv")


@admin_router.get("/questions/sample.xlsx")
async def q_sample_xlsx(request: Request):
    await C.require_admin(request)
    return _xlsx_response(_Q_HEADERS, _Q_SAMPLE, "question_import_sample.xlsx")
