# Online Assessments — Combined Correction (2026-12-03, development only)

Enhancement to the existing module — NOT a rebuild. Dev DB `hiring_ai_testing` only.
No production writes/deploy, no live email/OTP/SMS/WhatsApp/AI calls, no Cloudflare R2,
no screen/camera recording. All prior assessment behaviour, history and backups preserved.

## Backend (`backend/assessments/`)
- `common.py`
  - New collection `at_decisions` (+ indexes on participation_id+round_id+created_at, campaign_id+candidate_id).
  - Helpers: `latest_decision`, `automatic_decision`, `effective_decision` (manual override wins over automatic).
- `admin.py`
  - `DecisionIn` model; `POST /decisions` — records an immutable, audited shortlist/reject override per round of a participation. Mandatory reason; captures automatic_result + previous_effective + admin + timestamp; flags a progression conflict to the Review Queue when a later round was already attempted. Automatic scores never touched.
  - `GET /campaigns/{cid}/full-result?candidate_id&participation_number` — complete participation view: candidate+campaign info, every campaign round in order, every attempt (question-wise review with image/candidate/correct answer + 1/0, correct/incorrect/unanswered counts, timings, incidents, retake authorization), per-round automatic vs final decision, and full decision history. Snapshots returned as stored.
  - `_consolidated_rows` now overlays per-round `automatic_shortlisted` / `automatic_result` / `final_decision` / `overridden` / `decision_reason`, and computes `final_outcome` from the EFFECTIVE decision; adds row `has_override`.
  - `_filter_consolidated` shared by the view and all exports; `shortlisted` filter now matches final_decision; submission_reason compared to stored code; added in_progress/completed to attended filter.
  - Consolidated CSV/XLSX and `answers.csv` now respect the active filters (`_filtered_consolidated`). Export columns add Automatic Result / Final Decision / Admin Override / Decision Reason per round.
  - `create_authorization` `different_campaign`: resolves + requires the candidate's record in the TARGET campaign (400 if unassigned); stores the authorization against that target record. No auto-create, no auto-grant.
- `candidate.py`
  - `start_round` next-round eligibility and `candidate/rounds` listing use `C.effective_decision` (final decision governs progression). Manual reject blocks an unstarted next round; manual shortlist enables it (still gated by IST date + existing participation/retake rules). Started/completed later rounds are never auto-terminated.

## Frontend (`frontend/src/pages/assessments/AssessmentsHub.js`)
- `AddCandidate`: required Test Campaign dropdown inside the modal (`add-cand-campaign`), preselected to the picked campaign, posts the selected id.
- `CandidatesTab`: assigned-date range filters, Clear Filters, debounced search, stale-response guard, loading indicator.
- `Consolidated` (Results): filter toolbar (search, outcome, status, round, decision, submission-reason using stored codes, date range) + Clear Filters; filtered exports; Final Decision column + `Admin Decision` override badge; stale-response guard + loading indicator; `View Full Result` button.
- `FullResult` + `DecisionBox` + `AttemptBlock`: full participation view, per-round decision override (mandatory reason, confirm), decision history, and `Allow Another Test / Retake`.
- `AuthorizeModal`: Target Campaign selector for `different_campaign` (`authz-target-campaign`).

## Tests
- `backend/tests/test_assessments_combined.py` — 36/36 (add-candidate campaign id; automatic eligibility; override validation incl. empty-reason & unauthorized; reject↔shortlist override + next-round eligibility; automatic score unchanged; decision history + audit; full-result structure; consolidated automatic-vs-final + has_override; filters; filtered export; zero-score threshold at 0 and 1; auth guards).
- Regressions: acceptance 36/36, stage234 41/41, stage1 17/17, enhancement 36/36.
- Frontend E2E: iteration_77 (all 10 scenarios functional) + iteration_78 (4/4 fixes 100%).

## Zero-score shortlist finding
`shortlisted = score >= frozen shortlist_threshold`. With threshold 0, a 0-mark attempt legitimately satisfies 0>=0 and is shortlisted (configured behaviour). With threshold ≥ 1, a 0 score is correctly NOT shortlisted. No calculation defect; covered by regression tests.
