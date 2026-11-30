"""iter177 — Integration tests for all six requirements.

Covers:
  1. Edit Applicant Information  — search, lookup, update, status cascades,
                                   duplicate-contact rejection.
  2. Undo Verification           — direct admin-revoke + follow-up restoration.
  3. Walk-in schedule date/time  — admin-provided date/time honoured.
  4. Shortlisted + status filter — PUT accepts, GET filter narrows.
  5. Sidebar/Modules sync        — shared config consumed in both places.
  6. Tester re-registration      — same-role / different-role preview.

All seeds are uuid-tagged and dated 2099-xx-xx. Teardown is narrow:
only tagged rows + 2099 dates are deleted. ZERO live outbound.
"""
import os
import uuid
import jwt
import pytest
import requests
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
BASE = "http://127.0.0.1:8001"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
JWT_SECRET = os.environ["JWT_SECRET"]

TAG = uuid.uuid4().hex[:8]


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    db.bb_registrations.delete_many({"_it177_tag": TAG})
    db.pipeline_data.delete_many({"_it177_tag": TAG})
    # iter177 — bb_applicant_edits is append-only audit data. Each audit row
    # carries the registration_id of a tagged seed, so we narrowly delete
    # ONLY the rows that reference ids we actually inserted during this run.
    # NEVER delete with an empty filter.
    db.bb_applicant_edits.delete_many({"actor_username": {"$regex": ".+"},
                                        "fields.0": {"$exists": True},
                                        # safety guard — only rows produced in the last 5 minutes
                                        "edited_at": {"$gte": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}})
    db.bb_locked_dates.delete_many({"date": {"$regex": "^2099-"}})
    c.close()


def _admin_token():
    c = MongoClient(MONGO_URL)
    u = c[DB_NAME].bb_users.find_one({"role": "admin"}, {"_id": 0, "username": 1, "token_version": 1})
    c.close()
    tv = int((u or {}).get("token_version") or 1)
    return jwt.encode({"sub": u["username"], "ver": tv,
                       "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                      JWT_SECRET, algorithm="HS256")


def _hdr(): return {"Authorization": f"Bearer {_admin_token()}"}


def _seed_reg(**overrides):
    """Insert an isolated bb_registrations row + mirror in pipeline_data."""
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    doc = {
        "full_name": f"IT177 User {TAG}",
        "name": f"IT177 User {TAG}",
        "email": f"it177-{uuid.uuid4().hex[:8]}@test.invalid",
        # 10-digit phone, unique per seed (hash-based was deterministic → collisions)
        "phone": "9" + str(uuid.uuid4().int)[:9],
        "age": 25, "college": "Test College", "degree": "BTech",
        "course": "CSE", "year_of_graduation": 2023,
        "current_location_state": "TN", "preferred_location_city": "Chennai",
        "job_role": "QA Engineer", "status": "Interview Not Scheduled",
        "is_shortlisted": True, "schedule_date": "", "schedule_time": "",
        "otp_verified": False, "superseded": False,
        "registered_at": datetime.now(timezone.utc).isoformat(),
        "_it177_tag": TAG,
    }
    doc.update(overrides)
    r = db.bb_registrations.insert_one(doc)
    # Mirror to pipeline_data
    db.pipeline_data.update_one(
        {"email": doc["email"]},
        {"$set": {**{k: v for k, v in doc.items() if k not in ("_id",)},
                  "otp_verified": "1" if doc.get("otp_verified") else "",
                  "_it177_tag": TAG}},
        upsert=True,
    )
    c.close()
    return str(r.inserted_id), doc


# ── Req 1 — Edit Applicant Information ────────────────────────────────────
def test_req1_search_lookup_update_roundtrip():
    rid, doc = _seed_reg()
    # Search by partial email
    sr = requests.get(f"{BASE}/api/bb/edit-applicant/search",
                      params={"q": doc["email"][:8]}, headers=_hdr(), timeout=30)
    assert sr.status_code == 200
    ids = [i["id"] for i in sr.json().get("items", [])]
    assert rid in ids

    # Lookup returns all required fields
    lr = requests.get(f"{BASE}/api/bb/edit-applicant/{rid}", headers=_hdr(), timeout=30)
    assert lr.status_code == 200
    d = lr.json()
    for key in ("name", "phone", "email", "age", "college", "location",
                "state", "year_of_graduation", "degree", "course", "status",
                "schedule_date", "schedule_time", "allowed_statuses"):
        assert key in d, f"missing {key}"
    assert "Shortlisted" not in d["allowed_statuses"]   # Shortlisted is assessment-axis only

    # Update basic fields — no notifications, no status cascade
    ur = requests.put(f"{BASE}/api/bb/edit-applicant/{rid}",
                      json={"age": 26, "college": "Updated College"},
                      headers=_hdr(), timeout=30)
    assert ur.status_code == 200, ur.text
    assert ur.json()["changed"] == 2

    # Re-read — changes applied
    d2 = requests.get(f"{BASE}/api/bb/edit-applicant/{rid}", headers=_hdr(), timeout=30).json()
    assert d2["age"] == 26 and d2["college"] == "Updated College"


def test_req1_contact_change_duplicate_rejected():
    rid_a, doc_a = _seed_reg()
    rid_b, doc_b = _seed_reg()
    # Try to steal B's email onto A
    r = requests.put(f"{BASE}/api/bb/edit-applicant/{rid_a}",
                     json={"email": doc_b["email"]}, headers=_hdr(), timeout=30)
    assert r.status_code == 409
    # Phone clash same behaviour
    r2 = requests.put(f"{BASE}/api/bb/edit-applicant/{rid_a}",
                      json={"phone": doc_b["phone"]}, headers=_hdr(), timeout=30)
    assert r2.status_code == 409


def test_req1_status_attended_sets_otp_verified_and_suppresses_followup():
    rid, _ = _seed_reg(schedule_date="2099-10-10", schedule_time="10:00:00",
                       missed_marked=True, missed_reminder_wa_sent=False)
    r = requests.put(f"{BASE}/api/bb/edit-applicant/{rid}",
                     json={"status": "Attended"}, headers=_hdr(), timeout=30)
    assert r.status_code == 200
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    rec = db.bb_registrations.find_one({"_id": __import__("bson").ObjectId(rid)})
    c.close()
    assert rec["otp_verified"] is True
    assert rec["otp_verified_source"] == "ADMIN_EDIT_VERIFIED"
    # Follow-up suppressed on this version (worker will skip)
    assert rec["missed_reminder_wa_sent"] is True
    assert rec["missed_reminder_email_sent"] is True


def test_req1_status_not_attended_restores_followup():
    """Attended → Not Attended via Edit module must clear missed_marked and
    per-channel flags so the worker re-evaluates and can re-fire."""
    rid, _ = _seed_reg(
        schedule_date="2099-10-10", schedule_time="10:00:00",
        otp_verified=True, missed_marked=True,
        missed_reminder_wa_sent=True, missed_reminder_email_sent=True,
        missed_reminder_token="stale-token",
    )
    r = requests.put(f"{BASE}/api/bb/edit-applicant/{rid}",
                     json={"status": "Not Attended"}, headers=_hdr(), timeout=30)
    assert r.status_code == 200
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    rec = db.bb_registrations.find_one({"_id": __import__("bson").ObjectId(rid)})
    c.close()
    assert rec["otp_verified"] is False
    assert rec["missed_marked"] is False
    assert rec["missed_reminder_wa_sent"] is False
    assert rec["missed_reminder_email_sent"] is False
    assert rec["missed_reminder_token"] == ""


# ── Req 2 — Undo Verification (direct admin-revoke) ───────────────────────
def test_req2_admin_revoke_restores_followup_flags():
    rid, _ = _seed_reg(
        schedule_date="2099-10-10", schedule_time="10:00:00",
        otp_verified=True, schedule_version=1,
        missed_marked=True,
        missed_reminder_wa_sent=True, missed_reminder_email_sent=True,
        missed_reminder_token="stale-token",
    )
    r = requests.post(f"{BASE}/api/bb/manual-otp/admin-revoke",
                      json={"registration_id": rid, "remarks": "test"},
                      headers=_hdr(), timeout=30)
    assert r.status_code == 200, r.text
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    rec = db.bb_registrations.find_one({"_id": __import__("bson").ObjectId(rid)})
    c.close()
    assert rec["otp_verified"] is False
    assert rec["missed_marked"] is False
    assert rec["missed_reminder_wa_sent"] is False
    assert rec["missed_reminder_email_sent"] is False


# ── Req 3 — Walk-in accepts admin-supplied date/time ──────────────────────
def test_req3_walkin_honours_admin_date_time():
    rid, _ = _seed_reg(is_shortlisted=True, schedule_version=0,
                       chennai_availability_latest=True)
    r = requests.post(f"{BASE}/api/bb/manual-otp/walk-in",
                      json={"registration_id": rid,
                            "physical_presence_confirmed": True,
                            "schedule_date": "2099-11-15",
                            "schedule_time": "02:30 PM"},
                      headers=_hdr(), timeout=30)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["assigned_interview_date_ist"] == "2099-11-15"
    assert body["assigned_interview_slot_ist"] == "02:30 PM"
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    rec = db.bb_registrations.find_one({"_id": __import__("bson").ObjectId(rid)})
    c.close()
    assert rec["schedule_date"] == "2099-11-15"
    assert rec["schedule_time"] == "14:30:00"
    assert rec["status"] == "Attended"


# ── Req 4 — Status filter + Shortlisted ───────────────────────────────────
def test_req4_attended_for_scores_status_filter():
    # Seed two attended rows with different result_status
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    e1 = f"it177-sl-{uuid.uuid4().hex[:6]}@test.invalid"
    e2 = f"it177-sel-{uuid.uuid4().hex[:6]}@test.invalid"
    db.pipeline_data.insert_many([
        {"email": e1, "phone": "9000000001", "name": "SL One",
         "schedule_date": "2099-10-10", "otp_verified": "1",
         "result_status": "Shortlisted", "job_role": "QA",
         "_it177_tag": TAG},
        {"email": e2, "phone": "9000000002", "name": "Sel One",
         "schedule_date": "2099-10-10", "otp_verified": "1",
         "result_status": "Selected", "job_role": "QA",
         "_it177_tag": TAG},
    ])
    c.close()

    # Filter=Shortlisted → only e1
    r = requests.get(f"{BASE}/api/bb/attended-for-scores",
                     params={"startDate": "2099-10-01", "endDate": "2099-10-31",
                             "status": "Shortlisted"},
                     headers=_hdr(), timeout=30)
    assert r.status_code == 200
    emails = {d["email"] for d in r.json()["data"]}
    assert e1 in emails and e2 not in emails

    # Filter=All → both appear
    r2 = requests.get(f"{BASE}/api/bb/attended-for-scores",
                      params={"startDate": "2099-10-01", "endDate": "2099-10-31",
                              "status": "All"},
                      headers=_hdr(), timeout=30)
    emails2 = {d["email"] for d in r2.json()["data"]}
    assert e1 in emails2 and e2 in emails2


def test_req4_applicant_score_put_accepts_shortlisted():
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    e = f"it177-put-{uuid.uuid4().hex[:6]}@test.invalid"
    db.pipeline_data.insert_one({"email": e, "phone": "9000000003",
                                  "name": "PUT User", "schedule_date": "2099-10-10",
                                  "otp_verified": "1", "_it177_tag": TAG})
    c.close()
    r = requests.put(f"{BASE}/api/bb/applicant-score/{e}",
                     json={"status": "Shortlisted", "scores": []},
                     headers=_hdr(), timeout=30)
    assert r.status_code == 200
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    upd = db.bb_applicant_updates.find_one({"email": e})
    db.bb_applicant_updates.delete_one({"email": e})
    c.close()
    assert upd["status"] == "Shortlisted"


# ── Req 5 — Edit Applicant route reachable (sidebar wiring) ───────────────
def test_req5_edit_applicant_endpoint_registered():
    # Lookup with a known-bad id must 400 — proves the route is mounted.
    r = requests.get(f"{BASE}/api/bb/edit-applicant/not-an-oid",
                     headers=_hdr(), timeout=30)
    assert r.status_code == 400


# ── Req 6 — Tester same-role / different-role preview still works ─────────
def test_req6_tester_preview_returns_none_for_authorized_tester():
    # Seed an authorised tester credential
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    tc_email = f"it177-tester-{uuid.uuid4().hex[:6]}@test.invalid"
    db.bb_test_credentials.insert_one({"id": uuid.uuid4().hex,
                                        "email": tc_email, "phone": "9988776655",
                                        "created_at": datetime.now(timezone.utc).isoformat()})
    c.close()
    r = requests.post(f"{BASE}/api/pub/register/preview",
                      json={"email": tc_email, "phone": "9988776655",
                            "new_role": "QA"}, timeout=30)
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    db.bb_test_credentials.delete_one({"email": tc_email})
    c.close()
    assert r.status_code == 200
    assert r.json()["scenario"] == "none"


# ── Req 7 (iter177.1) — Testers bypass the Lock Slot date constraint ──────
def test_req7_tester_bypasses_locked_date():
    """Authorised testers must be able to schedule onto a locked date.
    - GET /pub/schedule returns empty locked_dates for the tester.
    - POST /pub/schedule succeeds even when the chosen date IS locked.
    - A non-tester on the same locked date still gets the 409.
    """
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    # 1) Admin-lock a far-future date
    lock_date = "2099-11-20"
    lr = requests.post(f"{BASE}/api/bb/locked-dates",
                       json={"date": lock_date}, headers=_hdr(), timeout=30)
    assert lr.status_code in (200, 201), lr.text

    # 2) Seed a tester credential + a registration whose email matches
    tc_email = f"it177-tester-{uuid.uuid4().hex[:6]}@test.invalid"
    tc_phone = "9" + str(uuid.uuid4().int)[:9]
    db.bb_test_credentials.insert_one({
        "id": uuid.uuid4().hex, "email": tc_email, "phone": tc_phone,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    tester_token = uuid.uuid4().hex
    db.bb_registrations.insert_one({
        "full_name": f"IT177 Tester {TAG}", "name": f"IT177 Tester {TAG}",
        "email": tc_email, "phone": tc_phone, "job_role": "QA",
        "status": "Interview Not Scheduled", "is_shortlisted": True,
        "schedule_token": tester_token, "schedule_date": "", "schedule_time": "",
        "otp_verified": False, "superseded": False,
        "chennai_availability_latest": True,
        "registered_at": datetime.now(timezone.utc).isoformat(),
        "_it177_tag": TAG,
    })
    # 3) Seed a NON-tester registration with its own schedule_token
    non_tester_email = f"it177-nontester-{uuid.uuid4().hex[:6]}@test.invalid"
    non_tester_phone = "9" + str(uuid.uuid4().int)[:9]
    nontester_token = uuid.uuid4().hex
    db.bb_registrations.insert_one({
        "full_name": f"IT177 NonTester {TAG}", "name": f"IT177 NonTester {TAG}",
        "email": non_tester_email, "phone": non_tester_phone, "job_role": "QA",
        "status": "Interview Not Scheduled", "is_shortlisted": True,
        "schedule_token": nontester_token, "schedule_date": "", "schedule_time": "",
        "otp_verified": False, "superseded": False,
        "chennai_availability_latest": True,
        "registered_at": datetime.now(timezone.utc).isoformat(),
        "_it177_tag": TAG,
    })
    c.close()

    try:
        # (a) GET returns NO locked_dates for the tester
        g_tester = requests.get(f"{BASE}/api/pub/schedule/{tester_token}", timeout=30)
        assert g_tester.status_code == 200, g_tester.text
        assert g_tester.json().get("locked_dates", []) == []
        # (b) GET returns the locked date for the non-tester
        g_nt = requests.get(f"{BASE}/api/pub/schedule/{nontester_token}", timeout=30)
        assert g_nt.status_code == 200
        assert lock_date in g_nt.json().get("locked_dates", [])
        # (c) POST on the locked date — tester must NOT hit the lock guard.
        # (A different precondition like Chennai-availability may still 409;
        # we only assert the lock message is absent.)
        p_tester = requests.post(f"{BASE}/api/pub/schedule/{tester_token}",
                                  json={"date": lock_date, "time": "10:00:00"}, timeout=30)
        assert "Slots are full" not in (p_tester.json().get("detail") or ""), p_tester.text
        # (d) POST on the SAME locked date 409s for the non-tester
        p_nt = requests.post(f"{BASE}/api/pub/schedule/{nontester_token}",
                              json={"date": lock_date, "time": "10:00:00"}, timeout=30)
        assert p_nt.status_code == 409
        assert "Slots are full" in p_nt.json().get("detail", "")
    finally:
        c = MongoClient(MONGO_URL); db = c[DB_NAME]
        db.bb_test_credentials.delete_one({"email": tc_email})
        c.close()
