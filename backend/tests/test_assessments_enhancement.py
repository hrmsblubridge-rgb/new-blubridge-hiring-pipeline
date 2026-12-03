"""Enhancement acceptance test (dev DB). Login modes, candidate CRUD+import,
round image library, bulk question image_filename, filters, security log."""
import os, time, io, csv, base64, datetime, sys, requests, jwt
from bson import ObjectId
from pymongo import MongoClient

B = "http://localhost:8001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers["Authorization"] = f"Bearer {TOK}"
def a(m, p, **k): k.setdefault("timeout", 30); return s.request(m, B + "/api/assess/admin" + p, **k)
cs = requests.Session()
def pub(m, p, **k): k.setdefault("timeout", 30); return cs.request(m, B + "/api/assess" + p, **k)
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30)); TODAY = datetime.datetime.now(IST).strftime("%Y-%m-%d")
PASS, FAIL = [], []
def ck(n, c, det=""): (PASS if c else FAIL).append(n); print(("PASS " if c else "FAIL ") + n + ("" if c else f" :: {det}"))
st = int(time.time())
PNG = "data:image/png;base64," + base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c6360000002000154a24f3f0000000049454e44ae426082")).decode()

# round + campaign
rid = a("post", "/rounds", json={"name": f"ENH Round {st}", "duration_minutes": 15, "max_questions": 1,
    "category_quotas": [{"category": "G", "count": 1}], "shortlist_threshold": 0,
    "form_fields": [{"key": "full_name", "label": "Name", "type": "text", "required": True, "order": 1}]}).json()["id"]
a("post", "/questions", json={"round_id": rid, "text": "Q", "type": "exact_text", "category": "G", "correct_answer": "x"})
a("post", f"/rounds/{rid}/publish")
# campaign default = otp (to prove per-candidate override)
cid = a("post", "/campaigns", json={"name": f"ENH Camp {st}", "login_method": "otp", "round_ids": [rid]}).json()["id"]
a("post", f"/campaigns/{cid}/status", json={"status": "published"})

# ── login modes ──
cy = a("post", f"/campaigns/{cid}/candidates", json={"name": "Yes User", "email": f"y{st}@t.dev", "phone": "9876500001", "test_date": TODAY, "use_phone_as_password": True}).json()
ck("YES candidate has no temp password", "temp_password" not in cy, str(cy))
cn = a("post", f"/campaigns/{cid}/candidates", json={"name": "No User", "email": f"n{st}@t.dev", "phone": "9876500002", "test_date": TODAY, "use_phone_as_password": False, "password": "SecretPass123!"})
ck("NO candidate created with separate password", cn.status_code == 200, cn.text)
bad = a("post", f"/campaigns/{cid}/candidates", json={"name": "Bad", "email": f"bad{st}@t.dev", "phone": "9", "test_date": TODAY, "use_phone_as_password": False})
ck("NO without password rejected", bad.status_code == 400, bad.text)
# effective method resolution
ck("login-method YES -> phone", pub("post", "/public/login-method", json={"campaign_id": cid, "email": f"y{st}@t.dev"}).json()["method"] == "phone")
ck("login-method NO -> password", pub("post", "/public/login-method", json={"campaign_id": cid, "email": f"n{st}@t.dev"}).json()["method"] == "password")
ck("login-method unknown -> campaign default otp", pub("post", "/public/login-method", json={"campaign_id": cid, "email": "ghost@t.dev"}).json()["method"] == "otp")
# YES login with phone as password
ly = pub("post", "/public/login", json={"campaign_id": cid, "email": f"y{st}@t.dev", "phone": "9876500001"})
ck("YES login with registered phone works", ly.status_code == 200, ly.text)
ck("YES login wrong phone rejected (generic)", pub("post", "/public/login", json={"campaign_id": cid, "email": f"y{st}@t.dev", "phone": "0000000000"}).status_code == 401)
# NO login with separate password
ck("NO login correct password works", pub("post", "/public/login", json={"campaign_id": cid, "email": f"n{st}@t.dev", "password": "SecretPass123!"}).status_code == 200)
ck("NO login wrong password rejected", pub("post", "/public/login", json={"campaign_id": cid, "email": f"n{st}@t.dev", "password": "wrong"}).status_code == 401)
# candidate cannot bypass: YES candidate trying password login -> method is phone server-side -> rejected
ck("candidate cannot switch method (YES sending password fails)", pub("post", "/public/login", json={"campaign_id": cid, "email": f"y{st}@t.dev", "password": "anything"}).status_code == 401)
# security log written
time.sleep(0.5)
ck("failed logins logged (no secrets)", db.at_security_log.count_documents({"campaign_id": cid, "kind": "login_failed"}) >= 1 and db.at_security_log.find_one({"campaign_id": cid, "kind": "login_failed"}).get("email_hash") is not None)

# ── edit / archive / delete ──
ed = a("patch", f"/candidates/{cn.json()['id']}", json={"test_date": TODAY, "use_phone_as_password": True})
ck("edit candidate switch to YES", ed.status_code == 200 and ed.json()["use_phone_as_password"] is True, ed.text)
arch = a("post", f"/candidates/{cy['id']}/archive").json()
ck("archive preserves (no history here)", arch["archived"] is True)
ck("archived candidate cannot login", pub("post", "/public/login", json={"campaign_id": cid, "email": f"y{st}@t.dev", "phone": "9876500001"}).status_code == 401)
delu = a("delete", f"/candidates/{bad.json().get('id','x')}") if bad.status_code == 200 else None

# ── list filters / pagination ──
lst = a("get", f"/campaigns/{cid}/candidates", params={"q": "No User"}).json()
ck("candidate search filter", lst["total"] >= 1 and all("no user" in (c["name"] or "").lower() for c in lst["candidates"]))
lst2 = a("get", f"/campaigns/{cid}/candidates", params={"include_archived": "true"}).json()
ck("include_archived shows archived", any(c["archived"] for c in lst2["candidates"]))

# ── import validate + confirm (campaign match ID/name) ──
other = a("post", "/campaigns", json={"name": f"ENH Other {st}", "login_method": "password", "round_ids": [rid]}).json()["id"]
buf = io.StringIO(); w = csv.writer(buf); w.writerow(["name","email","phone","campaign_id","campaign_name","test_date","use_phone_as_password","password"])
w.writerow(["Imp One", f"imp1_{st}@t.dev", "9811100001", "", f"  enh camp {st}  ", TODAY, "YES", ""])   # name case-insensitive + whitespace
w.writerow(["Imp Two", f"imp2_{st}@t.dev", "9811100002", cid, "", TODAY, "NO", "Passw0rd!!"])          # by id
w.writerow(["Imp Bad", f"imp3_{st}@t.dev", "9811100003", "", "Nonexistent Campaign", TODAY, "YES", ""]) # unknown
w.writerow(["Imp Mism", f"imp4_{st}@t.dev", "9811100004", cid, f"ENH Other {st}", TODAY, "NO", "p"])    # id/name mismatch
w.writerow(["Imp NoPwd", f"imp5_{st}@t.dev", "9811100005", cid, "", TODAY, "NO", ""])                   # NO missing pwd
content = base64.b64encode(buf.getvalue().encode()).decode()
val = a("post", "/candidates/import/validate", json={"filename": "c.csv", "content_b64": content}).json()
ck("import validate: 2 valid", val["valid_count"] == 2, str(val))
ck("import validate: unknown campaign row error", any("not found" in e["error"].lower() for e in val["errors"]))
ck("import validate: id/name mismatch row error", any("do not match" in e["error"].lower() for e in val["errors"]))
ck("import validate: NO missing password row error", any("password" in e["error"].lower() for e in val["errors"]))
ck("import validate: real row numbers", all(isinstance(e["row"], int) and e["row"] >= 2 for e in val["errors"]))
ck("import validate: password masked (not plaintext)", all("Passw0rd" not in str(v) for v in val["valid"]))
conf = a("post", "/candidates/import/confirm", json={"filename": "c.csv", "content_b64": content}).json()
ck("import confirm creates 2", conf["created"] == 2, str(conf))

# ── samples ──
ck("candidate sample csv", a("get", "/candidates/sample.csv").status_code == 200)
ck("candidate sample xlsx", "spreadsheet" in a("get", "/candidates/sample.xlsx").headers.get("content-type",""))
ck("question sample csv has image_filename col", "image_filename" in a("get", "/questions/sample.csv").text.splitlines()[0])
ck("question sample xlsx", "spreadsheet" in a("get", "/questions/sample.xlsx").headers.get("content-type",""))

# ── round image library ──
up = a("post", "/questions/upload-image-file", json={"round_id": rid, "filename": "image-1.jpg", "data_url": PNG}).json()
ck("library image url uses slug path", up["image_url"].startswith("/api/assess/assets/rounds/"), str(up))
dup = a("post", "/questions/upload-image-file", json={"round_id": rid, "filename": "image-1.jpg", "data_url": PNG})
ck("duplicate filename rejected", dup.status_code == 409, dup.text)
a("post", "/questions/upload-image-file", json={"round_id": rid, "filename": "image-2.jpg", "data_url": PNG})
ck("list round images", len(a("get", f"/rounds/{rid}/images").json()["images"]) >= 2)
ck("serve image by slug", cs.get(B + up["image_url"], timeout=30).status_code == 200)

# ── bulk question import with image_filename (missing -> only that row) ──
qb = io.StringIO(); w = csv.writer(qb); w.writerow(["type","category","question","option1","option2","correct_option","correct_answer","image_filename"])
w.writerow(["MCQ","G",f"Img q A {st}","A","B","1","","image-2.jpg"])   # valid
w.writerow(["MCQ","G",f"Img q B {st}","A","B","2","","image-404.jpg"]) # missing image -> reject only this row
qcontent = base64.b64encode(qb.getvalue().encode()).decode()
bq = a("post", "/questions/bulk-upload-file", json={"round_id": rid, "filename": "q.csv", "content_b64": qcontent}).json()
ck("bulk q import: 1 created, 1 missing-image row rejected", bq["created"] == 1 and any("image-404.jpg" in e["error"] for e in bq["errors"]), str(bq))
qd = db.at_questions.find_one({"round_id": rid, "text": f"Img q A {st}"})
ck("imported question got slug image url", (qd or {}).get("image_url","").startswith("/api/assess/assets/rounds/"), str((qd or {}).get("image_url")))

# ── results filters ──
rc = a("get", f"/campaigns/{cid}/results-consolidated", params={"round_id": rid})
ck("results-consolidated accepts filters", rc.status_code == 200, rc.text[:120])

# ── direct API auth ──
yt = ly.json()["token"]
ck("candidate token blocked on admin API", s.get.__self__ and requests.get(B + f"/api/assess/admin/campaigns/{cid}/candidates", headers={"Authorization": f"Bearer {yt}"}, timeout=30).status_code in (401,403))

# cleanup
for c in (cid, other):
    for col in ["at_candidates","at_attempts","at_participations","at_authorizations","at_retakes","at_form_responses","at_review_queue","at_security_log","at_otps"]:
        db[col].delete_many({"campaign_id": c})
    db.at_campaigns.delete_many({"_id": ObjectId(c)})
db.at_questions.delete_many({"round_id": rid}); db.at_images.delete_many({"round_id": rid}); db.at_rounds.delete_many({"_id": ObjectId(rid)})
print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
sys.exit(1 if FAIL else 0)
