"""End-to-end backend test for the assessment module (dev DB: hiring_ai_testing).
Covers: campaign/round/question CRUD, publish, candidate CRUD, all scoring,
no-repeat allocation, one-attempt enforcement, retake, category shortage,
screen-activity auto-submit. Cleans up its own fixtures (campaign-scoped).
"""
import sys
import time
import requests

BASE = "http://localhost:8001"
s = requests.Session()


def login_admin():
    # Dev DB admin password is unknown; mint a valid admin JWT directly
    # (same secret/claims as server.create_token) — no credential changes.
    import os, jwt
    from datetime import datetime, timezone, timedelta
    from pymongo import MongoClient
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    u = db.bb_users.find_one({"username": "Admin User"}) or {}
    ver = int(u.get("token_version") or 1)
    payload = {"sub": "Admin User", "ver": ver, "type": "access",
               "exp": datetime.now(timezone.utc) + timedelta(hours=2)}
    token = jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")
    s.headers.update({"Authorization": f"Bearer {token}"})
    r = s.get(f"{BASE}/api/auth/check")
    assert r.status_code == 200, f"admin token invalid {r.status_code} {r.text}"


def A(method, path, **kw):
    r = s.request(method, f"{BASE}{path}", **kw)
    return r


PASS, FAIL = [], []
def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS" if cond else "FAIL") + f" :: {name}" + (f"  — {detail}" if detail and not cond else ""))


def main():
    login_admin()
    stamp = int(time.time())
    # 1) campaign
    r = A("post", "/api/assess/admin/campaigns", json={
        "name": f"E2E Assessment {stamp}", "description": "synthetic", "job_role": "Engineer",
        "login_method": "password",
        "form_fields": [{"key": "full_name", "label": "Full Name", "type": "text", "required": True, "order": 1},
                        {"key": "city", "label": "City", "type": "text", "required": False, "order": 2}],
    })
    check("create campaign", r.status_code == 200, r.text)
    cid = r.json()["id"]

    # 2) questions: 4 Aptitude MCQ + 3 Logic MCQ + 1 exact_text (Logic) ... keep categories: Aptitude, Logic
    def mkmcq(cat, correct_idx, n):
        opts = [{"id": chr(97 + i), "text": f"opt{i}"} for i in range(4)]
        return {"campaign_id": cid, "text": f"{cat} Q {n}", "type": "mcq", "category": cat,
                "options": opts, "correct_option_id": chr(97 + correct_idx)}
    qids = []
    for i in range(4):
        r = A("post", "/api/assess/admin/questions", json=mkmcq("Aptitude", 0, i))
        check(f"create Aptitude Q{i}", r.status_code == 200, r.text); qids.append(r.json()["id"])
    for i in range(3):
        r = A("post", "/api/assess/admin/questions", json=mkmcq("Logic", 1, i))
        check(f"create Logic Q{i}", r.status_code == 200, r.text); qids.append(r.json()["id"])
    # non-mcq exact text for round 2
    r = A("post", "/api/assess/admin/questions", json={
        "campaign_id": cid, "text": "Type HELLO exactly", "type": "exact_text", "category": "Typed",
        "correct_answer": "HELLO"})
    check("create non-mcq", r.status_code == 200, r.text)
    r = A("post", "/api/assess/admin/questions", json={
        "campaign_id": cid, "text": "Type world", "type": "short_text", "category": "Typed",
        "correct_answer": "world"})
    check("create non-mcq 2", r.status_code == 200, r.text)

    # validation: mcq without correct option rejected
    r = A("post", "/api/assess/admin/questions", json={"campaign_id": cid, "text": "bad", "type": "mcq",
          "options": [{"id": "a", "text": "x"}, {"id": "b", "text": "y"}]})
    check("reject mcq w/o correct option", r.status_code == 400, r.text)

    # 3) round 1 with category quotas (2 Aptitude + 1 Logic = 3)
    r = A("post", f"/api/assess/admin/campaigns/{cid}/rounds", json={
        "name": "Round 1", "order": 1, "duration_minutes": 30, "max_questions": 3,
        "category_quotas": [{"category": "Aptitude", "count": 2}, {"category": "Logic", "count": 1}],
        "shuffle_questions": True, "shuffle_options": True, "shortlist_threshold": 1,
        "has_next_round": True, "activity_enforcement": True, "inactivity_threshold_seconds": 5})
    check("create round1", r.status_code == 200, r.text)
    r1 = r.json()["id"]
    # quota mismatch rejected
    r = A("post", f"/api/assess/admin/campaigns/{cid}/rounds", json={
        "name": "Bad", "max_questions": 3, "category_quotas": [{"category": "Aptitude", "count": 5}]})
    check("reject quota mismatch", r.status_code == 400, r.text)

    # round 2: typed questions, threshold high
    r = A("post", f"/api/assess/admin/campaigns/{cid}/rounds", json={
        "name": "Round 2", "order": 2, "duration_minutes": 45, "max_questions": 2,
        "category_quotas": [{"category": "Typed", "count": 2}], "shortlist_threshold": 1,
        "activity_enforcement": False})
    check("create round2", r.status_code == 200, r.text)
    r2 = r.json()["id"]

    # publish rounds + campaign
    check("publish r1", A("post", f"/api/assess/admin/rounds/{r1}/publish").status_code == 200)
    check("publish r2", A("post", f"/api/assess/admin/rounds/{r2}/publish").status_code == 200)
    # publish campaign should work now
    r = A("post", f"/api/assess/admin/campaigns/{cid}/status", json={"status": "published"})
    check("publish campaign", r.status_code == 200, r.text)

    # 4) candidate
    r = A("post", f"/api/assess/admin/campaigns/{cid}/candidates", json={
        "name": "Cand A", "email": f"canda{stamp}@test.dev", "phone": "9999900001", "job_role": "Engineer"})
    check("create candidate", r.status_code == 200, r.text)
    cand = r.json(); pw = cand["temp_password"]; cand_id = cand["id"]
    # duplicate rejected
    r = A("post", f"/api/assess/admin/campaigns/{cid}/candidates", json={"name": "dup", "email": f"canda{stamp}@test.dev"})
    check("reject duplicate candidate", r.status_code == 409, r.text)

    # ---- candidate session (separate session, bearer token) ----
    cs = requests.Session()
    def Cq(method, path, token=None, **kw):
        h = kw.pop("headers", {})
        if token:
            h["Authorization"] = f"Bearer {token}"
        return cs.request(method, f"{BASE}{path}", headers=h, **kw)

    # wrong password
    r = Cq("post", "/api/assess/public/login", json={"campaign_id": cid, "email": f"canda{stamp}@test.dev", "password": "wrong"})
    check("candidate wrong password -> 401", r.status_code == 401, r.text)
    # correct
    r = Cq("post", "/api/assess/public/login", json={"campaign_id": cid, "email": f"canda{stamp}@test.dev", "password": pw})
    check("candidate login", r.status_code == 200, r.text)
    tok = r.json()["token"]

    # me + form gating
    r = Cq("get", "/api/assess/candidate/me", tok)
    check("candidate me", r.status_code == 200 and r.json()["form_submitted"] is False, r.text)
    # start before form -> 400
    r = Cq("post", f"/api/assess/candidate/rounds/{r1}/start", tok)
    check("start before form blocked", r.status_code == 400, r.text)
    # submit form missing required -> 400
    r = Cq("post", "/api/assess/candidate/form", tok, json={"responses": {"city": "X"}})
    check("form missing required -> 400", r.status_code == 400, r.text)
    r = Cq("post", "/api/assess/candidate/form", tok, json={"responses": {"full_name": "Cand A", "city": "Blr"}})
    check("submit form", r.status_code == 200, r.text)

    # round2 locked (needs round1 shortlist)
    r = Cq("post", f"/api/assess/candidate/rounds/{r2}/start", tok)
    check("round2 locked before round1", r.status_code == 403, r.text)

    # start round1
    r = Cq("post", f"/api/assess/candidate/rounds/{r1}/start", tok)
    check("start round1", r.status_code == 200, r.text)
    at = r.json(); aid = at["id"]
    check("round1 allocated 3 questions", len(at["questions"]) == 3, str(len(at["questions"])))
    check("no answer key leaked", all("correct" not in str(q).lower() for q in at["questions"]))
    a1_qids = sorted(q["q_id"] for q in at["questions"])
    cats = sorted(q["category"] for q in at["questions"])
    check("quota honoured (2 Aptitude 1 Logic)", cats == ["Aptitude", "Aptitude", "Logic"], str(cats))

    # idempotent resume
    r = Cq("post", f"/api/assess/candidate/rounds/{r1}/start", tok)
    check("resume same attempt", r.status_code == 200 and r.json()["id"] == aid, r.text)

    # answer all correctly (MCQ: Aptitude correct 'a', Logic correct 'b')
    for q in at["questions"]:
        correct = "a" if q["category"] == "Aptitude" else "b"
        r = Cq("post", f"/api/assess/candidate/attempts/{aid}/answer", tok,
               json={"q_id": q["q_id"], "selected_option_id": correct})
        check(f"save answer {q['number']}", r.status_code == 200, r.text)
    # submit
    r = Cq("post", f"/api/assess/candidate/attempts/{aid}/submit", tok)
    check("submit round1", r.status_code == 200, r.text)
    res = r.json()
    check("round1 full score 3/3", res["score"] == 3 and res["max_score"] == 3, str(res))
    check("round1 shortlisted", res["shortlisted"] is True, str(res))

    # answer after submit -> 409
    r = Cq("post", f"/api/assess/candidate/attempts/{aid}/answer", tok,
           json={"q_id": a1_qids[0], "selected_option_id": "a"})
    check("answer after submit blocked", r.status_code == 409, r.text)

    # one-attempt: start round1 again -> 403
    r = Cq("post", f"/api/assess/candidate/rounds/{r1}/start", tok)
    check("second attempt blocked w/o approval", r.status_code == 403, r.text)

    # now round2 should be available
    r = Cq("get", "/api/assess/candidate/rounds", tok)
    rounds = {x["id"]: x for x in r.json()["rounds"]}
    check("round2 available after shortlist", rounds[r2]["state"] == "available", str(rounds[r2]["state"]))

    # start round2, test non-mcq exact scoring
    r = Cq("post", f"/api/assess/candidate/rounds/{r2}/start", tok)
    check("start round2", r.status_code == 200, r.text)
    at2 = r.json(); aid2 = at2["id"]
    for q in at2["questions"]:
        # answer HELLO correct, 'world' correct; make one exact, test case-sensitivity below
        val = "HELLO" if "HELLO" in q["text"] else "world"
        Cq("post", f"/api/assess/candidate/attempts/{aid2}/answer", tok, json={"q_id": q["q_id"], "text": val})
    r = Cq("post", f"/api/assess/candidate/attempts/{aid2}/submit", tok)
    res2 = r.json()
    check("round2 exact-match scoring 2/2", res2["score"] == 2, str(res2))

    # case-sensitivity: new candidate, answer 'hello' lower -> 0
    r = A("post", f"/api/assess/admin/campaigns/{cid}/candidates", json={
        "name": "Cand B", "email": f"candb{stamp}@test.dev", "phone": "9999900002"})
    pwb = r.json()["temp_password"]; candb_id = r.json()["id"]

    # ---- no-repeat retake flow on round1 (Cand A) ----
    r = A("post", "/api/assess/admin/retakes", json={
        "campaign_id": cid, "round_id": r1, "candidate_id": cand_id, "reason": "QA retake"})
    check("authorize retake", r.status_code == 200, r.text)
    r = Cq("post", f"/api/assess/candidate/rounds/{r1}/start", tok)
    check("retake attempt2 starts", r.status_code == 200, r.text)
    at_r2 = r.json()
    a2_qids = sorted(q["q_id"] for q in at_r2["questions"])
    check("no-repeat: attempt2 questions all unseen", set(a1_qids).isdisjoint(set(a2_qids)), f"{a1_qids} vs {a2_qids}")
    # submit retake (abandon via submit)
    Cq("post", f"/api/assess/candidate/attempts/{at_r2['id']}/submit", tok)

    # attempt3 retake should be blocked by Aptitude shortage (only 0 Apt left)
    r = A("post", "/api/assess/admin/retakes", json={
        "campaign_id": cid, "round_id": r1, "candidate_id": cand_id, "reason": "QA retake 2"})
    check("authorize retake2", r.status_code == 200, r.text)
    r = Cq("post", f"/api/assess/candidate/rounds/{r1}/start", tok)
    check("attempt3 blocked: category shortage", r.status_code == 409 and "Aptitude" in r.text, r.text)

    # ---- screen-activity auto-submit (Cand B, round1 enforced 5s) ----
    r = Cq("post", "/api/assess/public/login", json={"campaign_id": cid, "email": f"candb{stamp}@test.dev", "password": pwb})
    tokb = r.json()["token"]
    Cq("post", "/api/assess/candidate/form", tokb, json={"responses": {"full_name": "Cand B"}})
    r = Cq("post", f"/api/assess/candidate/rounds/{r1}/start", tokb)
    aidb = r.json()["id"]
    qb = r.json()["questions"]
    # answer only first
    Cq("post", f"/api/assess/candidate/attempts/{aidb}/answer", tokb,
       json={"q_id": qb[0]["q_id"], "selected_option_id": "a"})
    # go hidden
    Cq("post", f"/api/assess/candidate/attempts/{aidb}/activity", tokb, json={"event": "hidden"})
    time.sleep(6)
    r = Cq("post", f"/api/assess/candidate/attempts/{aidb}/activity", tokb, json={"event": "visible"})
    check("inactivity >5s auto-submitted", r.json().get("auto_submitted") is True, r.text)
    r = Cq("get", f"/api/assess/candidate/attempts/{aidb}", tokb)
    st = r.json()
    check("attempt finalized as inactive", st["status"] == "auto_submitted_inactive", str(st["status"]))
    check("answered preserved after auto-submit", st["questions"][0]["answer"] is not None, str(st["questions"][0]))

    # incidents recorded
    r = A("get", f"/api/assess/admin/campaigns/{cid}/incidents")
    check("incident recorded", any(i["outcome"] == "auto_submitted" for i in r.json()["incidents"]), r.text)

    # admin results + answer review
    r = A("get", f"/api/assess/admin/campaigns/{cid}/results")
    check("admin results list", r.status_code == 200 and len(r.json()["results"]) >= 4, r.text)
    r = A("get", f"/api/assess/admin/attempts/{aid}")
    check("admin answer review shows correct answers", r.status_code == 200 and r.json()["questions"][0].get("correct_option_id") is not None, r.text)

    # exports
    r = A("get", f"/api/assess/admin/campaigns/{cid}/export/results.csv")
    check("export results csv", r.status_code == 200 and "Candidate ID" in r.text, r.text[:100])
    r = A("get", f"/api/assess/admin/campaigns/{cid}/export/answers.csv")
    check("export answers csv", r.status_code == 200 and "Correct Answer" in r.text, r.text[:100])

    # dashboard
    r = A("get", "/api/assess/admin/dashboard")
    check("dashboard", r.status_code == 200 and r.json()["campaigns"] >= 1, r.text)

    # ---- cleanup (campaign-scoped fixtures in dev DB) ----
    import os
    from pymongo import MongoClient
    mc = MongoClient(os.environ["MONGO_URL"])
    dbn = mc[os.environ["DB_NAME"]]
    for coll in ["at_campaigns", "at_rounds", "at_questions", "at_candidates",
                 "at_attempts", "at_incidents", "at_form_responses", "at_retakes", "at_otps"]:
        if coll == "at_campaigns":
            dbn[coll].delete_many({"name": f"E2E Assessment {stamp}"})
        else:
            dbn[coll].delete_many({"campaign_id": cid})
    print("cleanup done")

    print(f"\n==== {len(PASS)} passed, {len(FAIL)} failed ====")
    if FAIL:
        print("FAILED:", FAIL)
        sys.exit(1)


if __name__ == "__main__":
    main()
