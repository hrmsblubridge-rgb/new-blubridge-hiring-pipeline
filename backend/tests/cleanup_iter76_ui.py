"""Cleanup for iteration_76 UI test data (deletes only records created by that run, by id)."""
import os, datetime, requests, jwt
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv('/app/backend/.env')
B = open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0].rstrip('/')
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
u = db.bb_users.find_one({"username": "Admin User"}) or {}
TOK = jwt.encode({"sub": "Admin User", "ver": int(u.get("token_version") or 1), "type": "access",
                  "exp": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
s = requests.Session(); s.headers["Authorization"] = f"Bearer {TOK}"
CAMP = "6b117e0dd61e8b7faf997b7d"
emails = ["test_ui_yesphone_1203@t.dev", "test_bulk_yes_1203@t.dev", "test_bulk_no_1203@t.dev"]
for c in db.at_candidates.find({"campaign_id": CAMP, "email": {"$in": emails}}, {"_id": 1, "email": 1}):
    r = s.delete(f"{B}/api/assess/admin/candidates/{c['_id']}")
    print("cand", c["email"], r.status_code, r.text[:100])
for q in db.at_questions.find({"round_id": "6b117e0bd61e8b7faf997b78", "text": "TEST_UI image question 1203"}, {"_id": 1}):
    r = s.delete(f"{B}/api/assess/admin/questions/{q['_id']}")
    print("question", q["_id"], r.status_code, r.text[:100])
