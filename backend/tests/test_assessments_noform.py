"""Focused regression: campaigns with NO form fields must be startable, and
non-first rounds must be 'locked' (not 'needs_form') before eligibility."""
import os, time, requests
from datetime import datetime, timezone, timedelta
import jwt
from pymongo import MongoClient

B = "http://localhost:8001"
s = requests.Session()
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
tok = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.now(timezone.utc) + timedelta(hours=2)}, os.environ["JWT_SECRET"], algorithm="HS256")
s.headers.update({"Authorization": f"Bearer {tok}"})
def p(path, **k): return s.post(B + "/api/assess/admin" + path, **k)

stamp = int(time.time())
PASS, FAIL = [], []
def ck(n, c, d=""):
    (PASS if c else FAIL).append(n); print(("PASS" if c else "FAIL") + " :: " + n + ("" if c else f" — {d}"))

c = p("/campaigns", json={"name": f"NoForm {stamp}", "login_method": "password", "form_fields": []}).json()
cid = c["id"]
for i in range(3): p("/questions", json={"campaign_id": cid, "text": f"q{i}", "type": "mcq", "category": "G",
                     "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
r1 = p(f"/campaigns/{cid}/rounds", json={"name": "R1", "order": 1, "duration_minutes": 10, "max_questions": 2, "shortlist_threshold": 1}).json()
r2 = p(f"/campaigns/{cid}/rounds", json={"name": "R2", "order": 2, "duration_minutes": 10, "max_questions": 1, "shortlist_threshold": 1}).json()
p(f"/rounds/{r1['id']}/publish"); p(f"/rounds/{r2['id']}/publish")
p(f"/campaigns/{cid}/status", json={"status": "published"})
cand = p(f"/campaigns/{cid}/candidates", json={"name": "NF", "email": f"nf{stamp}@t.dev"}).json()
pw = cand["temp_password"]

cs = requests.Session()
lr = cs.post(B + "/api/assess/public/login", json={"campaign_id": cid, "email": f"nf{stamp}@t.dev", "password": pw})
ck("login", lr.status_code == 200, lr.text)
ctok = lr.json()["token"]; H = {"Authorization": f"Bearer {ctok}"}

rr = cs.get(B + "/api/assess/candidate/rounds", headers=H).json()["rounds"]
ck("R1 available without form", rr[0]["state"] == "available", str(rr[0]["state"]))
ck("R2 locked (not needs_form)", rr[1]["state"] == "locked", str(rr[1]["state"]))

st = cs.post(B + f"/api/assess/candidate/rounds/{r1['id']}/start", headers=H)
ck("start without form works", st.status_code == 200, st.text)
aid = st.json()["id"]
for q in st.json()["questions"]:
    cs.post(B + f"/api/assess/candidate/attempts/{aid}/answer", headers=H, json={"q_id": q["q_id"], "selected_option_id": "a"})
sub = cs.post(B + f"/api/assess/candidate/attempts/{aid}/submit", headers=H).json()
ck("scored correctly 2/2", sub["score"] == 2, str(sub))

# cleanup
db.at_campaigns.delete_many({"name": f"NoForm {stamp}"})
for coll in ["at_rounds", "at_questions", "at_candidates", "at_attempts", "at_form_responses", "at_retakes"]:
    db[coll].delete_many({"campaign_id": cid})
print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
import sys; sys.exit(1 if FAIL else 0)
