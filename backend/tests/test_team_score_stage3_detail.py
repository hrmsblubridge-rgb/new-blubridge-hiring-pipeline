# Team Score Stage 3 — employee detail popup data (read-only API checks)
import os
import requests
import pytest

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')
API = f"{BASE_URL}/api/team-score"


@pytest.fixture(scope="module")
def s():
    ses = requests.Session()
    r = ses.post(f"{BASE_URL}/api/login", json={"username": "Admin User", "password": "Admin User"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return ses


@pytest.fixture(scope="module")
def emps(s):
    r = s.get(f"{API}/employees")
    assert r.status_code == 200
    d = r.json()
    return d.get("employees", d if isinstance(d, list) else [])


# Detail endpoint shape + percentage maths for every employee
def test_detail_all_employees(s, emps):
    assert len(emps) >= 1
    for e in emps:
        d = s.get(f"{API}/employees/{e['id']}").json()
        assert "_id" not in d
        rec = [r for r in d["round_scores_detail"] if r["score"] is not None]
        for r in rec:
            assert r["percentage"] == round(r["score"] / r["max_score"] * 100, 1)
        assert d["analytics"]["recorded_rounds"] == len(rec)
        if not rec:
            assert d["analytics"]["avg_percentage"] is None
        print(e["name"], d["team"], [(r["round_name"], r["score"], r["max_score"]) for r in d["round_scores_detail"]],
              d["analytics"], d["team_comparison"]["team_avg_percentage"], "cf:", d["custom_fields"])


# Team average recomputation (recorded scores only)
def test_team_average(s, emps):
    by_team = {}
    for e in emps:
        d = s.get(f"{API}/employees/{e['id']}").json()
        by_team.setdefault(d.get("team"), []).append(d)
    for team, ds in by_team.items():
        avgs = [x["analytics"]["avg_percentage"] for x in ds if x["analytics"]["avg_percentage"] is not None]
        if not avgs:
            continue
        exp = round(sum(avgs) / len(avgs), 1)
        got = ds[0]["team_comparison"]["team_avg_percentage"]
        assert abs(exp - got) <= 0.2, f"{team}: expected {exp} got {got}"


# Score history for first employee (Adhitya Charan) R3 - ML
def test_history_first_employee(s, emps):
    first = next(e for e in emps if e["name"] == "Adhitya Charan")
    h = s.get(f"{API}/employees/{first['id']}/score-history").json()["history"]
    print(h)
    assert len(h) >= 2
    for x in h:
        assert x.get("reason") and x.get("editor") and x.get("at")


# Unknown employee returns 404
def test_detail_404(s):
    r = s.get(f"{API}/employees/000000000000000000000000")
    assert r.status_code == 404


# Unauthenticated access is blocked
def test_detail_unauth(emps):
    r = requests.get(f"{API}/employees/{emps[0]['id']}")
    assert r.status_code in (401, 403)
