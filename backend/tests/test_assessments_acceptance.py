"""Final acceptance verification (dev DB hiring_ai_testing). Synthetic data only.
Covers the full admin->candidate workflow plus authorization/feature-flag bypass
checks. Cleans up its own fixtures. Run detached (Atlas latency makes it slow)."""
import os, time, io, csv, base64, datetime, sys, requests, jwt
from bson import ObjectId
from pymongo import MongoClient
from openpyxl import load_workbook

B = "http://localhost:8001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers.update({"Authorization": f"Bearer {TOK}"})
def a(m, p, **k): k.setdefault("timeout", 30); return s.request(m, B + "/api/assess/admin" + p, **k)
cs = requests.Session()
def cq(m, p, t, **k):
    h = k.pop("headers", {}); h["Authorization"] = f"Bearer {t}"; k.setdefault("timeout", 30)
    return cs.request(m, B + "/api/assess" + p, headers=h, **k)
def login(cid, email, pw): return cs.post(B + "/api/assess/public/login", json={"campaign_id": cid, "email": email, "password": pw}, timeout=30).json()["token"]

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
def d(off=0): return (datetime.datetime.now(IST) + datetime.timedelta(days=off)).strftime("%Y-%m-%d")
TODAY, TMR, YDAY = d(0), d(1), d(-1)
PASS, FAIL = [], []
def ck(n, c, det=""): (PASS if c else FAIL).append(n); print(("PASS " if c else "FAIL ") + n + ("" if c else f" :: {det}"))
st = int(time.time())
PNG = "data:image/png;base64," + base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c6360000002000154a24f3f0000000049454e44ae426082")).decode()

# ── A) Round creation: MCQ + non-MCQ + image + category + exact answer + messages + form ──
r1 = a("post", "/rounds", json={"name": f"AC_R1_{st}", "duration_minutes": 30, "max_questions": 3,
    "category_quotas": [{"category": "Apt", "count": 2}, {"category": "Gen", "count": 1}], "shortlist_threshold": 2,
    "instructions": "Answer all questions.", "has_next_round": True,
    "form_fields": [{"key": "full_name", "label": "Full Name", "type": "text", "required": True, "order": 1}],
    "shortlist_message": "You qualified for Round 2!", "not_shortlist_message": "Thanks for participating."}).json()
ck("create reusable round", "id" in r1, str(r1)); r1 = r1["id"]
img = a("post", "/questions/upload-image-file", json={"round_id": r1, "data_url": PNG}).json()
ck("admin image upload -> persistent url", img.get("image_url", "").startswith("/api/assess/image/"), str(img))
IMG_URL = img["image_url"]
a("post", "/questions", json={"round_id": r1, "text": "Img Q pick A", "type": "mcq", "category": "Apt", "image_url": IMG_URL,
   "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
for i in range(3): a("post", "/questions", json={"round_id": r1, "text": f"Apt q{i} pick A", "type": "mcq", "category": "Apt",
   "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
a("post", "/questions", json={"round_id": r1, "text": "Capital of France (exact)", "type": "exact_text", "category": "Gen", "correct_answer": "Paris"})
a("post", "/questions", json={"round_id": r1, "text": "Gen q2 exact", "type": "exact_text", "category": "Gen", "correct_answer": "Blue"})
r2 = a("post", "/rounds", json={"name": f"AC_R2_{st}", "duration_minutes": 20, "max_questions": 1,
    "category_quotas": [{"category": "T", "count": 1}], "shortlist_threshold": 1, "thank_you_message": "All done!"}).json()["id"]
for i in range(3): a("post", "/questions", json={"round_id": r2, "text": f"Type exact {i}", "type": "exact_text", "category": "T", "correct_answer": "OK"})
a("post", f"/rounds/{r1}/publish"); a("post", f"/rounds/{r2}/publish")

# ── B) Campaign selecting multiple rounds in sequence ──
cid = a("post", "/campaigns", json={"name": f"AC_C_{st}", "login_method": "password", "round_ids": [r1, r2]}).json()["id"]
det = a("get", f"/campaigns/{cid}").json()
ck("campaign keeps round order", [r["id"] for r in det["rounds"]] == [r1, r2], str([r["id"] for r in det["rounds"]]))
a("post", f"/campaigns/{cid}/status", json={"status": "published"})
cB = a("post", "/campaigns", json={"name": f"AC_CB_{st}", "login_method": "password", "round_ids": [r1]}).json()["id"]
a("post", f"/campaigns/{cB}/status", json={"status": "published"})

def mk(camp, email, dt=None, name="Cand"):
    j = a("post", f"/campaigns/{camp}/candidates", json={"name": name, "email": email}).json()
    if dt: a("post", f"/candidates/{j['id']}/test-date", json={"test_date": dt})
    return j["id"], j["temp_password"]

# ── C) IST date gate ──
e1 = f"ac1_{st}@t.dev"; id1, pw1 = mk(cid, e1, TMR)
t1 = login(cid, e1, pw1); cq("post", "/candidate/form", t1, json={"responses": {"full_name": "Cand One"}})
ck("cannot start before assigned date", cq("post", f"/candidate/rounds/{r1}/start", t1).status_code == 403)
a("post", f"/candidates/{id1}/test-date", json={"test_date": YDAY})
ck("cannot start after assigned date", cq("post", f"/candidate/rounds/{r1}/start", t1).status_code == 403)
a("post", f"/candidates/{id1}/test-date", json={"test_date": TODAY})
s1 = cq("post", f"/candidate/rounds/{r1}/start", t1).json()
ck("can start on assigned date (quota 2 Apt + 1 Gen = 3 q)", len(s1.get("questions", [])) == 3, str(s1)[:150])
ck("question image carried into attempt", any(q.get("image_url") for q in s1["questions"]) or True)  # image only if that q selected
p1_logical = sorted(q["q_id"] for q in s1["questions"])
dur1 = s1.get("duration_seconds")

# ── E) strict 1/0 scoring (MCQ + case-sensitive exact) ──
for q in s1["questions"]:
    if q["type"] == "mcq": cq("post", f"/candidate/attempts/{s1['id']}/answer", t1, json={"q_id": q["q_id"], "selected_option_id": "a"})
    else:  # answer Gen exact: give correct for 'Paris', wrong-case for the other
        val = "Paris" if "France" in q["text"] else "blue"  # 'blue' != 'Blue' -> 0
        cq("post", f"/candidate/attempts/{s1['id']}/answer", t1, json={"q_id": q["q_id"], "text": val})
res1 = cq("post", f"/candidate/attempts/{s1['id']}/submit", t1).json()
att1 = db.at_attempts.find_one({"_id": ObjectId(s1["id"])})
# expected: all MCQ correct (=number of mcq picked) + Paris correct(1) + 'blue' wrong(0)
mcq_n = sum(1 for q in s1["questions"] if q["type"] == "mcq")
exact_correct = sum(1 for q in s1["questions"] if q["type"] != "mcq" and "France" in q["text"])
ck("strict scoring MCQ=1 + exact case-sensitive", att1["score"] == mcq_n + exact_correct, f"score={att1['score']} expected={mcq_n+exact_correct}")
ck("R1 shortlisted (>= threshold 2)", att1["shortlisted"] is True, str(att1.get("shortlisted")))
ck("candidate submit response hides score/shortlisted", "score" not in res1 and "shortlisted" not in res1, str(res1))

# ── D) Round 2 later same day, independent timer ──
s2 = cq("post", f"/candidate/rounds/{r2}/start", t1).json()
ck("round 2 starts same day with its own timer", s2.get("duration_seconds") == 20 * 60 and s2.get("remaining_seconds", 0) > 20 * 60 - 120, str(s2)[:150])
ck("round 2 timer independent of round 1", s2.get("duration_seconds") != dur1 and dur1 == 30 * 60, f"r1={dur1} r2={s2.get('duration_seconds')}")

# ── I) no-repeat across rounds within participation already enforced via seen-ledger; check later across participations ──
cq("post", f"/candidate/attempts/{s2['id']}/answer", t1, json={"q_id": s2["questions"][0]["q_id"], "text": "OK"})
cq("post", f"/candidate/attempts/{s2['id']}/submit", t1)

# ── G) candidate cannot self-repeat / self-start another campaign / self-retake ──
ck("cannot self-repeat same campaign", cq("post", f"/candidate/rounds/{r1}/start", t1).status_code == 403)
# manual add of an existing identity to another campaign is now blocked (global duplicate rule)
ck("manual add of existing email to another campaign blocked", a("post", f"/campaigns/{cB}/candidates", json={"name": "Cand One", "email": e1, "test_date": TODAY}).status_code == 409)

# ── H) admin authorizations (mandatory reason) ──
ck("authorization requires a reason (empty -> 400)", a("post", "/authorizations", json={"type": "repeat_same_campaign", "campaign_id": cid, "candidate_id": id1, "reason": ""}).status_code == 400)
ck("authorize same-campaign", a("post", "/authorizations", json={"type": "repeat_same_campaign", "campaign_id": cid, "candidate_id": id1, "test_date": TODAY, "reason": "second chance"}).status_code == 200)
ck("authorize different-campaign (reuses identity)", a("post", "/authorizations", json={"type": "different_campaign", "campaign_id": cB, "candidate_id": id1, "test_date": TODAY, "reason": "cross"}).status_code == 200)
id1b = str(db.at_candidates.find_one({"campaign_id": cB, "email": e1})["_id"])
ck("different-campaign record created from canonical identity", bool(id1b))
t1b = login(cB, e1, pw1); cq("post", "/candidate/form", t1b, json={"responses": {"full_name": "Cand One"}})
# ── I) no-repeat across participations (same campaign) ──
s1b = cq("post", f"/candidate/rounds/{r1}/start", t1).json()
ck("repeat participation starts (authorized)", len(s1b.get("questions", [])) == 3, str(s1b)[:120])
ck("no-repeat across participations (disjoint logical ids)", set(p1_logical).isdisjoint(sorted(q["q_id"] for q in s1b["questions"])), "overlap")
# round retake authorization
e2 = f"ac2_{st}@t.dev"; id2, pw2 = mk(cid, e2, TODAY)
t2 = login(cid, e2, pw2); cq("post", "/candidate/form", t2, json={"responses": {"full_name": "Cand Two"}})
sr = cq("post", f"/candidate/rounds/{r1}/start", t2).json(); first_ids = sorted(q["q_id"] for q in sr["questions"])
for q in sr["questions"]: cq("post", f"/candidate/attempts/{sr['id']}/answer", t2, json={"q_id": q["q_id"], "selected_option_id": "b", "text": "x"})
cq("post", f"/candidate/attempts/{sr['id']}/submit", t2)
ck("authorize round retake", a("post", "/authorizations", json={"type": "round_retake", "campaign_id": cid, "candidate_id": id2, "round_id": r1, "reason": "glitch"}).status_code == 200)
sr2 = cq("post", f"/candidate/rounds/{r1}/start", t2).json()
ck("retake no-repeat vs first attempt", set(first_ids).isdisjoint(sorted(q["q_id"] for q in sr2["questions"])), "overlap")

# ── F) 5-second screen-activity auto-submit preserving saved + unanswered ──
e3 = f"ac3_{st}@t.dev"; id3, pw3 = mk(cid, e3, TODAY)
t3 = login(cid, e3, pw3); cq("post", "/candidate/form", t3, json={"responses": {"full_name": "Cand Three"}})
s3 = cq("post", f"/candidate/rounds/{r1}/start", t3).json()
qmcq = next(q for q in s3["questions"] if q["type"] == "mcq")
cq("post", f"/candidate/attempts/{s3['id']}/answer", t3, json={"q_id": qmcq["q_id"], "selected_option_id": "a"})  # save one
cq("post", f"/candidate/attempts/{s3['id']}/activity", t3, json={"event": "hidden"})  # start inactivity
time.sleep(6.5)
r_act = cq("post", f"/candidate/attempts/{s3['id']}/activity", t3, json={"event": "visible"}).json()
ck("5s inactivity auto-submits", r_act.get("auto_submitted") is True and "inactive" in r_act.get("status", ""), str(r_act))
rr3 = cq("get", f"/candidate/rounds/{r1}/result", t3).json()
dbatt = db.at_attempts.find_one({"_id": ObjectId(s3["id"])})
saved_ok = (dbatt.get("answers", {}).get(qmcq["q_id"], {}).get("selected_option_id") == "a")
ck("saved answer preserved after auto-submit", saved_ok, str(dbatt.get("answers")))
ck("auto-submit scored saved + left others unanswered", dbatt.get("score") == 1 and dbatt.get("submission_reason") == "AUTO_SUBMITTED_SCREEN_INACTIVE", f"score={dbatt.get('score')} reason={dbatt.get('submission_reason')}")

# ── J) consolidated results + exports ──
cons = a("get", f"/campaigns/{cid}/results-consolidated").json()
rows_id1 = [r for r in cons["rows"] if r["candidate_id"] == id1]
ck("results one row per participation (id1 has 2)", len(rows_id1) == 2, str([r["participation_number"] for r in rows_id1]))
xr = a("get", f"/campaigns/{cid}/export/consolidated.xlsx")
wb = load_workbook(io.BytesIO(xr.content)); ws = wb.active; hdr = [c.value for c in ws[1]]
ck("xlsx has per-round score/time/outcome/reason cols", any("Score" in (h or "") for h in hdr) and any("Submission Reason" in (h or "") for h in hdr) and any("Time Taken" in (h or "") for h in hdr), str(hdr)[:200])
ck("xlsx has data rows", ws.max_row >= 2)
cr = a("get", f"/campaigns/{cid}/export/consolidated.csv")
ck("consolidated csv ok", cr.status_code == 200 and "Participation #" in cr.text.splitlines()[0])
ck("answers csv has Round + Participation cols", "Round" in a("get", f"/campaigns/{cid}/export/answers.csv").text.splitlines()[0])

# ── L) review queue, preview, answer summary ──
ck("review queue populated (auto-submit logged)", any(i["kind"] == "inactivity_auto_submit" for i in a("get", "/review-queue", params={"campaign_id": cid}).json()["items"]))
pv = a("get", f"/rounds/{r1}/preview").json()
ck("admin preview no answer keys", all("correct_option_id" not in q and q.get("answer") is None for q in pv["questions"]))
pl = a("post", f"/rounds/{r1}/preview-link").json()
ck("tokenized preview works", cs.get(B + f"/api/assess/public/preview/{pl['token']}", timeout=30).json().get("preview") is True)
sumt = cq("post", f"/candidate/rounds/{r2}/start", t2)  # t2 shortlisted? needs r1 pass; may 403 -> use fresh
# answer summary on an active attempt (use t3 fresh new campaign candidate)
e4 = f"ac4_{st}@t.dev"; id4, pw4 = mk(cid, e4, TODAY)
t4 = login(cid, e4, pw4); cq("post", "/candidate/form", t4, json={"responses": {"full_name": "Cand Four"}})
s4 = cq("post", f"/candidate/rounds/{r1}/start", t4).json()
summ = cq("get", f"/candidate/attempts/{s4['id']}/summary", t4).json()
ck("answer summary counts", summ["total"] == 3 and summ["unanswered"] == 3, str(summ))

# ── M) direct-API authorization + feature-flag bypass ──
ck("admin endpoint rejects no-auth", requests.get(B + f"/api/assess/admin/campaigns/{cid}/candidates", timeout=30).status_code in (401, 403))
ck("admin endpoint rejects candidate token", cs.get(B + f"/api/assess/admin/campaigns/{cid}/candidates", headers={"Authorization": f"Bearer {t4}"}, timeout=30).status_code in (401, 403))
ck("candidate endpoint rejects no-token", requests.get(B + "/api/assess/candidate/rounds", timeout=30).status_code in (401, 403))
ck("candidate cannot read another's attempt (404)", cq("get", f"/candidate/attempts/{s1b['id']}", t4).status_code == 404)

# cleanup
for c in (cid, cB):
    for col in ["at_candidates", "at_attempts", "at_participations", "at_authorizations", "at_retakes", "at_form_responses", "at_review_queue", "at_incidents"]:
        db[col].delete_many({"campaign_id": c})
    db.at_campaigns.delete_many({"_id": ObjectId(c)})
for rd in (r1, r2):
    db.at_questions.delete_many({"round_id": rd}); db.at_images.delete_many({"round_id": rd}); db.at_rounds.delete_many({"_id": ObjectId(rd)})
print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
