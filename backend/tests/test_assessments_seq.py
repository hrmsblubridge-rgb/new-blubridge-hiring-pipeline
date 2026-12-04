"""Sequential rounds + result privacy + idempotency + duplicate prevention.
Dev DB hiring_ai_testing only. Synthetic data."""
import os, time, datetime, sys, base64, csv, io, requests, jwt
from pymongo import MongoClient
from bson import ObjectId

B = "http://localhost:8001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers["Authorization"] = f"Bearer {TOK}"
def a(m, p, **k): k.setdefault("timeout", 30); return s.request(m, B + "/api/assess/admin" + p, **k)
cs = requests.Session()
def login(cid, email, pw): return cs.post(B + "/api/assess/public/login", json={"campaign_id": cid, "email": email, "password": pw}, timeout=30).json()["token"]
def cq(m, p, t, **k):
    k.setdefault("timeout", 30); h = k.pop("headers", {}); h["Authorization"] = f"Bearer {t}"
    return cs.request(m, B + "/api/assess" + p, headers=h, **k)
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
TODAY = datetime.datetime.now(IST).strftime("%Y-%m-%d")
PASS, FAIL = [], []
def ck(n, c, det=""): (PASS if c else FAIL).append(n); print(("PASS " if c else "FAIL ") + n + ("" if c else f" :: {det}"))
st = int(time.time())
def PH(n): return f"96{str(st)[-7:]}{n}"
ck("dev DB", os.environ["DB_NAME"] == "hiring_ai_testing", os.environ["DB_NAME"])

# ── build 2-round campaign ──
r1 = a("post", "/rounds", json={"name": f"SQ_R1_{st}", "duration_minutes": 20, "max_questions": 1,
    "category_quotas": [{"category": "G", "count": 1}], "shortlist_threshold": 1,
    "form_fields": [{"key": "full_name", "label": "Name", "type": "text", "required": True, "order": 1}]}).json()["id"]
a("post", "/questions", json={"round_id": r1, "text": "Pick A", "type": "mcq", "category": "G",
   "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
r2 = a("post", "/rounds", json={"name": f"SQ_R2_{st}", "duration_minutes": 15, "max_questions": 1,
    "category_quotas": [{"category": "T", "count": 1}], "shortlist_threshold": 1}).json()["id"]
a("post", "/questions", json={"round_id": r2, "text": "Type OK", "type": "exact_text", "category": "T", "correct_answer": "OK"})
a("post", f"/rounds/{r1}/publish"); a("post", f"/rounds/{r2}/publish")
cid = a("post", "/campaigns", json={"name": f"SQ_Camp_{st}", "login_method": "password", "round_ids": [r1, r2]}).json()["id"]
a("post", f"/campaigns/{cid}/status", json={"status": "published"})

def mk(name, email, phone):
    r = a("post", f"/campaigns/{cid}/candidates", json={"name": name, "email": email, "phone": phone, "test_date": TODAY})
    return r.json()["id"], r.json()["temp_password"]

idA, pwA = mk("Seq Alpha", f"sqa{st}@t.dev", PH(1))
idB, pwB = mk("Seq Bravo", f"sqb{st}@t.dev", PH(2))

FORBIDDEN = {"score", "max_score", "percentage", "correct_count", "incorrect_count", "correct_answer",
             "answer_key", "shortlisted", "automatic_result", "final_decision", "override_reason",
             "shortlist_threshold", "submission_reason"}
def no_forbidden(obj, label):
    def walk(o):
        bad = []
        if isinstance(o, dict):
            for k, v in o.items():
                if k in FORBIDDEN:
                    bad.append(k)
                bad += walk(v)
        elif isinstance(o, list):
            for v in o: bad += walk(v)
        return bad
    b = walk(obj)
    ck(f"{label} exposes no forbidden fields", not b, f"leaked={b}")

# ── Area A: sequential — new candidate sees only Round 1 / form ──
tA = login(cid, f"sqa{st}@t.dev", pwA)
stt = cq("get", "/candidate/state", tA).json()
ck("new candidate stage=needs_form", stt["stage"] == "needs_form", str(stt.get("stage")))
ck("state has no 'rounds' list", "rounds" not in stt)
ck("only round 1 surfaced (name of r1)", stt.get("round", {}).get("order") == 1)
ck("future round (R2) not present in state", str(stt).find(f"SQ_R2_{st}") == -1)
no_forbidden(stt, "candidate state (needs_form)")

cq("post", "/candidate/form", tA, json={"responses": {"full_name": "X"}})
stt = cq("get", "/candidate/state", tA).json()
ck("after form stage=round (R1)", stt["stage"] == "round" and stt["round"]["id"] == r1, str(stt.get("stage")))
ck("R1 not flagged as next", stt["is_next"] is False)

# start + submit R1 correct
s1 = cq("post", f"/candidate/rounds/{r1}/start", tA).json()
no_forbidden(s1, "start attempt")
cq("post", f"/candidate/attempts/{s1['id']}/answer", tA, json={"q_id": s1["questions"][0]["q_id"], "selected_option_id": "a"})
sub = cq("post", f"/candidate/attempts/{s1['id']}/submit", tA).json()
no_forbidden(sub, "submit response")
ck("submit response is neutral (submitted flag, no score)", sub.get("submitted") is True and "score" not in sub)
rr = cq("get", f"/candidate/rounds/{r1}/result", tA).json()
no_forbidden(rr, "round result")
ck("round result neutral + has_next_round true (shortlisted internally)", rr.get("has_next_round") is True and "shortlisted" not in rr)

# after shortlisted R1, state shows ONLY R2 as next
stt = cq("get", "/candidate/state", tA).json()
ck("after R1 pass stage=round R2 as next", stt["stage"] == "round" and stt["round"]["id"] == r2 and stt["is_next"] is True, str(stt.get("stage")))
ck("state never reveals R1 completion/score", "score" not in str(stt) and f"SQ_R1_{st}" not in str(stt))

# ── Area A/B: not-shortlisted candidate sees neutral completion, no R2 ──
tB = login(cid, f"sqb{st}@t.dev", pwB)
cq("post", "/candidate/form", tB, json={"responses": {"full_name": "Y"}})
s1b = cq("post", f"/candidate/rounds/{r1}/start", tB).json()
cq("post", f"/candidate/attempts/{s1b['id']}/answer", tB, json={"q_id": s1b["questions"][0]["q_id"], "selected_option_id": "b"})
cq("post", f"/candidate/attempts/{s1b['id']}/submit", tB)
sttB = cq("get", "/candidate/state", tB).json()
ck("not-shortlisted candidate stage=completed (neutral)", sttB["stage"] == "completed", str(sttB.get("stage")))
ck("completion message neutral (no score/decision words)", all(w not in sttB.get("neutral_message", "").lower() for w in ["reject", "not shortlist", "score", "fail", "qualif"]), sttB.get("neutral_message"))
ck("rejected candidate cannot open R2 directly", cq("post", f"/candidate/rounds/{r2}/start", tB).status_code == 403)

# ── Area C: idempotency ──
tA2 = login(cid, f"sqa{st}@t.dev", pwA)
sx = cq("post", f"/candidate/rounds/{r2}/start", tA2).json()
sy = cq("post", f"/candidate/rounds/{r2}/start", tA2).json()
ck("double Start returns the same attempt (no duplicate)", sx["id"] == sy["id"], f"{sx.get('id')} vs {sy.get('id')}")
cq("post", f"/candidate/attempts/{sx['id']}/answer", tA2, json={"q_id": sx["questions"][0]["q_id"], "text": "OK"})
sub1 = cq("post", f"/candidate/attempts/{sx['id']}/submit", tA2).json()
sub2 = cq("post", f"/candidate/attempts/{sx['id']}/submit", tA2).json()
n_att = db.at_attempts.count_documents({"candidate_id": idA, "round_id": r2})
ck("double Submit is idempotent (one attempt)", n_att == 1, str(n_att))
# duplicate decision
pidA = str(db.at_participations.find_one({"campaign_id": cid, "candidate_id": idA})["_id"])
d1 = a("post", "/decisions", json={"campaign_id": cid, "candidate_id": idA, "participation_id": pidA, "round_id": r1, "decision": "rejected", "reason": "dup test"}).json()
d2 = a("post", "/decisions", json={"campaign_id": cid, "candidate_id": idA, "participation_id": pidA, "round_id": r1, "decision": "rejected", "reason": "dup test"}).json()
ck("duplicate decision within 10s is idempotent", d2.get("idempotent") is True and d1["id"] == d2["id"], f"{d1.get('id')} {d2.get('id')}")

# ── Area D: duplicate prevention (manual) ──
dupe_email = a("post", f"/campaigns/{cid}/candidates", json={"name": "Dup E", "email": f"sqa{st}@t.dev", "phone": "9199999999", "test_date": TODAY})
ck("existing email blocks manual create", dupe_email.status_code == 409 and dupe_email.json()["detail"]["error"] == "duplicate_identity", dupe_email.text[:120])
dupe_phone = a("post", f"/campaigns/{cid}/candidates", json={"name": "Dup P", "email": f"newmail{st}@t.dev", "phone": "9100000001", "test_date": TODAY})
ck("existing phone blocks manual create", dupe_phone.status_code == 409, dupe_phone.text[:120])
dupe_ab = a("post", f"/campaigns/{cid}/candidates", json={"name": "Dup AB", "email": f"sqa{st}@t.dev", "phone": "9100000002", "test_date": TODAY})
cf = dupe_ab.json()["detail"]["conflicts"]
ck("email A + phone B lists both conflicts", dupe_ab.status_code == 409 and len({c["candidate"]["id"] for c in cf}) == 2, str(cf))
dupe_case = a("post", f"/campaigns/{cid}/candidates", json={"name": "Case", "email": f"SQA{st}@T.DEV", "phone": "9188888888", "test_date": TODAY})
ck("email case-insensitive duplicate blocked", dupe_case.status_code == 409)

# ── Area D: multi-campaign reuse via different_campaign (NOT blocked) ──
r3 = a("post", "/rounds", json={"name": f"SQ2_R1_{st}", "duration_minutes": 10, "max_questions": 1,
    "category_quotas": [{"category": "G", "count": 1}], "shortlist_threshold": 0}).json()["id"]
a("post", "/questions", json={"round_id": r3, "text": "x", "type": "exact_text", "category": "G", "correct_answer": "x"})
a("post", f"/rounds/{r3}/publish")
cid2 = a("post", "/campaigns", json={"name": f"SQ_Camp2_{st}", "login_method": "password", "round_ids": [r3]}).json()["id"]
a("post", f"/campaigns/{cid2}/status", json={"status": "published"})
az = a("post", "/authorizations", json={"type": "different_campaign", "campaign_id": cid2, "candidate_id": idA, "reason": "attend second campaign", "test_date": TODAY})
ck("different_campaign authorization reuses identity (200)", az.status_code == 200, az.text[:150])
tgt = db.at_candidates.find_one({"campaign_id": cid2, "email": f"sqa{st}@t.dev"})
ck("target-campaign candidate created from canonical identity", bool(tgt) and tgt.get("canonical_of") == idA)

# ── Area D: bulk import within-file + DB duplicates ──
def b64csv(rows):
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["name", "email", "phone", "campaign_name", "test_date"])
    for r in rows: w.writerow(r)
    return "data:text/csv;base64," + base64.b64encode(buf.getvalue().encode()).decode()
cname = f"SQ_Camp_{st}"
content = b64csv([
    ["Uniq One", f"u1_{st}@t.dev", f"97{str(st)[-7:]}1", cname, TODAY],   # valid
    ["Dup Email", f"same_{st}@t.dev", f"97{str(st)[-7:]}2", cname, TODAY],   # file dup email (row3)
    ["Dup Email2", f"same_{st}@t.dev", f"97{str(st)[-7:]}3", cname, TODAY],   # file dup email (row4)
    ["Dup Phone", f"u4_{st}@t.dev", f"97{str(st)[-7:]}9", cname, TODAY],   # file dup phone (row5)
    ["Dup Phone2", f"u5_{st}@t.dev", f"97{str(st)[-7:]}9", cname, TODAY],   # file dup phone (row6)
    ["DB Conflict", f"sqa{st}@t.dev", f"97{str(st)[-7:]}7", cname, TODAY],   # existing DB email (row7)
])
val = a("post", "/candidates/import/validate", json={"filename": "c.csv", "content_b64": content}).json()
err_rows = {e["row"]: e["error"] for e in val["errors"]}
ck("import: 1 valid row only", val["valid_count"] == 1, str(val["valid_count"]))
ck("import: file-dup email flags BOTH rows 3 & 4", 3 in err_rows and 4 in err_rows and "email" in err_rows[3].lower())
ck("import: file-dup phone flags BOTH rows 5 & 6", 5 in err_rows and 6 in err_rows and "phone" in err_rows[5].lower())
ck("import: DB-conflict row 7 flagged with existing candidate", 7 in err_rows and "exists" in err_rows[7].lower())
conf = a("post", "/candidates/import/confirm", json={"filename": "c.csv", "content_b64": content}).json()
ck("import confirm creates only the valid row", conf["created"] == 1, str(conf))
conf2 = a("post", "/candidates/import/confirm", json={"filename": "c.csv", "content_b64": content}).json()
ck("repeat import confirm creates 0 (dedup)", conf2["created"] == 0, str(conf2))

# ── admin still sees full results ──
full = a("get", f"/campaigns/{cid}/full-result", params={"candidate_id": idB, "participation_number": 1}).json()
r1b = next(r for r in full["rounds"] if r["round_id"] == r1)
ck("admin full-result still shows score + decision", r1b["attempts"][0]["score"] == 0 and r1b["automatic_result"] == "rejected", str(r1b)[:120])

print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
