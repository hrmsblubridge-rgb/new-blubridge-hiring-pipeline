"""Stage 2/3/4 backend e2e (dev DB only; cleans up its fixtures).

Covers: IST test-date gate, one-participation default + repeat/different-campaign
authorizations, round retakes, cross-participation no-repeat, category-quota
shortage + review queue, consolidated one-row-per-participation results, XLSX/CSV
exports, admin + tokenized preview (no writes, no answer keys), persistent image
storage, CSV bulk question upload with validation + dup detection, answer summary,
candidate isolation and answer-key confidentiality.
"""
import os, time, io, base64, csv, requests, jwt, datetime, sys
from bson import ObjectId
from pymongo import MongoClient

B = "http://localhost:8001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers.update({"Authorization": f"Bearer {TOK}"})
def a(m, p, **k): k.setdefault("timeout", 30); return s.request(m, B + "/api/assess/admin" + p, **k)

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
def d(off=0): return (datetime.datetime.now(IST) + datetime.timedelta(days=off)).strftime("%Y-%m-%d")
TODAY, TMR, YDAY = d(0), d(1), d(-1)

PASS, FAIL = [], []
def ck(n, c, det=""):
    (PASS if c else FAIL).append(n); print(("PASS " if c else "FAIL ") + n + ("" if c else f" :: {det}"))

stamp = int(time.time())
rounds, campaigns, cand_ids = [], [], []

cs = requests.Session()
def cq(m, p, t, **k):
    h = k.pop("headers", {}); h["Authorization"] = f"Bearer {t}"
    k.setdefault("timeout", 30); return cs.request(m, B + "/api/assess" + p, headers=h, **k)
def login(cid, email, pw):
    return cs.post(B + "/api/assess/public/login", json={"campaign_id": cid, "email": email, "password": pw}).json()["token"]

# ── setup: R1 (mcq quota Apt=2, bank 6) + R2 (exact), 2 campaigns ──
r1 = a("post", "/rounds", json={"name": f"S2_R1_{stamp}", "duration_minutes": 20, "max_questions": 2,
       "category_quotas": [{"category": "Apt", "count": 2}], "shortlist_threshold": 1, "has_next_round": True,
       "form_fields": [{"key": "full_name", "label": "Full Name", "type": "text", "required": True, "order": 1}],
       "shortlist_message": "R1 ok"}).json()["id"]; rounds.append(r1)
for i in range(6):
    a("post", "/questions", json={"round_id": r1, "text": f"Apt q{i}", "type": "mcq", "category": "Apt",
      "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
r2 = a("post", "/rounds", json={"name": f"S2_R2_{stamp}", "duration_minutes": 15, "max_questions": 1,
       "category_quotas": [{"category": "T", "count": 1}], "shortlist_threshold": 1}).json()["id"]; rounds.append(r2)
a("post", "/questions", json={"round_id": r2, "text": "type OK", "type": "exact_text", "category": "T", "correct_answer": "OK"})
# shortage round: quota needs 3 but only 1 question
rS = a("post", "/rounds", json={"name": f"S2_RS_{stamp}", "duration_minutes": 10, "max_questions": 3,
       "category_quotas": [{"category": "X", "count": 3}], "shortlist_threshold": 1}).json()["id"]; rounds.append(rS)
a("post", "/questions", json={"round_id": rS, "text": "only one", "type": "mcq", "category": "X",
  "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
for rid in (r1, r2, rS): a("post", f"/rounds/{rid}/publish")

cA = a("post", "/campaigns", json={"name": f"S2_CA_{stamp}", "login_method": "password", "round_ids": [r1, r2]}).json()["id"]; campaigns.append(cA)
cB = a("post", "/campaigns", json={"name": f"S2_CB_{stamp}", "login_method": "password", "round_ids": [r1]}).json()["id"]; campaigns.append(cB)
cShort = a("post", "/campaigns", json={"name": f"S2_CS_{stamp}", "login_method": "password", "round_ids": [rS]}).json()["id"]; campaigns.append(cShort)
for c in (cA, cB, cShort): a("post", f"/campaigns/{c}/status", json={"status": "published"})

def mk_cand(cid, email, name="T", dt=None):
    j = a("post", f"/campaigns/{cid}/candidates", json={"name": name, "email": email}).json()
    cand_ids.append(j["id"])
    if dt: a("post", f"/candidates/{j['id']}/test-date", json={"test_date": dt})
    return j["id"], j["temp_password"]

# ═══ 1) IST test-date gate ═══
e1 = f"s2d_{stamp}@t.dev"; id1, pw1 = mk_cand(cA, e1, "DateUser")
t1 = login(cA, e1, pw1)
cq("post", "/candidate/form", t1, json={"responses": {"full_name": "DateUser"}})
a("post", f"/candidates/{id1}/test-date", json={"test_date": TMR})
rr = cq("post", f"/candidate/rounds/{r1}/start", t1)
ck("start blocked before assigned date", rr.status_code == 403 and "scheduled" in rr.text.lower(), rr.text)
a("post", f"/candidates/{id1}/test-date", json={"test_date": YDAY})
rr = cq("post", f"/candidate/rounds/{r1}/start", t1)
ck("start blocked after assigned date", rr.status_code == 403 and "passed" in rr.text.lower(), rr.text)
a("post", f"/candidates/{id1}/test-date", json={"test_date": TODAY})
st = cq("post", f"/candidate/rounds/{r1}/start", t1).json()
ck("start allowed on assigned date", "questions" in st and len(st["questions"]) == 2, str(st))
ck("answer keys hidden from candidate", all("_correct_option_id" not in q and "correct_option_id" not in q for q in st["questions"]), str(st["questions"][0].keys()))
p1_qids = sorted(q["q_id"] for q in st["questions"])

# answer-summary (Stage 4) mid-attempt
summ = cq("get", f"/candidate/attempts/{st['id']}/summary", t1).json()
ck("answer summary counts", summ["total"] == 2 and summ["unanswered"] == 2, str(summ))
for q in st["questions"]:
    cq("post", f"/candidate/attempts/{st['id']}/answer", t1, json={"q_id": q["q_id"], "selected_option_id": "a"})
summ = cq("get", f"/candidate/attempts/{st['id']}/summary", t1).json()
ck("answer summary after answering", summ["answered"] == 2 and summ["unanswered"] == 0, str(summ))
res = cq("post", f"/candidate/attempts/{st['id']}/submit", t1).json()
att_r1 = db.at_attempts.find_one({"_id": ObjectId(st["id"])})
ck("R1 shortlisted", att_r1["shortlisted"] is True, str(att_r1.get("shortlisted")))
# complete R2 so participation #1 completes
st2 = cq("post", f"/candidate/rounds/{r2}/start", t1).json()
cq("post", f"/candidate/attempts/{st2['id']}/answer", t1, json={"q_id": st2["questions"][0]["q_id"], "text": "OK"})
cq("post", f"/candidate/attempts/{st2['id']}/submit", t1)
ck("participation #1 marked completed", (db.at_participations.find_one({"campaign_id": cA, "candidate_id": id1, "participation_number": 1}) or {}).get("status") == "completed")

# ═══ 2) one-participation default + repeat_same_campaign ═══
rr = cq("post", f"/candidate/rounds/{r1}/start", t1)
ck("repeat same campaign blocked without auth", rr.status_code == 403 and "approv" in rr.text.lower(), rr.text)
az = a("post", "/authorizations", json={"type": "repeat_same_campaign", "campaign_id": cA, "candidate_id": id1, "test_date": TODAY, "reason": "second chance"})
ck("repeat auth created", az.status_code == 200, az.text)
st3 = cq("post", f"/candidate/rounds/{r1}/start", t1).json()
ck("participation #2 starts fresh", "questions" in st3 and len(st3["questions"]) == 2, str(st3))
p2_qids = sorted(q["q_id"] for q in st3["questions"])
ck("no-repeat across participations (disjoint logical ids)", set(p1_qids).isdisjoint(p2_qids), f"{p1_qids} vs {p2_qids}")
ck("participation #2 recorded", bool(db.at_participations.find_one({"campaign_id": cA, "candidate_id": id1, "participation_number": 2})))
ck("repeat auth consumed", (db.at_authorizations.find_one({"campaign_id": cA, "candidate_id": id1, "type": "repeat_same_campaign"}) or {}).get("consumed") is True)

# ═══ 3) different-campaign authorization ═══
# manual add of the same identity to another campaign is blocked (global duplicate rule)
ck("manual add same identity to another campaign blocked", a("post", f"/campaigns/{cB}/candidates", json={"name": "DateUser", "email": e1, "test_date": TODAY}).status_code == 409)
# the different-campaign authorization reuses the canonical identity and creates the cB record
a("post", "/authorizations", json={"type": "different_campaign", "campaign_id": cB, "candidate_id": id1, "test_date": TODAY, "reason": "cross campaign"})
id1b = str(db.at_candidates.find_one({"campaign_id": cB, "email": e1})["_id"])
t1b = login(cB, e1, pw1)
cq("post", "/candidate/form", t1b, json={"responses": {"full_name": "DateUser"}})
st = cq("post", f"/candidate/rounds/{r1}/start", t1b)
ck("different campaign allowed after auth", st.status_code == 200, st.text)

# ═══ 4) round_retake within a participation ═══
e2 = f"s2r_{stamp}@t.dev"; id2, pw2 = mk_cand(cA, e2, "RetakeUser", TODAY)
t2 = login(cA, e2, pw2)
cq("post", "/candidate/form", t2, json={"responses": {"full_name": "RetakeUser"}})
sa = cq("post", f"/candidate/rounds/{r1}/start", t2).json()
first_qids = sorted(q["q_id"] for q in sa["questions"])
for q in sa["questions"]:  # answer wrong -> not shortlisted
    cq("post", f"/candidate/attempts/{sa['id']}/answer", t2, json={"q_id": q["q_id"], "selected_option_id": "b"})
cq("post", f"/candidate/attempts/{sa['id']}/submit", t2)
rr = cq("post", f"/candidate/rounds/{r1}/start", t2)
ck("retake blocked without auth", rr.status_code == 403, rr.text)
az = a("post", "/authorizations", json={"type": "round_retake", "campaign_id": cA, "candidate_id": id2, "round_id": r1, "reason": "glitch"})
ck("round_retake auth", az.status_code == 200 and az.json()["new_attempt_number"] == 2, az.text)
sb = cq("post", f"/candidate/rounds/{r1}/start", t2).json()
ck("retake attempt #2 fresh questions", set(first_qids).isdisjoint(sorted(q["q_id"] for q in sb["questions"])), str(sb))
ck("retake stays in same participation", sb.get("attempt_number") == 2 and db.at_attempts.count_documents({"campaign_id": cA, "candidate_id": id2}) == 2)

# ═══ 5) category-quota shortage -> 409 + review queue ═══
e3 = f"s2s_{stamp}@t.dev"; id3, pw3 = mk_cand(cShort, e3, "ShortUser", TODAY)
t3 = login(cShort, e3, pw3)
rr = cq("post", f"/candidate/rounds/{rS}/start", t3)
ck("shortage blocks start (409)", rr.status_code == 409 and "unseen" in rr.text.lower(), rr.text)
rq = a("get", "/review-queue", params={"campaign_id": cShort}).json()["items"]
ck("shortage logged to review queue", any(x["kind"] == "question_shortage" for x in rq), str(rq))

# ═══ 6) consolidated results (one row per participation) ═══
cons = a("get", f"/campaigns/{cA}/results-consolidated").json()
rows_id1 = [r for r in cons["rows"] if r["candidate_id"] == id1]
ck("two participation rows for repeat candidate", len(rows_id1) == 2, str([(r["participation_number"]) for r in rows_id1]))
ck("consolidated has per-round columns", {rd["id"] for rd in cons["rounds"]} == {r1, r2}, str(cons["rounds"]))
row_p1 = next(r for r in rows_id1 if r["participation_number"] == 1)
ck("participation #1 outcome shortlisted/completed", row_p1["final_outcome"] in ("shortlisted", "completed"), str(row_p1["final_outcome"]))
ck("round cell carries score", (row_p1["rounds"].get(r1) or {}).get("score") == 2, str(row_p1["rounds"].get(r1)))
ck("filter by outcome works", all(r["final_outcome"] == "rejected" for r in a("get", f"/campaigns/{cA}/results-consolidated", params={"outcome": "rejected"}).json()["rows"]))

# ═══ 7) exports ═══
xr = a("get", f"/campaigns/{cA}/export/consolidated.xlsx")
ck("xlsx export ok", xr.status_code == 200 and "spreadsheet" in xr.headers.get("content-type", ""), xr.headers.get("content-type"))
cr = a("get", f"/campaigns/{cA}/export/consolidated.csv")
ck("consolidated csv ok", cr.status_code == 200 and "Participation #" in cr.text.splitlines()[0], cr.text[:80])
ck("answers csv still works", a("get", f"/campaigns/{cA}/export/answers.csv").status_code == 200)

# ═══ 8) preview (no writes, no keys) ═══
before = db.at_attempts.count_documents({"round_id": r1})
pv = a("get", f"/rounds/{r1}/preview").json()
ck("admin preview returns questions", len(pv["questions"]) == 2, str(pv))
ck("preview leaks no answer keys", all("correct_option_id" not in q for q in pv["questions"]))
ck("preview creates no attempt", db.at_attempts.count_documents({"round_id": r1}) == before)
pl = a("post", f"/rounds/{r1}/preview-link").json()
pub = cs.get(B + f"/api/assess/public/preview/{pl['token']}").json()
ck("tokenized public preview works", pub.get("preview") is True and len(pub["questions"]) == 2, str(pub)[:120])
camp_pv = a("get", f"/campaigns/{cA}/preview").json()
ck("campaign preview lists rounds", len(camp_pv["rounds"]) == 2, str(len(camp_pv["rounds"])))

# ═══ 9) persistent image storage ═══
png = base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c6360000002000154a24f3f0000000049454e44ae426082")).decode()
up = a("post", "/questions/upload-image-file", json={"round_id": r1, "data_url": f"data:image/png;base64,{png}"}).json()
ck("image upload returns relative url", up["image_url"].startswith("/api/assess/image/"), str(up))
img = cs.get(B + up["image_url"])
ck("image served from mongodb", img.status_code == 200 and img.headers.get("content-type", "").startswith("image/"), img.headers.get("content-type"))

# ═══ 10) CSV bulk question upload (validation + dup detection) ═══
buf = io.StringIO(); w = csv.writer(buf)
w.writerow(["text", "type", "category", "option1", "option2", "correct_option", "correct_answer"])
w.writerow(["Bulk MCQ one", "mcq", "Bulk", "A", "B", "1", ""])
w.writerow(["Bulk MCQ one", "mcq", "Bulk", "A", "B", "2", ""])   # dup within file
w.writerow(["Bulk text", "exact_text", "Bulk", "", "", "", "YES"])
w.writerow(["Bad mcq", "mcq", "Bulk", "A", "", "1", ""])          # too few options
content = base64.b64encode(buf.getvalue().encode()).decode()
bu = a("post", "/questions/bulk-upload-file", json={"round_id": r1, "filename": "q.csv", "content_b64": content}).json()
ck("bulk upload created valid rows", bu["created"] == 2, str(bu))
ck("bulk upload detected duplicate", bu["duplicates_skipped"] == 1, str(bu))
ck("bulk upload reported invalid row", any("option" in e["error"].lower() for e in bu["errors"]), str(bu["errors"]))

# ═══ 11) candidate isolation ═══
# id2's token cannot read id1's attempt
iso = cq("get", f"/candidate/attempts/{st3['id']}", t2)
ck("candidate cannot read another's attempt", iso.status_code == 404, iso.status_code)

# cleanup
for c in campaigns:
    db.at_campaigns.delete_many({"_id": ObjectId(c)})
    db.at_candidates.delete_many({"campaign_id": c})
    db.at_attempts.delete_many({"campaign_id": c})
    db.at_participations.delete_many({"campaign_id": c})
    db.at_authorizations.delete_many({"campaign_id": c})
    db.at_retakes.delete_many({"campaign_id": c})
    db.at_form_responses.delete_many({"campaign_id": c})
    db.at_review_queue.delete_many({"campaign_id": c})
for rd in rounds:
    db.at_rounds.delete_many({"_id": ObjectId(rd)})
    db.at_questions.delete_many({"round_id": rd})
    db.at_images.delete_many({"round_id": rd})

print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
