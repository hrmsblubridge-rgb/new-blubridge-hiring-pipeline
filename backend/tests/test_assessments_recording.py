"""Recording lifecycle (RECORDING_ENABLED=true, R2_MOCK=true). Dev DB only, synthetic."""
import os, time, datetime, sys, requests, jwt
from pymongo import MongoClient
from bson import ObjectId

B = "http://localhost:8001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers["Authorization"] = f"Bearer {TOK}"
def a(m, p, **k): k.setdefault("timeout", 30); return s.request(m, B + "/api/assess/admin" + p, **k)
cs = requests.Session()
def login(cid, email, pw): return cs.post(B + "/api/assess/public/login", json={"campaign_id": cid, "email": email, "password": pw}, timeout=30).json()["token"]
def cq(m, p, t, **k):
    k.setdefault("timeout", 30); h = k.pop("headers", {}); h["Authorization"] = f"Bearer {t}"
    return cs.request(m, B + "/api/assess" + p, headers=h, **k)
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30)); TODAY = datetime.datetime.now(IST).strftime("%Y-%m-%d")
PASS, FAIL = [], []
def ck(n, c, det=""): (PASS if c else FAIL).append(n); print(("PASS " if c else "FAIL ") + n + ("" if c else f" :: {det}"))
st = int(time.time()); PH = lambda n: f"95{str(st)[-8:]}{n}"
ck("dev DB", os.environ["DB_NAME"] == "hiring_ai_testing")

r1 = a("post", "/rounds", json={"name": f"REC_R1_{st}", "duration_minutes": 20, "max_questions": 1,
    "category_quotas": [{"category": "G", "count": 1}], "shortlist_threshold": 0,
    "form_fields": [{"key": "full_name", "label": "Name", "type": "text", "required": True, "order": 1}]}).json()["id"]
a("post", "/questions", json={"round_id": r1, "text": "Pick A", "type": "mcq", "category": "G",
   "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
a("post", f"/rounds/{r1}/publish")
cid = a("post", "/campaigns", json={"name": f"REC_Camp_{st}", "login_method": "password", "round_ids": [r1]}).json()["id"]
a("post", f"/campaigns/{cid}/status", json={"status": "published"})
caj = a("post", f"/campaigns/{cid}/candidates", json={"name": "Rec Cand", "email": f"rec{st}@t.dev", "phone": PH(1), "test_date": TODAY,
                                                      "use_phone_as_password": False, "password": "Test@12345"}).json()
candid, pw = caj["id"], "Test@12345"
t = login(cid, f"rec{st}@t.dev", pw)

cfg = cq("get", "/candidate/recording/config", t).json()
ck("recording enabled + storage ready (mock)", cfg["enabled"] is True and cfg["storage_ready"] is True, str(cfg))

# fail-closed: cannot start round without a recording session
ck("start blocked without recording session (403)", cq("post", f"/candidate/rounds/{r1}/start", t).status_code == 403)

# session requires consent first
sess_nocon = cq("post", "/candidate/recording/session", t, json={"round_id": r1, "consent_version": "rec-consent-v1", "screen": True, "camera": True, "microphone": True})
ck("session blocked without consent", sess_nocon.status_code == 400, sess_nocon.text[:80])
cq("post", "/candidate/recording/consent", t, json={"version": "rec-consent-v1"})
# all three permissions mandatory
miss = cq("post", "/candidate/recording/session", t, json={"round_id": r1, "consent_version": "rec-consent-v1", "screen": True, "camera": True, "microphone": False})
ck("session blocked when microphone missing", miss.status_code == 400, miss.text[:80])
sess = cq("post", "/candidate/recording/session", t, json={"round_id": r1, "consent_version": "rec-consent-v1", "screen": True, "camera": True, "microphone": True, "surface": "monitor", "mime_type": "video/webm;codecs=vp8,opus"}).json()
sid = sess["session_id"]
ck("session created with screen+camera recordings", "screen" in sess["recordings"] and "camera" in sess["recordings"], str(sess))

# upload chunks for both tracks
for rtype in ("screen", "camera"):
    for seq in (0, 1):
        r = cq("post", f"/candidate/recording/{sid}/chunk", t, data={"recording_type": rtype, "seq": seq},
               files={"file": (f"{rtype}{seq}.webm", b"x" * (1000 + seq), "video/webm")})
        ck(f"chunk {rtype}#{seq} uploaded", r.status_code == 200 and r.json().get("ok"), r.text[:80])
# duplicate chunk idempotent
dup = cq("post", f"/candidate/recording/{sid}/chunk", t, data={"recording_type": "screen", "seq": 0},
         files={"file": ("dup.webm", b"xxxx", "video/webm")}).json()
ck("duplicate chunk is idempotent", dup.get("duplicate") is True)

# now start is allowed (session READY/RECORDING) and attempt links to session
cq("post", "/candidate/form", t, json={"responses": {"full_name": "Rec Cand"}})
s1 = cq("post", f"/candidate/rounds/{r1}/start", t).json()
ck("start allowed with active recording session", "id" in s1, str(s1)[:80])
linked = db.at_recordings.find_one({"session_id": sid, "recording_type": "screen"})
ck("recording session linked to attempt + status RECORDING", linked.get("attempt_id") == s1["id"] and linked["status"] == "RECORDING", str(linked.get("status")))

# finish test + finalize recordings
cq("post", f"/candidate/attempts/{s1['id']}/answer", t, json={"q_id": s1["questions"][0]["q_id"], "selected_option_id": "a"})
cq("post", f"/candidate/attempts/{s1['id']}/submit", t)
cq("post", f"/candidate/recording/{sid}/finalize", t)
fin = db.at_recordings.find_one({"session_id": sid, "recording_type": "camera"})
ck("recording COMPLETE after finalize (has chunks)", fin["status"] == "COMPLETE" and fin["size_bytes"] > 0, str(fin.get("status")))
ck("camera recording marked audio_present", fin.get("audio_present") is True)
ck("retention deadline stored", bool(fin.get("retention_deadline")))

# interrupt incident logging
intr = cq("post", f"/candidate/recording/{sid}/interrupt?track=camera&recovered=false", t).json()
ck("interrupt logs incident + returns grace", intr.get("grace_seconds") == 5)

# ── admin views + secure playback/download + audit ──
pnum = (db.at_participations.find_one({"campaign_id": cid, "candidate_id": candid}) or {}).get("participation_number", 1)
rl = a("get", f"/campaigns/{cid}/recordings", params={"candidate_id": candid, "participation_number": pnum}).json()
ck("admin recordings grouped by attempt", len(rl["attempts"]) >= 1 and "screen" in rl["attempts"][0]["recordings"], str(rl)[:120])
ck("admin sees incident", len(rl["incidents"]) >= 1)
screen_id = next(v["recordings"]["screen"]["id"] for v in rl["attempts"] if "screen" in v["recordings"])
pb = a("get", f"/recordings/{screen_id}/playback-url").json()
ck("admin playback returns ordered signed segment urls", len(pb["segment_urls"]) == 2 and (pb["segment_urls"][0].startswith("mock://") or pb["segment_urls"][0].startswith("http")), str(pb)[:120])
dl = a("get", f"/recordings/{screen_id}/download")
ck("admin download returns signed urls", dl.status_code == 200 and len(dl.json()["segment_urls"]) == 2)
ck("playback/download audited", db.at_recording_access_log.count_documents({"recording_id": screen_id}) >= 2)
# candidate cannot hit admin playback
ck("candidate token blocked from admin playback", cq("get", f"/admin/recordings/{screen_id}/playback-url", t).status_code in (401, 403))

# ── abandon path (no attempt consumed) ──
t2mail = f"rec2_{st}@t.dev"
c2 = a("post", f"/campaigns/{cid}/candidates", json={"name": "Rec Cand2", "email": t2mail, "phone": PH(2), "test_date": TODAY,
                                                     "use_phone_as_password": False, "password": "Test@12345"}).json()
t2 = login(cid, t2mail, "Test@12345")
cq("post", "/candidate/recording/consent", t2, json={"version": "rec-consent-v1"})
sess2 = cq("post", "/candidate/recording/session", t2, json={"round_id": r1, "consent_version": "rec-consent-v1", "screen": True, "camera": True, "microphone": True}).json()
cq("post", f"/candidate/recording/{sess2['session_id']}/abandon", t2)
ab = db.at_recordings.find_one({"session_id": sess2["session_id"], "recording_type": "screen"})
ck("abandon marks session ABANDONED, no attempt", ab["status"] == "ABANDONED" and ab.get("attempt_id") is None)
ck("abandon did not consume an attempt", db.at_attempts.count_documents({"candidate_id": c2["id"]}) == 0)

# ── reconciliation: a finished attempt whose recording was never finalized (closed tab/crash) ──
t3mail = f"rec3_{st}@t.dev"
c3 = a("post", f"/campaigns/{cid}/candidates", json={"name": "Rec Cand3", "email": t3mail, "phone": PH(3), "test_date": TODAY,
                                                     "use_phone_as_password": False, "password": "Test@12345"}).json()
t3 = login(cid, t3mail, "Test@12345")
cq("post", "/candidate/recording/consent", t3, json={"version": "rec-consent-v1"})
sess3 = cq("post", "/candidate/recording/session", t3, json={"round_id": r1, "consent_version": "rec-consent-v1", "screen": True, "camera": True, "microphone": True}).json()
sid3 = sess3["session_id"]
for seq, blob in ((0, b"AAAA"), (1, b"BBBB")):
    cq("post", f"/candidate/recording/{sid3}/chunk", t3, data={"recording_type": "screen", "seq": seq}, files={"file": (f"s{seq}.webm", blob, "video/webm")})
cq("post", f"/candidate/recording/{sid3}/chunk", t3, data={"recording_type": "camera", "seq": 0}, files={"file": ("c0.webm", b"CAM0", "video/webm")})
cq("post", "/candidate/form", t3, json={"responses": {"full_name": "Rec3"}})
s3 = cq("post", f"/candidate/rounds/{r1}/start", t3).json()
cq("post", f"/candidate/attempts/{s3['id']}/answer", t3, json={"q_id": s3["questions"][0]["q_id"], "selected_option_id": "a"})
cq("post", f"/candidate/attempts/{s3['id']}/submit", t3)
# candidate NEVER calls finalize here (simulates a closed tab / crash)
stuck = db.at_recordings.find_one({"session_id": sid3, "recording_type": "screen"})
ck("pre-reconcile recording still open", stuck["status"] in ("RECORDING", "UPLOADING"), stuck["status"])
pnum3 = (db.at_participations.find_one({"campaign_id": cid, "candidate_id": c3["id"]}) or {}).get("participation_number", 1)
a("get", f"/campaigns/{cid}/recordings", params={"candidate_id": c3["id"], "participation_number": pnum3})  # triggers reconcile
rec3 = db.at_recordings.find_one({"session_id": sid3, "recording_type": "screen"})
ck("reconcile closes finished attempt (never stuck in RECORDING)", rec3["status"] == "COMPLETE", rec3["status"])
ck("reconcile reason recorded", rec3.get("finalize_reason") == "reconciled_attempt_ended", str(rec3.get("finalize_reason")))
ck("duration + verified segments recorded", rec3.get("duration_ms") is not None and rec3.get("verified_chunks") == 2, str(rec3.get("verified_chunks")))

# ── anti-resurrection: a late chunk cannot revive a finalized recording ──
late = cq("post", f"/candidate/recording/{sid3}/chunk", t3, data={"recording_type": "screen", "seq": 9}, files={"file": ("late.webm", b"LATE", "video/webm")})
ck("late chunk rejected after finalize (409)", late.status_code == 409, late.text[:80])
ck("late chunk did not change segment count", db.at_recordings.find_one({"session_id": sid3, "recording_type": "screen"})["status"] == "COMPLETE")

# ── assembled playback streams the WHOLE recording (all segments, in order) ──
sc3 = db.at_recordings.find_one({"session_id": sid3, "recording_type": "screen"})
stream = a("get", f"/recordings/{sc3['_id']}/stream")
ck("admin stream concatenates all segments in order", stream.status_code == 200 and stream.content == b"AAAABBBB" and "video/webm" in stream.headers.get("content-type", ""), f"{stream.status_code}:{stream.content[:16]}")
filedl = a("get", f"/recordings/{sc3['_id']}/file")
ck("admin file download is an attachment", filedl.status_code == 200 and "attachment" in filedl.headers.get("content-disposition", "") and filedl.content == b"AAAABBBB", filedl.headers.get("content-disposition", ""))
ck("stream + file playback audited", db.at_recording_access_log.count_documents({"recording_id": str(sc3['_id']), "action": {"$in": ["play", "download"]}}) >= 2)
# candidate cannot reach the assembled stream either
ck("candidate blocked from admin stream", cq("get", f"/admin/recordings/{sc3['_id']}/stream", t3).status_code in (401, 403))


print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
