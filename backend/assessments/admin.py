"""Admin API for the assessment module. Reuses existing admin auth."""
from __future__ import annotations

import base64
import csv
import io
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
    applicant_ref: Optional[str] = None
    metadata: Dict[str, Any] = {}


class StatusIn(BaseModel):
    status: str


class RetakeIn(BaseModel):
    campaign_id: str
    round_id: str
    candidate_id: str
    reason: str


# ═══════════════════════════ serializers ═══════════════════════════
def _campaign_out(c: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": C.sid(c["_id"]),
        "name": c.get("name"),
        "description": c.get("description", ""),
        "job_role": c.get("job_role", ""),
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
    doc = {
        "name": body.name, "description": body.description, "job_role": body.job_role,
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
    out = []
    for c in docs:
        o = _campaign_out(c)
        o["candidate_count"] = await db.at_candidates.count_documents({"campaign_id": C.sid(c["_id"])})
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
    upd = {
        "name": body.name, "description": body.description, "job_role": body.job_role,
        "job_opening_id": body.job_opening_id,
        "opens_at": C.parse_dt(body.opens_at), "closes_at": C.parse_dt(body.closes_at),
        "login_method": body.login_method, "general_instructions": body.general_instructions,
        "form_fields": [f.dict() for f in body.form_fields], "round_ids": body.round_ids, "updated_at": C.now_utc(),
    }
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
    out = []
    for r in docs:
        o = _round_out(r)
        rid = C.sid(r["_id"])
        o["question_count"] = await db.at_questions.count_documents({"round_id": rid, "active": True})
        o["usage_count"] = await db.at_campaigns.count_documents({"round_ids": rid})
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
        "created_at": C.iso(c.get("created_at")),
        "has_password": bool(c.get("password_hash")),
    }
    if plain_password:
        out["temp_password"] = plain_password
    return out


async def _create_candidate(db, campaign_id: str, body: CandidateIn, login_method: str, admin: str):
    email = C.norm_email(body.email)
    phone = C.norm_phone(body.phone)
    if not email:
        raise HTTPException(400, "Email is required")
    if "@" not in email:
        raise HTTPException(400, f"Invalid email: {body.email}")
    existing = await db.at_candidates.find_one({"campaign_id": campaign_id, "email": email})
    if existing:
        raise HTTPException(409, f"Candidate with email {email} already assigned to this campaign")
    doc = {
        "campaign_id": campaign_id, "name": body.name, "email": email, "phone": phone,
        "job_role": body.job_role, "applicant_ref": body.applicant_ref,
        "metadata": body.metadata, "created_at": C.now_utc(), "created_by": admin,
    }
    plain = None
    if login_method == "password":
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
async def list_candidates(cid: str, request: Request):
    await C.require_admin(request)
    db = C.get_db()
    docs = await db.at_candidates.find({"campaign_id": cid}).sort("created_at", -1).to_list(100000)
    out = []
    for c in docs:
        o = _candidate_out(c)
        o["attempt_count"] = await db.at_attempts.count_documents({"campaign_id": cid, "candidate_id": C.sid(c["_id"])})
        out.append(o)
    return {"candidates": out}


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
        "previous_attempt_numbers": prev_numbers, "new_attempt_number": (prev_numbers[-1] + 1) if prev_numbers else 2,
        "consumed": False,
    }
    res = await db.at_retakes.insert_one(doc)
    await C.audit("retake.authorize", admin, candidate_id=body.candidate_id, round_id=body.round_id, reason=body.reason)
    return {"id": C.sid(res.inserted_id), "new_attempt_number": doc["new_attempt_number"]}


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
    attempts = await db.at_attempts.find({"campaign_id": cid}).sort("started_at", -1).to_list(100000)
    cand_cache = {}
    rows = []
    for a in attempts:
        cid_ = a.get("candidate_id")
        if cid_ not in cand_cache:
            cand_cache[cid_] = await db.at_candidates.find_one({"_id": C.oid(cid_)}) if cid_ else None
        c = cand_cache[cid_] or {}
        answers = a.get("answers", {}) or {}
        for q in a.get("questions", []):
            rev = C.question_for_admin_review(q, answers.get(q["q_id"]))
            given = rev["candidate_selected_option_id"] if q["type"] == "mcq" else rev["candidate_text"]
            correct = q.get("_correct_option_id") if q["type"] == "mcq" else q.get("_correct_answer")
            rows.append([c.get("email", ""), a.get("attempt_number"), q["display_order"],
                         q.get("category", ""), q.get("text", ""), q.get("type"),
                         given, correct, rev["awarded"]])
    headers = ["Email", "Attempt", "Q#", "Category", "Question", "Type",
               "Candidate Answer", "Correct Answer", "Marks"]
    return _csv_response(headers, rows, f"answers_{cid}.csv")
