"""Corrections 5 (Job Role) + 6 (Campaign slug) + submit/form idempotency. Dev DB only, synthetic."""
import os, time, datetime, sys, requests, jwt, base64, io, csv
from pymongo import MongoClient

B = "http://localhost:8001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers["Authorization"] = f"Bearer {TOK}"
def a(m, p, **k): k.setdefault("timeout", 30); return s.request(m, B + "/api/assess/admin" + p, **k)
cs = requests.Session()
def cq(m, p, t, **k):
    k.setdefault("timeout", 30); h = k.pop("headers", {}); h["Authorization"] = f"Bearer {t}"
    return cs.request(m, B + "/api/assess" + p, headers=h, **k)
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30)); TODAY = datetime.datetime.now(IST).strftime("%Y-%m-%d")
PASS, FAIL = [], []
def ck(n, c, det=""): (PASS if c else FAIL).append(n); print(("PASS " if c else "FAIL ") + n + ("" if c else f" :: {det}"))
st = int(time.time()); PH = lambda n: f"94{str(st)[-8:]}{n}"
ck("dev DB", os.environ["DB_NAME"] == "hiring_ai_testing")

# ── round + campaign (slug auto-generated from name) ──
r1 = a("post", "/rounds", json={"name": f"JR_R1_{st}", "duration_minutes": 20, "max_questions": 1,
    "category_quotas": [{"category": "G", "count": 1}], "shortlist_threshold": 0,
    "form_fields": [{"key": "full_name", "label": "Name", "type": "text", "required": True, "order": 1}]}).json()["id"]
a("post", "/questions", json={"round_id": r1, "text": "Pick A", "type": "mcq", "category": "G",
   "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
a("post", f"/rounds/{r1}/publish")

camp_name = f"BluBridge Dev Role Assessment {st}"
cj = a("post", "/campaigns", json={"name": camp_name, "login_method": "password", "round_ids": [r1], "job_role": ""}).json()
cid = cj["id"]
ck("campaign slug auto-generated, lowercase+hyphenated", cj.get("slug", "").startswith("blubridge-dev-role-assessment"), str(cj.get("slug")))
ck("candidate_url present", "/assessment/" in (cj.get("candidate_url") or ""), str(cj.get("candidate_url")))
slug = cj["slug"]

# unique slug on collision (same name again)
cj2 = a("post", "/campaigns", json={"name": camp_name, "login_method": "password", "round_ids": [r1]}).json()
ck("duplicate name -> unique slug", cj2.get("slug") != slug and cj2.get("slug", "").startswith("blubridge-dev-role-assessment"), str(cj2.get("slug")))

# editing name does NOT silently change an existing slug
a("put", f"/campaigns/{cid}", json={"name": camp_name + " RENAMED", "login_method": "password", "round_ids": [r1]})
cg = a("get", f"/campaigns/{cid}").json()
ck("published slug not auto-changed on name edit", cg.get("slug") == slug, str(cg.get("slug")))

# admin can explicitly edit the slug (kept unique)
newslug = f"custom-dev-slug-{st}"
a("put", f"/campaigns/{cid}", json={"name": camp_name, "login_method": "password", "round_ids": [r1], "slug": newslug})
cg2 = a("get", f"/campaigns/{cid}").json()
ck("admin can edit slug", cg2.get("slug") == newslug, str(cg2.get("slug")))
slug = newslug
a("post", f"/campaigns/{cid}/status", json={"status": "published"})

# ── candidate with job_role (dev catalog has 'QA Engineer') ──
bad = a("post", f"/campaigns/{cid}/candidates", json={"name": "Bad Role", "email": f"bad{st}@t.dev", "phone": PH(9),
        "test_date": TODAY, "use_phone_as_password": False, "password": "Test@12345", "job_role": "Totally Unknown Role XYZ"})
ck("unrecognized job_role rejected (400)", bad.status_code == 400, f"{bad.status_code}:{bad.text[:80]}")

cand = a("post", f"/campaigns/{cid}/candidates", json={"name": "JR Cand", "email": f"jr{st}@t.dev", "phone": PH(1),
         "test_date": TODAY, "use_phone_as_password": False, "password": "Test@12345", "job_role": "qa engineer"}).json()
ck("manual candidate stores job_role (normalized to catalog case)", cand.get("job_role") == "QA Engineer", str(cand.get("job_role")))

# edit job_role
a("patch", f"/candidates/{cand['id']}", json={"job_role": "QA Engineer"})
lc = a("get", f"/campaigns/{cid}/candidates", params={"job_role": "QA"}).json()
ck("candidate list filters by job_role", any(c["id"] == cand["id"] for c in lc["candidates"]) and lc["total"] >= 1, str(lc["total"]))
ck("job_role shown in candidate list", (lc["candidates"][0].get("job_role") if lc["candidates"] else "") == "QA Engineer")

# ── public candidate access BY SLUG (not just id) ──
pc = cs.get(B + f"/api/assess/public/campaign/{slug}", timeout=30).json()
ck("public campaign resolvable by slug", pc.get("id") == cid and pc.get("open") is True, str(pc)[:120])
tok = cs.post(B + "/api/assess/public/login", json={"campaign_id": slug, "email": f"jr{st}@t.dev", "password": "Test@12345"}, timeout=30).json()
ck("candidate can log in via slug", "token" in tok, str(tok)[:120])
t = tok["token"]
me = cq("get", "/candidate/me", t).json()
ck("slug-login token resolves to the right campaign", me["campaign"]["id"] == cid)
# old ID-based link still works
pc_id = cs.get(B + f"/api/assess/public/campaign/{cid}", timeout=30).json()
ck("old ID-based campaign link still works", pc_id.get("id") == cid)

# ── sample templates include job_role column ──
scsv = a("get", "/candidates/sample.csv").text
ck("candidate CSV template has job_role column", "job_role" in scsv.splitlines()[0], scsv.splitlines()[0])
sx = a("get", "/candidates/sample.xlsx")
ck("candidate XLSX template downloads", sx.status_code == 200 and len(sx.content) > 100)

# ── CSV import with job_role column ──
imp_csv = ("name,email,phone,campaign_id,campaign_name,test_date,use_phone_as_password,password,job_role\r\n"
           f"Imp One,imp1{st}@t.dev,{PH(5)},{cid},,{TODAY},NO,Test@12345,QA Engineer\r\n")
b64 = "data:text/csv;base64," + base64.b64encode(imp_csv.encode()).decode()
val = a("post", "/candidates/import/validate", json={"filename": "c.csv", "content_b64": b64}).json()
ck("import validate carries job_role", val["valid_count"] == 1 and val["valid"][0].get("job_role") == "QA Engineer", str(val)[:160])
conf = a("post", "/candidates/import/confirm", json={"filename": "c.csv", "content_b64": b64}).json()
ck("import confirm creates candidate", conf["created"] == 1, str(conf))
imported = db.at_candidates.find_one({"email": f"imp1{st}@t.dev"})
ck("imported candidate has job_role stored", (imported or {}).get("job_role") == "QA Engineer")

# ── Correction 2 backend: idempotent submit, no duplicate scoring ──
cq("post", "/candidate/form", t, json={"responses": {"full_name": "JR Cand"}})
sres = cq("post", f"/candidate/rounds/{r1}/start", t)
ck("candidate can start round via slug session", sres.status_code == 200 and "id" in sres.json(), f"{sres.status_code}:{sres.text[:120]}")
sres = sres.json()
aid = sres["id"]
cq("post", f"/candidate/attempts/{aid}/answer", t, json={"q_id": sres["questions"][0]["q_id"], "selected_option_id": "a"})
r_a = cq("post", f"/candidate/attempts/{aid}/submit", t)
r_b = cq("post", f"/candidate/attempts/{aid}/submit", t)  # duplicate submit
ck("submit is idempotent (both 200, submitted)", r_a.status_code == 200 and r_b.status_code == 200
   and r_a.json().get("status") == "submitted" and r_b.json().get("status") == "submitted", f"{r_a.status_code}/{r_b.status_code}")
att = db.at_attempts.find_one({"_id": __import__("bson").ObjectId(aid)})
ck("no duplicate scoring on repeat submit", att.get("status") in ("submitted", "auto_submitted_time") and att.get("score") is not None, str(att.get("status")))
# answers immutable after finalize
late = cq("post", f"/candidate/attempts/{aid}/answer", t, json={"q_id": sres["questions"][0]["q_id"], "selected_option_id": "b"})
ck("answers frozen after submit (409)", late.status_code == 409, str(late.status_code))
# form is idempotent too
f2 = cq("post", "/candidate/form", t, json={"responses": {"full_name": "JR Cand"}})
ck("form submit idempotent", f2.status_code == 200 and f2.json().get("already_submitted") is True, str(f2.json()))

# ── results consolidated: job_role column + filter (after an attempt exists) ──
rc = a("get", f"/campaigns/{cid}/results-consolidated", params={"job_role": "QA"}).json()
ck("results-consolidated filters by job_role", any(r.get("job_role") == "QA Engineer" for r in rc["rows"]), str(len(rc["rows"])))
csv_exp = a("get", f"/campaigns/{cid}/export/consolidated.csv").text
ck("consolidated export has Job Role column", "Job Role" in csv_exp.splitlines()[0])

print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
