# Setup helper for iteration_70 UI verification: creates TEST_ no-form campaign and TEST_ form multi-round campaign
import os, time, json, requests
BASE = None
for l in open('/app/frontend/.env'):
    if l.startswith('REACT_APP_BACKEND_URL='):
        BASE = l.split('=', 1)[1].strip().rstrip('/')
s = requests.Session()
r = s.post(BASE + '/api/login', json={'username': 'Admin User', 'password': 'Admin User'})
tok = r.json().get('access_token') or r.json().get('token')
if tok:
    s.headers['Authorization'] = 'Bearer ' + tok
def p(path, **k):
    x = s.post(BASE + '/api/assess/admin' + path, **k); assert x.status_code < 300, (path, x.status_code, x.text); return x.json()
st = int(time.time())
out = {}
# A: no-form campaign, 1 round, 2 MCQ + 1 text (exact)
c = p('/campaigns', json={'name': f'TEST_NoForm_{st}', 'login_method': 'password'})
cid = c['id']
for i in range(2):
    p('/questions', json={'campaign_id': cid, 'text': f'TEST MCQ {i}: pick A', 'type': 'mcq', 'category': 'G',
                          'options': [{'id': 'a', 'text': 'A'}, {'id': 'b', 'text': 'B'}], 'correct_option_id': 'a'})
p('/questions', json={'campaign_id': cid, 'text': 'TEST text: type hello', 'type': 'text', 'category': 'G', 'correct_answer': 'hello'})
r1 = p(f'/campaigns/{cid}/rounds', json={'name': 'R1', 'order': 1, 'duration_minutes': 10, 'max_questions': 3, 'shortlist_threshold': 1})
p(f"/rounds/{r1['id']}/publish")
p(f'/campaigns/{cid}/status', json={'status': 'published'})
cand = p(f'/campaigns/{cid}/candidates', json={'name': 'TEST_NF Cand', 'email': f'test_nf{st}@example.com'})
out['noform'] = {'cid': cid, 'rid': r1['id'], 'email': f'test_nf{st}@example.com', 'pw': cand['temp_password']}
# B: form campaign with 2 rounds
c2 = p('/campaigns', json={'name': f'TEST_Form_{st}', 'login_method': 'password',
                           'form_fields': [{'key': 'city', 'label': 'City', 'type': 'text', 'required': True}]})
cid2 = c2['id']
for i in range(3):
    p('/questions', json={'campaign_id': cid2, 'text': f'F MCQ {i}', 'type': 'mcq', 'category': 'G',
                          'options': [{'id': 'a', 'text': 'A'}, {'id': 'b', 'text': 'B'}], 'correct_option_id': 'a'})
a1 = p(f'/campaigns/{cid2}/rounds', json={'name': 'FR1', 'order': 1, 'duration_minutes': 10, 'max_questions': 2, 'shortlist_threshold': 1})
a2 = p(f'/campaigns/{cid2}/rounds', json={'name': 'FR2', 'order': 2, 'duration_minutes': 10, 'max_questions': 1, 'shortlist_threshold': 1})
p(f"/rounds/{a1['id']}/publish"); p(f"/rounds/{a2['id']}/publish")
p(f'/campaigns/{cid2}/status', json={'status': 'published'})
cand2 = p(f'/campaigns/{cid2}/candidates', json={'name': 'TEST_F Cand', 'email': f'test_f{st}@example.com'})
out['form'] = {'cid': cid2, 'r1': a1['id'], 'r2': a2['id'], 'email': f'test_f{st}@example.com', 'pw': cand2['temp_password']}
print(json.dumps(out))
json.dump(out, open('/tmp/iter70.json', 'w'))
