# Setup fixtures (via public URL) for iteration_72 retest of Stage-1 fixes: 2 published rounds, 2 campaigns, 1 candidate.
import os, time, json, requests
B = open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0].rstrip('/')
s = requests.Session()
r = s.post(B + "/api/login", json={"username": "Admin User", "password": "Admin User"}); assert r.status_code == 200, r.text
tok = r.json().get("access_token") or r.json().get("token")
if tok: s.headers["Authorization"] = f"Bearer {tok}"
def a(m, p, **k):
    x = s.request(m, B + "/api/assess/admin" + p, **k); assert x.status_code == 200, (p, x.status_code, x.text); return x.json()
st = int(time.time())
r1 = a("post", "/rounds", json={"name": f"TEST_R1_{st}", "duration_minutes": 10, "max_questions": 2,
       "category_quotas": [{"category": "Apt", "count": 2}], "shortlist_threshold": 1, "has_next_round": True,
       "form_fields": [{"key": "full_name", "label": "Full Name", "type": "text", "required": True, "order": 1}],
       "shortlist_message": "R1 passed - qualified for next round", "thank_you_message": "TEST_THANKS_R1"})["id"]
for i in range(2):
    a("post", "/questions", json={"round_id": r1, "text": f"TEST q{i} pick A", "type": "mcq", "category": "Apt",
      "options": [{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], "correct_option_id": "a"})
r2 = a("post", "/rounds", json={"name": f"TEST_R2_{st}", "duration_minutes": 10, "max_questions": 1,
       "category_quotas": [{"category": "T", "count": 1}], "shortlist_threshold": 1,
       "shortlist_message": "Congratulations! You have qualified for the next round.",
       "thank_you_message": "TEST_THANKS_FINAL all done", "final_label": "Finish"})["id"]
a("post", "/questions", json={"round_id": r2, "text": "Type OK", "type": "exact_text", "category": "T", "correct_answer": "OK"})
a("post", f"/rounds/{r1}/publish"); a("post", f"/rounds/{r2}/publish")
cA = a("post", "/campaigns", json={"name": f"TEST_CampA_{st}", "login_method": "password", "round_ids": [r1, r2]})["id"]
cB = a("post", "/campaigns", json={"name": f"TEST_CampB_{st}", "login_method": "password", "round_ids": [r1]})["id"]
for c in (cA, cB): a("post", f"/campaigns/{c}/status", json={"status": "published"})
cand = a("post", f"/campaigns/{cA}/candidates", json={"name": "TEST_Cand", "email": f"test_cand{st}@example.com"})
out = dict(B=B, r1=r1, r2=r2, cA=cA, cB=cB, email=f"test_cand{st}@example.com", pw=cand["temp_password"], st=st)
json.dump(out, open('/tmp/at72.json', 'w')); print(out)
camps = a("get", "/campaigns")["campaigns"]; print([ (c["id"], c["name"]) for c in camps][:8])
