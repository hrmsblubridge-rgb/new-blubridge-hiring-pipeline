"""Mandatory screen+camera+microphone recording for the assessment module.

Fail-closed: gated behind RECORDING_ENABLED (default OFF). When ON, a candidate
cannot reach the registration form / start a round without an active, storage-ready
recording session. Video is stored in private Cloudflare R2 (S3-compatible) via a
backend upload proxy; permanent credentials never reach the browser. Admin-only
playback uses short-lived signed GET URLs and is audited.
"""
import os
import io
import uuid
from datetime import timedelta
from typing import Optional, Dict, Any, List

from bson import ObjectId
from fastapi import Request, HTTPException, UploadFile, File, Form, Query
from pydantic import BaseModel

from . import common as C
from .admin import admin_router
from .candidate import candidate_router, _load_ctx

RECORDING_ENABLED = os.environ.get("RECORDING_ENABLED", "false").strip().lower() == "true"
CONSENT_VERSION = "rec-consent-v1"
RETENTION_DAYS = int(os.environ.get("R2_RECORDING_RETENTION_DAYS", "90"))
GRACE_SECONDS = int(os.environ.get("RECORDING_INTERRUPTION_GRACE_SECONDS", "5"))
TYPES = ("screen", "camera")  # camera carries the mandatory microphone audio track

# ─────────────────────────── R2 (S3-compatible) provider ───────────────────────────
class _R2:
    """boto3 S3 client against the private R2 bucket. If credentials are absent the
    provider reports not-ready (mock mode) so automated tests run without secrets.
    R2_MOCK=true enables an in-memory store so the full lifecycle is testable."""
    _mem: Dict[str, bytes] = {}

    def __init__(self):
        self.bucket = os.environ.get("R2_BUCKET_NAME")
        self.endpoint = os.environ.get("R2_ENDPOINT")
        self.key = os.environ.get("R2_ACCESS_KEY_ID")
        self.secret = os.environ.get("R2_SECRET_ACCESS_KEY")
        self.mock = os.environ.get("R2_MOCK", "false").strip().lower() == "true"
        self._client = None

    @property
    def configured(self) -> bool:
        return bool(self.bucket and self.endpoint and self.key and self.secret)

    def client(self):
        if self._client is None:
            import boto3
            from botocore.config import Config
            self._client = boto3.client(
                "s3", endpoint_url=self.endpoint,
                aws_access_key_id=self.key, aws_secret_access_key=self.secret,
                config=Config(signature_version="s3v4", retries={"max_attempts": 3}))
        return self._client

    def storage_ready(self) -> bool:
        if self.mock and not self.configured:
            return True
        if not self.configured:
            return False
        try:
            self.client().head_bucket(Bucket=self.bucket)
            return True
        except Exception:
            return False

    def put_object(self, key: str, data: bytes, content_type: str):
        if self.mock and not self.configured:
            self._mem[key] = data
            return
        self.client().put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def head(self, key: str) -> Optional[Dict[str, Any]]:
        if self.mock and not self.configured:
            return {"size": len(self._mem[key]), "content_type": "video/webm"} if key in self._mem else None
        try:
            r = self.client().head_object(Bucket=self.bucket, Key=key)
            return {"size": r.get("ContentLength"), "content_type": r.get("ContentType")}
        except Exception:
            return None

    def presign_get(self, key: str, seconds: int = 300) -> str:
        if self.mock and not self.configured:
            return f"mock://{self.bucket or 'dev'}/{key}?exp={seconds}"
        return self.client().generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=seconds)

    def delete(self, key: str):
        if self.mock and not self.configured:
            self._mem.pop(key, None)
            return
        self.client().delete_object(Bucket=self.bucket, Key=key)


R2 = _R2()


def recording_status() -> Dict[str, Any]:
    return {"enabled": RECORDING_ENABLED, "provider": "r2" if R2.configured else ("mock" if R2.mock else "unconfigured"),
            "configured": R2.configured, "storage_ready": R2.storage_ready(),
            "consent_version": CONSENT_VERSION, "retention_days": RETENTION_DAYS,
            "grace_seconds": GRACE_SECONDS}


def _obj_key(rec: Dict[str, Any], rtype: str, seq: int) -> str:
    return (f"assessments/{rec['campaign_id']}/{rec['participation_key']}/{rec['round_id']}/"
            f"{rec['session_id']}/{rtype}/chunk_{seq:05d}.webm")


async def active_ready_session(candidate_id: str, round_id: str) -> Optional[Dict[str, Any]]:
    """A candidate's live, storage-ready recording session for a round (not abandoned)."""
    return await C.get_db().at_recordings.find_one(
        {"candidate_id": candidate_id, "round_id": round_id,
         "status": {"$in": ["READY", "RECORDING", "UPLOADING"]}},
        sort=[("created_at", -1)])


async def enforce_recording_for_start(candidate_id: str, round_id: str):
    """Fail-closed gate used by start_round when recording enforcement is active."""
    if not RECORDING_ENABLED:
        return
    sess = await active_ready_session(candidate_id, round_id)
    if not sess:
        raise HTTPException(403, "Recording is mandatory — grant screen, camera and microphone access to begin.")
    if sess.get("tracks_ok") is not True or sess.get("storage_ready") is not True:
        raise HTTPException(403, "Recording is not active. Please re-check permissions and storage before starting.")


async def link_session_to_attempt(candidate_id: str, round_id: str, attempt_id: str, attempt_number: int):
    if not RECORDING_ENABLED:
        return
    await C.get_db().at_recordings.update_many(
        {"candidate_id": candidate_id, "round_id": round_id, "attempt_id": None,
         "status": {"$in": ["READY", "RECORDING", "UPLOADING"]}},
        {"$set": {"attempt_id": attempt_id, "attempt_number": attempt_number,
                  "status": "RECORDING", "updated_at": C.now_utc()}})


# ─────────────────────────── candidate endpoints ───────────────────────────
class ConsentIn(BaseModel):
    version: str


class SessionIn(BaseModel):
    round_id: str
    consent_version: str
    screen: bool
    camera: bool
    microphone: bool
    surface: Optional[str] = None       # browser-reported display surface
    mime_type: Optional[str] = None


@candidate_router.get("/candidate/recording/config")
async def rec_config(request: Request):
    await _load_ctx(request)
    return recording_status()


@candidate_router.post("/candidate/recording/consent")
async def rec_consent(body: ConsentIn, request: Request):
    db, cand, camp = await _load_ctx(request)
    await db.at_consents.update_one(
        {"candidate_id": C.sid(cand["_id"]), "campaign_id": C.sid(camp["_id"]), "kind": "recording"},
        {"$set": {"version": body.version, "accepted_at": C.now_utc()}}, upsert=True)
    return {"ok": True, "version": body.version}


@candidate_router.post("/candidate/recording/session")
async def rec_session(body: SessionIn, request: Request):
    """Pre-form preflight: verifies consent + all three permissions + storage, then
    opens a PRE_TEST recording session. Fail-closed when recording is enabled."""
    db, cand, camp = await _load_ctx(request)
    cid, candid = C.sid(camp["_id"]), C.sid(cand["_id"])
    if not RECORDING_ENABLED:
        raise HTTPException(409, "Recording enforcement is not enabled in this environment")
    if not (body.screen and body.camera and body.microphone):
        raise HTTPException(400, "Screen, camera and microphone are all mandatory")
    consent = await db.at_consents.find_one({"candidate_id": candid, "campaign_id": cid, "kind": "recording"})
    if not consent or consent.get("version") != body.consent_version:
        raise HTTPException(400, "Recording disclosure must be accepted before capture")
    storage_ok = R2.storage_ready()
    if not storage_ok:
        raise HTTPException(503, "Recording storage is not ready. Please try again shortly.")
    part = await C.latest_participation(cid, candid)
    pkey = C.sid(part["_id"]) if part else f"{candid}:1"
    sid = uuid.uuid4().hex
    base = {
        "session_id": sid, "candidate_id": candid, "campaign_id": cid,
        "participation_key": pkey, "participation_number": (part or {}).get("participation_number", 1),
        "round_id": body.round_id, "attempt_id": None, "attempt_number": None,
        "consent_version": body.consent_version, "permission_at": C.now_utc(),
        "surface": body.surface, "mime_type": body.mime_type or "video/webm",
        "tracks_ok": True, "storage_ready": True, "audio_present": True,
        "status": "READY", "capture_start": C.now_utc(), "capture_end": None,
        "retention_deadline": (C.now_utc() + timedelta(days=RETENTION_DAYS)).isoformat(),
        "created_at": C.now_utc(), "updated_at": C.now_utc(),
    }
    docs = []
    for rtype in TYPES:
        d = dict(base); d["_id"] = ObjectId(); d["recording_type"] = rtype
        d["chunks"] = []; d["size_bytes"] = 0; d["duration_ms"] = 0; d["failure_reason"] = None
        docs.append(d)
    await db.at_recordings.insert_many(docs)
    return {"session_id": sid, "retention_days": RETENTION_DAYS, "grace_seconds": GRACE_SECONDS,
            "recordings": {r["recording_type"]: C.sid(r["_id"]) for r in docs}}


@candidate_router.post("/candidate/recording/{sid}/chunk")
async def rec_chunk(sid: str, request: Request,
                    recording_type: str = Form(...), seq: int = Form(...),
                    file: UploadFile = File(...)):
    db, cand, camp = await _load_ctx(request)
    candid = C.sid(cand["_id"])
    rec = await db.at_recordings.find_one({"session_id": sid, "recording_type": recording_type,
                                           "candidate_id": candid})
    if not rec:
        raise HTTPException(404, "Recording session not found")
    if rec["status"] in ("ABANDONED", "EXPIRED", "DELETED"):
        raise HTTPException(409, "Recording session is closed")
    data = await file.read()
    if any(ch.get("seq") == seq for ch in rec.get("chunks", [])):
        return {"ok": True, "duplicate": True}      # idempotent
    key = _obj_key(rec, recording_type, seq)
    try:
        R2.put_object(key, data, "video/webm")
    except Exception as e:
        await db.at_recordings.update_one({"_id": rec["_id"]},
            {"$set": {"status": "FAILED", "failure_reason": f"upload_error: {type(e).__name__}", "updated_at": C.now_utc()}})
        raise HTTPException(502, "Chunk upload failed")
    await db.at_recordings.update_one({"_id": rec["_id"]}, {
        "$push": {"chunks": {"seq": seq, "key": key, "bytes": len(data), "at": C.now_utc()}},
        "$inc": {"size_bytes": len(data)},
        "$set": {"status": "UPLOADING" if rec.get("attempt_id") is None else "RECORDING", "updated_at": C.now_utc()}})
    return {"ok": True, "seq": seq, "bytes": len(data)}


@candidate_router.post("/candidate/recording/{sid}/finalize")
async def rec_finalize(sid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    candid = C.sid(cand["_id"])
    recs = await db.at_recordings.find({"session_id": sid, "candidate_id": candid}).to_list(10)
    if not recs:
        raise HTTPException(404, "Recording session not found")
    for rec in recs:
        has_chunks = bool(rec.get("chunks"))
        status = "COMPLETE" if has_chunks else "PARTIAL"
        if rec["status"] == "FAILED":
            status = "FAILED"
        await db.at_recordings.update_one({"_id": rec["_id"]},
            {"$set": {"status": status, "capture_end": C.now_utc(), "upload_end": C.now_utc(),
                      "updated_at": C.now_utc()}})
    return {"ok": True}


@candidate_router.post("/candidate/recording/{sid}/abandon")
async def rec_abandon(sid: str, request: Request):
    db, cand, camp = await _load_ctx(request)
    candid = C.sid(cand["_id"])
    await db.at_recordings.update_many(
        {"session_id": sid, "candidate_id": candid, "attempt_id": None,
         "status": {"$in": ["READY", "RECORDING", "UPLOADING"]}},
        {"$set": {"status": "ABANDONED", "capture_end": C.now_utc(), "updated_at": C.now_utc()}})
    return {"ok": True}


@candidate_router.post("/candidate/recording/{sid}/interrupt")
async def rec_interrupt(sid: str, request: Request, track: str = Query("screen"), recovered: bool = Query(False)):
    db, cand, camp = await _load_ctx(request)
    candid = C.sid(cand["_id"])
    rec = await db.at_recordings.find_one({"session_id": sid, "candidate_id": candid}, sort=[("created_at", -1)])
    if not rec:
        raise HTTPException(404, "Recording session not found")
    await db.at_recording_incidents.insert_one({
        "session_id": sid, "candidate_id": candid, "campaign_id": rec["campaign_id"],
        "round_id": rec["round_id"], "attempt_id": rec.get("attempt_id"),
        "track": track, "recovered": recovered, "grace_seconds": GRACE_SECONDS, "at": C.now_utc()})
    return {"ok": True, "grace_seconds": GRACE_SECONDS}


# ─────────────────────────── admin endpoints ───────────────────────────
def _rec_out(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": C.sid(r["_id"]), "session_id": r.get("session_id"), "type": r.get("recording_type"),
        "status": r.get("status"), "audio_present": r.get("audio_present"),
        "attempt_id": r.get("attempt_id"), "attempt_number": r.get("attempt_number"),
        "mime_type": r.get("mime_type"), "size_bytes": r.get("size_bytes"),
        "chunks": len(r.get("chunks", [])),
        "capture_start": C.to_ist(C.parse_dt(r.get("capture_start"))) if r.get("capture_start") else None,
        "capture_end": C.to_ist(C.parse_dt(r.get("capture_end"))) if r.get("capture_end") else None,
        "retention_deadline": r.get("retention_deadline"), "failure_reason": r.get("failure_reason"),
        "deleted_at": r.get("deleted_at"),
    }


@admin_router.get("/campaigns/{cid}/recordings")
async def admin_recordings(cid: str, request: Request,
                           candidate_id: str = Query(...), participation_number: int = Query(1)):
    await C.require_admin(request)
    db = C.get_db()
    recs = await db.at_recordings.find(
        {"campaign_id": cid, "candidate_id": candidate_id,
         "participation_number": participation_number}).to_list(1000)
    by_attempt: Dict[str, Dict[str, Any]] = {}
    for r in recs:
        k = r.get("attempt_id") or f'pretest:{r.get("session_id")}'
        by_attempt.setdefault(k, {"attempt_id": r.get("attempt_id"),
                                  "attempt_number": r.get("attempt_number"), "round_id": r.get("round_id"),
                                  "recordings": {}})
        by_attempt[k]["recordings"][r.get("recording_type")] = _rec_out(r)
    incidents = await db.at_recording_incidents.find({"campaign_id": cid}).to_list(1000)
    return {"attempts": list(by_attempt.values()),
            "incidents": [{"track": i.get("track"), "recovered": i.get("recovered"),
                           "attempt_id": i.get("attempt_id"),
                           "at": C.to_ist(C.parse_dt(i.get("at")))} for i in incidents]}


async def _audit_playback(admin, rec, action):
    await C.get_db().at_recording_access_log.insert_one({
        "admin": admin, "recording_id": C.sid(rec["_id"]), "type": rec.get("recording_type"),
        "attempt_id": rec.get("attempt_id"), "candidate_id": rec.get("candidate_id"),
        "action": action, "at": C.now_utc()})


@admin_router.get("/recordings/{rid}/playback-url")
async def admin_playback_url(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    rec = await db.at_recordings.find_one({"_id": C.oid(rid)})
    if not rec:
        raise HTTPException(404, "Recording not found")
    if rec.get("status") in ("DELETED", "EXPIRED") or not rec.get("chunks"):
        raise HTTPException(410, "Recording is no longer available")
    if not R2.storage_ready():
        raise HTTPException(503, "Recording storage unavailable")
    await _audit_playback(admin, rec, "play")
    # chunked WebM: return ordered signed URLs for sequential playback/download
    urls = [R2.presign_get(ch["key"], 600) for ch in sorted(rec["chunks"], key=lambda c: c["seq"])]
    return {"type": rec.get("recording_type"), "mime_type": rec.get("mime_type"),
            "audio_present": rec.get("audio_present"), "segment_urls": urls, "expires_in": 600}


@admin_router.get("/recordings/{rid}/download")
async def admin_download(rid: str, request: Request):
    admin = await C.require_admin(request)
    db = C.get_db()
    rec = await db.at_recordings.find_one({"_id": C.oid(rid)})
    if not rec:
        raise HTTPException(404, "Recording not found")
    if rec.get("status") in ("DELETED", "EXPIRED") or not rec.get("chunks"):
        raise HTTPException(410, "Recording is no longer available")
    if not R2.storage_ready():
        raise HTTPException(503, "Recording storage unavailable")
    await _audit_playback(admin, rec, "download")
    urls = [R2.presign_get(ch["key"], 600) for ch in sorted(rec["chunks"], key=lambda c: c["seq"])]
    return {"segment_urls": urls, "expires_in": 600}


@admin_router.get("/recordings/status")
async def admin_recording_status(request: Request):
    await C.require_admin(request)
    return recording_status()
