"""
iter176 — Lock Slot module. Admin-managed per-date booking lock.

Covers: CRUD + duplicate rejection + live scheduled count + candidate
scheduling guard (both GET /schedule/{token} and POST /schedule/{token}).
All seeds uuid-tagged; teardown narrow.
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
    db.bb_locked_dates.delete_many({"_it176_tag": TAG})
    db.bb_locked_dates.delete_many({"date": {"$regex": f"^20(99|88)-"}})
    db.bb_registrations.delete_many({"_it176_tag": TAG})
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


def _create(date):
    r = requests.post(f"{BASE}/api/bb/locked-dates", json={"date": date},
                      headers=_hdr(), timeout=30)
    if r.status_code == 200:
        c = MongoClient(MONGO_URL)
        c[DB_NAME].bb_locked_dates.update_one({"date": date}, {"$set": {"_it176_tag": TAG}})
        c.close()
    return r


def test_crud_lifecycle():
    date = "2099-11-30"
    r = _create(date); assert r.status_code == 200, r.text
    lid = r.json()["id"]
    assert r.json()["is_locked"] is True
    # duplicate must 409
    assert _create(date).status_code == 409
    # list returns it
    r = requests.get(f"{BASE}/api/bb/locked-dates", headers=_hdr(), timeout=30)
    assert r.status_code == 200
    ids = [x["id"] for x in r.json()["locked_dates"]]
    assert lid in ids
    # unlock
    r = requests.put(f"{BASE}/api/bb/locked-dates/{lid}", json={"is_locked": False},
                     headers=_hdr(), timeout=30)
    assert r.status_code == 200
    # delete
    r = requests.delete(f"{BASE}/api/bb/locked-dates/{lid}", headers=_hdr(), timeout=30)
    assert r.status_code == 200


def test_scheduled_count_lives():
    date = "2099-11-29"
    # seed 2 live bookings, 1 superseded, 1 cancelled-by-role-switch
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    for i, extra in enumerate([{}, {}, {"superseded": True}, {"status": "CANCELLED_BY_ROLE_SWITCH"}]):
        db.bb_registrations.insert_one({
            "email": f"it176_{TAG}_{i}@example.test", "phone": f"900000{i:04d}",
            "schedule_date": date, "schedule_time": "10:00",
            "job_role": "AI & ML Engineer", "is_shortlisted": True,
            "_it176_tag": TAG,
            **extra,
        })
    c.close()
    _create(date)
    r = requests.get(f"{BASE}/api/bb/locked-dates", headers=_hdr(), timeout=30)
    entry = next(x for x in r.json()["locked_dates"] if x["date"] == date)
    assert entry["scheduled_count"] == 2, entry


def test_candidate_post_schedule_blocked_on_locked_date():
    date = "2099-12-01"
    _create(date)
    # seed a candidate row to generate a valid schedule_token
    # iter177.1 — use a non-tester email so the lock guard DOES apply.
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    tok = f"it176tok_{TAG}"
    db.bb_registrations.insert_one({
        "email": f"it176-nontester-{TAG}@example.test",
        "phone": f"910000{int(TAG[:4], 16) % 10000:04d}",
        "schedule_token": tok, "is_shortlisted": True,
        "chennai_availability_latest": True,
        "job_role": "AI & ML Engineer",
        "full_name": "Rishi",
        "_it176_tag": TAG,
    })
    c.close()
    r = requests.post(f"{BASE}/api/pub/schedule/{tok}",
                      json={"date": date, "time": "11:00"}, timeout=30)
    assert r.status_code == 409, r.text
    assert "slots are full" in r.text.lower()


def test_candidate_get_schedule_exposes_locked_dates():
    date = "2099-12-02"
    _create(date)
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    tok = f"it176tok2_{TAG}"
    db.bb_registrations.insert_one({
        "email": f"it176-nontester2-{TAG}@example.test",
        "phone": f"920000{int(TAG[:4], 16) % 10000:04d}",
        "schedule_token": tok, "is_shortlisted": True,
        "chennai_availability_latest": True,
        "job_role": "AI & ML Engineer", "full_name": "Rishi",
        "_it176_tag": TAG,
    })
    c.close()
    r = requests.get(f"{BASE}/api/pub/schedule/{tok}", timeout=30)
    assert r.status_code == 200
    assert date in (r.json().get("locked_dates") or [])


def test_unlocked_date_entry_does_not_block():
    date = "2099-12-03"
    cr = _create(date)
    lid = cr.json()["id"]
    # unlock it
    requests.put(f"{BASE}/api/bb/locked-dates/{lid}", json={"is_locked": False},
                 headers=_hdr(), timeout=30)
    # candidate must be allowed to proceed (POST will fail on other validation
    # but NOT with the "Slots are full" message)
    c = MongoClient(MONGO_URL); db = c[DB_NAME]
    tok = f"it176tok3_{TAG}"
    db.bb_registrations.insert_one({
        "email": f"it176-nontester3-{TAG}@example.test",
        "phone": f"930000{int(TAG[:4], 16) % 10000:04d}",
        "schedule_token": tok, "is_shortlisted": True,
        "chennai_availability_latest": True,
        "job_role": "AI & ML Engineer", "full_name": "Rishi", "_it176_tag": TAG,
    })
    c.close()
    r = requests.post(f"{BASE}/api/pub/schedule/{tok}",
                      json={"date": date, "time": "11:00"}, timeout=30)
    assert "slots are full" not in r.text.lower(), r.text


def test_unauthorized_cannot_access():
    r = requests.get(f"{BASE}/api/bb/locked-dates", timeout=30)
    assert r.status_code in (401, 403)
    r = requests.post(f"{BASE}/api/bb/locked-dates", json={"date": "2099-12-05"}, timeout=30)
    assert r.status_code in (401, 403)
