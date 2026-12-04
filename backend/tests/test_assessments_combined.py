"""Combined correction test (dev DB hiring_ai_testing). Covers:
Add-Candidate campaign id, consolidated filters + filtered export, Full Result,
Admin shortlist/reject decision override + history + audit, final-decision
next-round eligibility, zero-score threshold, and auth guards. Synthetic only."""
import os, time, datetime, csv, io, sys, requests, jwt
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
def PH(n): return f"9{str(st)[-8:]}{n}"

# assert dev DB
ck("connected to development DB", os.environ["DB_NAME"] == "hiring_ai_testing", os.environ["DB_NAME"])

# ── rounds: r1 threshold 1 (1 MCQ correct=a), r2 threshold 0 (exact) ──
r1 = a("post", "/rounds", json={"name": f"CB_R1_{st}", "duration_minutes": 20, "max_questions": 1,
    "category_quotas": [{"category": "G", "count": 1}], "shortlist_threshold": 1,
    "form_fields": [{"key": "full_name", "label": "Name", "type": "text", "required": True, "order": 1}]}).json()["id"]
a("post", "/questions", json={"round_id": r1, "text": "Pick A", "type": "mcq", "category": "G",
   "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
r2 = a("post", "/rounds", json={"name": f"CB_R2_{st}", "duration_minutes": 15, "max_questions": 1,
    "category_quotas": [{"category": "T", "count": 1}], "shortlist_threshold": 0}).json()["id"]
a("post", "/questions", json={"round_id": r2, "text": "Type OK", "type": "exact_text", "category": "T", "correct_answer": "OK"})
a("post", f"/rounds/{r1}/publish"); a("post", f"/rounds/{r2}/publish")
cid = a("post", "/campaigns", json={"name": f"CB_Camp_{st}", "login_method": "password", "round_ids": [r1, r2]}).json()["id"]
a("post", f"/campaigns/{cid}/status", json={"status": "published"})

# ── Section 4: Add-candidate stores the correct campaign id ──
ca = a("post", f"/campaigns/{cid}/candidates", json={"name": "Alpha", "email": f"alpha{st}@t.dev", "phone": PH(1), "test_date": TODAY})
ck("add candidate returns selected campaign_id", ca.status_code == 200 and ca.json()["campaign_id"] == cid, ca.text)
idA, pwA = ca.json()["id"], ca.json()["temp_password"]
cb = a("post", f"/campaigns/{cid}/candidates", json={"name": "Bravo", "email": f"bravo{st}@t.dev", "phone": PH(2), "test_date": TODAY})
idB, pwB = cb.json()["id"], cb.json()["temp_password"]

def run_r1(email, pw, correct):
    t = login(cid, email, pw); cq("post", "/candidate/form", t, json={"responses": {"full_name": "X"}})
    s1 = cq("post", f"/candidate/rounds/{r1}/start", t).json()
    q = s1["questions"][0]
    cq("post", f"/candidate/attempts/{s1['id']}/answer", t, json={"q_id": q["q_id"], "selected_option_id": "a" if correct else "b"})
    res = cq("post", f"/candidate/attempts/{s1['id']}/submit", t).json()
    return t, db.at_attempts.find_one({"_id": ObjectId(res["attempt_id"])})

# Alpha answers correct -> automatic shortlisted
tA, resA = run_r1(f"alpha{st}@t.dev", pwA, True)
ck("Alpha R1 automatic shortlisted (score 1 >= 1)", resA["score"] == 1 and resA["shortlisted"] is True, str(resA))
# Bravo answers wrong -> automatic rejected
tB, resB = run_r1(f"bravo{st}@t.dev", pwB, False)
ck("Bravo R1 automatic rejected (score 0 < 1)", resB["score"] == 0 and resB["shortlisted"] is False, str(resB))

# participation ids
pA = db.at_participations.find_one({"campaign_id": cid, "candidate_id": idA})["_id"]
pB = db.at_participations.find_one({"campaign_id": cid, "candidate_id": idB})["_id"]
pidA, pidB = str(pA), str(pB)

# ── Section 10: automatic eligibility BEFORE overrides ──
ck("Alpha (auto shortlisted) can start R2", cq("post", f"/candidate/rounds/{r2}/start", tA).status_code == 200)
ck("Bravo (auto rejected) blocked from R2", cq("post", f"/candidate/rounds/{r2}/start", tB).status_code == 403)

# Alpha completes R2 (needed to reset for override test) — leave as started; re-login fresh not needed

# ── Section 9: decision override validation ──
ck("override empty reason rejected", a("post", "/decisions", json={"campaign_id": cid, "candidate_id": idB, "participation_id": pidB, "round_id": r1, "decision": "shortlisted", "reason": "   "}).status_code == 400)
ck("override invalid decision rejected", a("post", "/decisions", json={"campaign_id": cid, "candidate_id": idB, "participation_id": pidB, "round_id": r1, "decision": "maybe", "reason": "x"}).status_code == 400)
ck("override without admin token rejected", requests.post(B + "/api/assess/admin/decisions", json={"campaign_id": cid, "candidate_id": idB, "participation_id": pidB, "round_id": r1, "decision": "shortlisted", "reason": "x"}, timeout=30).status_code in (401, 403))
ck("candidate token cannot override", cq("post", "/admin/decisions", tB, json={"campaign_id": cid, "candidate_id": idB, "participation_id": pidB, "round_id": r1, "decision": "shortlisted", "reason": "x"}).status_code in (401, 403))

# ── Section 9+10: reject->shortlist unblocks next round ──
ov = a("post", "/decisions", json={"campaign_id": cid, "candidate_id": idB, "participation_id": pidB, "round_id": r1, "decision": "shortlisted", "reason": "Strong interview; override reject"})
ck("Bravo manual shortlist recorded", ov.status_code == 200 and ov.json()["automatic_result"] == "rejected" and ov.json()["decision"] == "shortlisted", ov.text)
ck("Bravo automatic score unchanged after override", db.at_attempts.find_one({"participation_id": pidB, "round_id": r1})["score"] == 0)
ck("Bravo now eligible for R2 after manual shortlist", cq("post", f"/candidate/rounds/{r2}/start", tB).status_code == 200)

# ── Section 9+10: shortlist->reject blocks next round (fresh candidate, not yet in R2) ──
cc = a("post", f"/campaigns/{cid}/candidates", json={"name": "Charlie", "email": f"charlie{st}@t.dev", "phone": PH(3), "test_date": TODAY})
idC, pwC = cc.json()["id"], cc.json()["temp_password"]
tC, resC = run_r1(f"charlie{st}@t.dev", pwC, True)
pidC = str(db.at_participations.find_one({"campaign_id": cid, "candidate_id": idC})["_id"])
ck("Charlie auto shortlisted", resC["shortlisted"] is True)
a("post", "/decisions", json={"campaign_id": cid, "candidate_id": idC, "participation_id": pidC, "round_id": r1, "decision": "rejected", "reason": "Disqualified on review"})
ck("Charlie blocked from R2 after manual reject", cq("post", f"/candidate/rounds/{r2}/start", tC).status_code == 403)
ck("Charlie automatic score still 1 (unchanged)", db.at_attempts.find_one({"participation_id": pidC, "round_id": r1})["score"] == 1)

# ── Section 9: decision history preserved (two events on Bravo) ──
a("post", "/decisions", json={"campaign_id": cid, "candidate_id": idB, "participation_id": pidB, "round_id": r1, "decision": "rejected", "reason": "Reverting earlier decision"})
hist = list(db.at_decisions.find({"participation_id": pidB, "round_id": r1}))
ck("decision history keeps all events (>=2)", len(hist) >= 2, str(len(hist)))
ck("decision audit written", db.at_audit.count_documents({"action": "decision.override", "candidate_id": idB}) >= 2)

# ── Section 8: Full Result structure ──
fr = a("get", f"/campaigns/{cid}/full-result", params={"candidate_id": idA, "participation_number": 1}).json()
ck("full-result has candidate + campaign", fr["candidate"]["id"] == idA and fr["campaign"]["id"] == cid, str(fr)[:120])
ck("full-result lists all campaign rounds in order", [r["round_id"] for r in fr["rounds"]] == [r1, r2], str([r["round_id"] for r in fr["rounds"]]))
r1blk = next(r for r in fr["rounds"] if r["round_id"] == r1)
ck("full-result round has attempts with question review", len(r1blk["attempts"]) >= 1 and len(r1blk["attempts"][0]["questions"]) == 1, str(r1blk)[:160])
ck("full-result attempt has correct/incorrect/unanswered counts", "correct" in r1blk["attempts"][0] and "unanswered" in r1blk["attempts"][0])
frB = a("get", f"/campaigns/{cid}/full-result", params={"candidate_id": idB, "participation_number": 1}).json()
r1B = next(r for r in frB["rounds"] if r["round_id"] == r1)
ck("full-result shows automatic vs final decision", r1B["automatic_result"] == "rejected" and r1B["overridden"] is True, str(r1B)[:160])
ck("full-result decision history present", len(r1B["decision_history"]) >= 2, str(r1B["decision_history"]))

# ── Section 12: consolidated exposes automatic vs final + has_override ──
con = a("get", f"/campaigns/{cid}/results-consolidated", params={"page_size": 200}).json()
rowB = next(r for r in con["rows"] if r["candidate_id"] == idB)
cellB = rowB["rounds"][r1]
ck("consolidated keeps automatic_shortlisted", cellB["automatic_shortlisted"] is False)
ck("consolidated final_decision reflects latest override (rejected)", cellB["final_decision"] == "rejected" and cellB["overridden"] is True, str(cellB))
ck("consolidated has_override flag set", rowB["has_override"] is True)

# ── Section 6: consolidated filters ──
f_short = a("get", f"/campaigns/{cid}/results-consolidated", params={"shortlisted": "true", "page_size": 200}).json()
ck("filter shortlisted=true returns only rows with a shortlisted round", all(any((c or {}).get("final_decision") == "shortlisted" for c in r["rounds"].values()) for r in f_short["rows"]) and len(f_short["rows"]) >= 1, str(len(f_short["rows"])))
f_att = a("get", f"/campaigns/{cid}/results-consolidated", params={"attended": "attended", "page_size": 200}).json()
ck("filter attended excludes not_started", all(r["final_outcome"] != "not_started" for r in f_att["rows"]))
f_date = a("get", f"/campaigns/{cid}/results-consolidated", params={"date_from": TODAY, "date_to": TODAY, "page_size": 200}).json()
ck("filter today's date range returns the participations", len(f_date["rows"]) >= 3, str(len(f_date["rows"])))
f_none = a("get", f"/campaigns/{cid}/results-consolidated", params={"date_from": "2000-01-01", "date_to": "2000-01-02"}).json()
ck("filter past date range returns none", f_none["total"] == 0, str(f_none["total"]))

# ── Section 7: filtered export ──
exp = a("get", f"/campaigns/{cid}/export/consolidated.csv", params={"shortlisted": "true"})
rows_csv = list(csv.reader(io.StringIO(exp.text)))
ck("filtered CSV export respects shortlisted filter", len(rows_csv) - 1 == len(f_short["rows"]) and len(rows_csv) - 1 >= 1, f"csv={len(rows_csv)-1} api={len(f_short['rows'])}")
ck("export has Automatic/Final Decision columns", any("Automatic Result" in h for h in rows_csv[0]) and any("Final Decision" in h for h in rows_csv[0]))

# ── Section 14: zero-score threshold investigation ──
# Bravo (now eligible) completes R2 with a wrong answer -> score 0, threshold 0 -> automatic shortlisted True
s2b = cq("post", f"/candidate/rounds/{r2}/start", tB).json()
cq("post", f"/candidate/attempts/{s2b['id']}/answer", tB, json={"q_id": s2b["questions"][0]["q_id"], "text": "wrong"})
res2b_j = cq("post", f"/candidate/attempts/{s2b['id']}/submit", tB).json()
res2b = db.at_attempts.find_one({"_id": ObjectId(res2b_j["attempt_id"])})
ck("zero-score with threshold 0 is legitimately shortlisted (0 >= 0)", res2b["score"] == 0 and res2b["shortlisted"] is True, str(res2b))
# contrast: r1 threshold 1 -> zero score NOT shortlisted
ck("zero-score with threshold 1 is NOT shortlisted (0 < 1)", resB["shortlisted"] is False)

# ── auth guards on new endpoints ──
ck("full-result rejects candidate token", cq("get", f"/admin/campaigns/{cid}/full-result", tB, params={"candidate_id": idA}).status_code in (401, 403))

print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
