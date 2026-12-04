"""Stage-1 e2e: reusable round templates + campaign round selection + reuse,
plus full candidate flow on the new model. Dev DB only; cleans up its fixtures."""
import os, time, requests, jwt, datetime, sys
from pymongo import MongoClient
from bson import ObjectId

B = "http://localhost:8001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers.update({"Authorization": f"Bearer {TOK}"})
def a(m, p, **k): return s.request(m, B + "/api/assess/admin" + p, **k)

PASS, FAIL = [], []
def ck(n, c, d=""):
    (PASS if c else FAIL).append(n); print(("PASS " if c else "FAIL ") + n + ("" if c else f" :: {d}"))

stamp = int(time.time())
created_rounds, created_campaigns = [], []

# 1) reusable round template with its OWN form + messages
r = a("post", "/rounds", json={
    "name": f"Aptitude {stamp}", "duration_minutes": 20, "max_questions": 3,
    "category_quotas": [{"category": "Apt", "count": 2}, {"category": "Logic", "count": 1}],
    "shortlist_threshold": 2, "has_next_round": True,
    "form_fields": [{"key": "full_name", "label": "Full Name", "type": "text", "required": True, "order": 1}],
    "shortlist_message": "You passed Aptitude!", "instructions": "Answer carefully."})
ck("create round template", r.status_code == 200, r.text)
r1 = r.json()["id"]; created_rounds.append(r1)
ck("round owns form + slug", r.json()["form_fields"] and r.json()["slug"], r.text)

# questions into the round
def mkq(cat, correct, n): return {"round_id": r1, "text": f"{cat} q{n}", "type": "mcq", "category": cat,
    "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": correct}
for i in range(3): a("post", "/questions", json=mkq("Apt", "a", i))
for i in range(2): a("post", "/questions", json=mkq("Logic", "b", i))
cats = a("get", f"/rounds/{r1}/categories").json()["categories"]
ck("round categories", {c["category"] for c in cats} == {"Apt", "Logic"}, str(cats))
ql = a("get", "/questions", params={"round_id": r1}).json()["questions"]
ck("5 questions in round bank", len(ql) == 5, str(len(ql)))

# second round template (typed)
r = a("post", "/rounds", json={"name": f"Typed {stamp}", "duration_minutes": 15, "max_questions": 1,
      "category_quotas": [{"category": "T", "count": 1}], "shortlist_threshold": 1})
r2 = r.json()["id"]; created_rounds.append(r2)
a("post", "/questions", json={"round_id": r2, "text": "type OK", "type": "exact_text", "category": "T", "correct_answer": "OK"})

# publish rounds
ck("publish r1", a("post", f"/rounds/{r1}/publish").status_code == 200)
ck("publish r2", a("post", f"/rounds/{r2}/publish").status_code == 200)
avail = a("get", "/rounds-available").json()["rounds"]
ck("rounds-available lists published", any(x["id"] == r1 for x in avail))

# 2) campaign selects rounds in order
c = a("post", "/campaigns", json={"name": f"Camp {stamp}", "login_method": "password", "round_ids": [r1, r2]})
cid = c.json()["id"]; created_campaigns.append(cid)
ck("campaign has round_ids", c.json()["round_ids"] == [r1, r2], c.text)
ck("publish campaign", a("post", f"/campaigns/{cid}/status", json={"status": "published"}).status_code == 200)

# 3) REUSE same round in a second campaign
c2 = a("post", "/campaigns", json={"name": f"Camp2 {stamp}", "login_method": "password", "round_ids": [r1]})
cid2 = c2.json()["id"]; created_campaigns.append(cid2)
a("post", f"/campaigns/{cid2}/status", json={"status": "published"})
rl = a("get", "/rounds").json()["rounds"]
usage = next(x for x in rl if x["id"] == r1)["usage_count"]
ck("round reused in 2 campaigns (usage_count>=2)", usage >= 2, str(usage))

# 4) duplicate round -> independent bank
dup = a("post", f"/rounds/{r1}/duplicate").json(); created_rounds.append(dup["id"])
dql = a("get", "/questions", params={"round_id": dup["id"]}).json()["questions"]
ck("duplicate copies questions with new logical ids", len(dql) == 5 and dql[0]["logical_id"] != ql[0]["logical_id"], str(len(dql)))

# 5) candidate flow on new model
cand = a("post", f"/campaigns/{cid}/candidates", json={"name": "C", "email": f"c{stamp}@t.dev"}).json()
pw = cand["temp_password"]
today_ist = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
ck("assign test date (IST today)", a("post", f"/candidates/{cand['id']}/test-date", json={"test_date": today_ist}).status_code == 200)
cs = requests.Session()
def cq(m, p, t, **k):
    h = k.pop("headers", {}); h["Authorization"] = f"Bearer {t}"; return cs.request(m, B + "/api/assess" + p, headers=h, **k)
tok = cs.post(B + "/api/assess/public/login", json={"campaign_id": cid, "email": f"c{stamp}@t.dev", "password": pw}).json()["token"]
me = cq("get", "/candidate/me", tok).json()
ck("form comes from first round", len(me["campaign"]["form_fields"]) == 1, str(me["campaign"]["form_fields"]))
ck("start blocked before form", cq("post", f"/candidate/rounds/{r1}/start", tok).status_code == 400)
cq("post", "/candidate/form", tok, json={"responses": {"full_name": "C"}})
st = cq("post", f"/candidate/rounds/{r1}/start", tok).json()
ck("allocated 3 by round bank + quota", len(st["questions"]) == 3, str(len(st["questions"])))
for q in st["questions"]:
    cq("post", f"/candidate/attempts/{st['id']}/answer", tok, json={"q_id": q["q_id"], "selected_option_id": "a" if q["category"] == "Apt" else "b"})
res = cq("post", f"/candidate/attempts/{st['id']}/submit", tok).json()
att = db.at_attempts.find_one({"_id": ObjectId(st["id"])})
ck("scored 3/3 shortlisted", att["score"] == 3 and att["shortlisted"], str(att.get("score")))
rr = cq("get", "/candidate/state", tok).json()
ck("round2 is the next eligible round after shortlist", rr["stage"] == "round" and rr["round"]["id"] == r2 and rr["is_next"] is True, str(rr.get("stage")))

# cleanup
for cc in created_campaigns: db.at_campaigns.delete_many({"_id": __import__("bson").ObjectId(cc)})
for rd in created_rounds:
    db.at_rounds.delete_many({"_id": __import__("bson").ObjectId(rd)})
    db.at_questions.delete_many({"round_id": rd})
db.at_candidates.delete_many({"campaign_id": {"$in": created_campaigns}})
db.at_attempts.delete_many({"campaign_id": {"$in": created_campaigns}})
db.at_form_responses.delete_many({"campaign_id": {"$in": created_campaigns}})
print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
