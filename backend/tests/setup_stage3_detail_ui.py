# Setup TEST_ data for Stage 3 detail popup UI edge cases (real 0, empty, historical field). Use "cleanup" arg to remove.
import os, sys, json, requests
B = os.environ['REACT_APP_BACKEND_URL'].rstrip('/')
A = B + '/api/team-score'
s = requests.Session()
assert s.post(B + '/api/login', json={'username': 'Admin User', 'password': 'Admin User'}).status_code == 200
STATE = '/tmp/stage3_state.json'
if len(sys.argv) > 1 and sys.argv[1] == 'cleanup':
    st = json.load(open(STATE))
    for eid in st['emps']:
        print('del', eid, s.delete(f"{A}/employees/{eid}").status_code)
    print('field to remove from mongo:', st['field'])
    sys.exit(0)
rounds = s.get(A + '/rounds').json()
rounds = rounds.get('rounds', rounds)
r1 = [r for r in rounds if r['round_name'].startswith('R1')][0]['id']
f = s.post(A + '/fields', json={'label': 'TEST_HistField', 'type': 'text'}).json()
print('field', f)
fid = f['field_id']
e1 = s.post(A + '/employees', json={'name': 'TEST_Zero Emp', 'team': 'TEST_Team', 'email': 'test_zero@example.test',
                                    'scores': [{'round_id': r1, 'score': 0}], 'custom_fields': {fid: 'old value'}}).json()
e2 = s.post(A + '/employees', json={'name': 'TEST_Empty Emp', 'team': 'TEST_Team', 'email': 'test_empty@example.test'}).json()
print(s.post(f"{A}/fields/{fid}/status", json={'status': 'archived'}).json())
json.dump({'emps': [e1['id'], e2['id']], 'field': fid, 'r1': r1}, open(STATE, 'w'))
print(json.load(open(STATE)))
print(s.get(f"{A}/employees/{e1['id']}").json()['round_scores_detail'][0])
