# Changelog

## 2026-12-02 — Online Test & Assessment Module (NEW, dev-only)

Added a fully isolated online assessment system (feature flag `ASSESSMENTS_ENABLED`,
dev DB `hiring_ai_testing`). Zero contact with existing hiring collections — all data
lives in new `at_*` collections. **No screen/camera recording** (screen-activity
monitoring only). Not deployed to production (awaiting user approval).

### Backend (`/app/backend/assessments/`)
- `common.py` — candidate JWT, password/OTP(mocked), rate limiting, exact-match scoring
  (1 mark/question, MCQ option match / non-MCQ case-sensitive exact match), no-repeat
  question allocation with category quotas, CAS-first race-safe finalization, lazy timer
  expiry + 10s background sweeper (timer expiry + screen-inactivity), indexes.
- `admin.py` — `/api/assess/admin/*`: campaigns (CRUD, publish/pause/close), rounds
  (CRUD, publish, category quotas, circular-chain guard), question bank (CRUD, duplicate,
  bulk import, inline image data-URLs), candidates (single/bulk, unique password reissue),
  form builder (via campaign), results + per-question review, incidents, retake
  authorization, dashboard, CSV exports (results + answers, formula-injection safe).
- `candidate.py` — `/api/assess/public/*` (campaign info, 3 login methods: email+password,
  email+phone, email+OTP mocked) and `/api/assess/candidate/*` (me, form, rounds eligibility,
  start/resume attempt, autosave, screen-activity reporting, submit, round result/progression).
- Wired in `server.py`; startup registers indexes + sweeper.

### Frontend
- `pages/assessments/AssessmentsHub.js` (`/assessments`) — dashboard + campaign list + create.
- `pages/assessments/CampaignDetail.js` (`/assessments/:id`) — 7 tabs: Rounds, Question Bank,
  Candidates, Form Builder, Results (+review modal, CSV), Activity Incidents, Attempt Management.
- `pages/assessments/CandidateTest.js` (public `/assessment/:id`) — login → form → instructions
  (5s screen-activity warning) → one-question-at-a-time test (server-authoritative timer, autosave,
  visibility/focus auto-submit) → result → continue to next round.
- `config/modules.js` — "Online Assessments" module added (sidebar + Home).

### Rules enforced
- One attempt per round; admin-authorized retakes use only unseen questions, respect quotas.
- Timer cannot pause/reset; refresh resumes same attempt with original deadline.
- Screen-activity default 5s, per-round configurable, auto-submit preserving saved + unanswered.
- Campaign config frozen per-attempt (question snapshot) so admin edits don't alter running attempts.

### Verification
- Backend: `tests/test_assessments_e2e.py` (56/56), `tests/test_assessments_noform.py` (5/5).
- Frontend E2E (testing agent): iteration_69 (full flows) + iteration_70 (fixes) — all pass, 0 open bugs.
- Fixed during QA: no-form campaigns startable; scoring race (CAS-first finalize); locked vs
  needs-form ordering; retake allocate-before-consume; StrictMode double-bootstrap; text-answer
  flush before submit.

### Notes
- Preview DB switched to `hiring_ai_testing` per user choice (existing screens now show test data;
  can be switched back on request). Dev admin password in that DB set to `Admin User`/`Admin User`.
- Demo campaign seeded: `/assessment/6b0ffc9bf3bf4544bd5bb2b1` (candidate demo.candidate@test.dev).

---

## 2026-12-08 — Team Score: Per-Round Attendance Date (dev only, iter182)
- Added optional per-round "Require Attendance Date". When ON, recording a score
  (incl. 0) requires a valid attendance date; blank score needs none; historical
  scores keep their original version/date. Toggling the setting versions the round.
- Main table shows the Date column immediately before the Score column for
  date-required rounds; CSV/XLSX export+import use the same date-before-score
  layout; detail popup and comparison surface the date. No Total Score anywhere.
- Fixed a global `.app-shell .text-white` remap that made solid-coloured buttons
  (Compare Selected/Add Employee/Add Round) unreadable.
- Tests: backend regression 6/6; curl E2E (validation, zero-vs-NA, CSV+XLSX
  round-trip, versioning) OK; frontend E2E iter87 A–E + iter89 contrast 100%.
- Full detail: memory/CHANGELOG_teamscore_iter182.md. DB hiring_ai_testing only;
  production hr_analytics untouched; no deployment.
