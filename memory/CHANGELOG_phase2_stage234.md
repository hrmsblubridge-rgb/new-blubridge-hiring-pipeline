## 2026-12-02 — Phase 2 Stages 2, 3 & 4 (Online Assessments)

Dev-only (DB `hiring_ai_testing`, `ASSESSMENTS_ENABLED=true`). No production writes,
no real email/OTP/SMS/AI calls, no screen/camera recording, no new admin accounts.
Stage-1 migration/backup (`at_*_bak_20261202_131027`) and all history preserved.

### New data model
- `at_participations` — one per candidate run through a campaign: `participation_number`,
  `test_date` (IST YYYY-MM-DD), `status` (in_progress/completed), `started_at`,
  authorization linkage. Counted when Round 1 actually starts.
- `at_authorizations` — explicit audited admin grants: `repeat_same_campaign`,
  `different_campaign` (round retakes use `at_retakes`, now with optional `test_date`).
- `at_review_queue` — operational queue (inactivity/time auto-submit, question shortage, errors).
- `at_images` — persistent MongoDB-backed question images (binary), served at `/api/assess/image/{id}`.
- `at_attempts` — gained `participation_id` + `participation_number`; unique index now
  `(campaign_id, round_id, candidate_id, participation_number, attempt_number)` (`attempt_unique_v2`).
- Migration `assessments/migrate_stage2.py` (idempotent, reversible): backfilled every existing
  attempt to participation #1. Verified: 1 participation created, 2 attempts linked, 0 unlinked.

### Stage 2 — eligibility, IST dates, participations
- Candidate-specific **assigned test date (IST)**. A round may only START on that date
  (before → blocked, after → blocked); a round started before midnight finishes under its
  original timer; waiting between rounds within the date is allowed. Enforced in the backend.
- **One participation per candidate by default** (across campaigns, keyed by email), counted at
  Round 1 start. Admin authorizes: another full participation (same campaign), participation in a
  different campaign, or a single-round retake — each with a required reason + audit record.
- Repeat participations / retakes exclude ALL previously allocated logical question IDs for that
  candidate in the campaign (across rounds); category quotas enforced; 409 + review-queue entry on shortage.

### Stage 3 — consolidated results, exports, review queue
- `GET /campaigns/{cid}/results-consolidated` — **one row per participation** with dynamic per-round
  columns, latest finalized attempt per round + full history, search/outcome filter/sort/pagination.
- Exports: consolidated **XLSX** + **CSV** (dynamic round columns: score, start/end IST, time taken,
  remaining, shortlist, submission reason, attempt); answers CSV now carries Round + Participation #.
- Centralized **Review Queue** (`/review-queue`, resolve) for inactivity/time auto-submits, question shortages.

### Stage 4 — robustness, preview, uploads, UX
- Screen-activity monitoring hardened (focus/visibility incidents + review logging); autosave
  out-of-order guard via `client_ts`; unanswered questions preserved.
- Answer-key confidentiality verified (candidate payloads carry no correct answers); candidate isolation
  (cannot read another candidate's attempt → 404).
- Admin **Round Preview** + **Campaign Preview** (no attempt/result created, no answer keys) and a
  **secure tokenized preview URL** `/assessment/preview/{token}` (24h JWT) built from `PUBLIC_BASE_URL`/`FRONTEND_URL`.
- Persistent admin-only **question image upload** (MongoDB, organised by round/question; relative URL).
- **CSV/XLSX bulk question upload** with per-row validation + duplicate detection (within file and round).
- Candidate **pre-test system check** (no timer), **final answer summary** (answered/unanswered) before submit,
  **test-date banner** + between-round dashboard.
- Admin list endpoints optimised (aggregation instead of per-row count queries).

### Scoring (unchanged / non-negotiable)
Binary exact-match: MCQ correct option = 1 else 0; non-MCQ case-sensitive exact match = 1 else 0.
No negative/partial marks, no AI/manual grading. Shuffled questions keep their correct mapping.

### Verification
- Backend: `tests/test_assessments_stage234.py` **41/41 pass**; `tests/test_assessments_stage1.py` **17/17 pass**.
- Frontend E2E (testing agent): iteration_74 (~90%, found 1 HIGH: authorized re-participation not surfaced in
  candidate dashboard) → fixed → iteration_75 **100% pass**. Hiring-website regression spot-check passed.
- Note: a second participation can be blocked by design when a round's unseen-question pool is exhausted
  (strict no-repeat). Add more questions to that round to allow full re-participation.

## 2026-12-02 — Final acceptance verification
- Full acceptance suite `tests/test_assessments_acceptance.py`: **36/36 pass** (round creation w/ MCQ+non-MCQ+image+category+exact answer+messages+form; multi-round campaign; IST date gate before/after/today; R1 then R2 same day with independent timers; strict 1/0 MCQ + case-sensitive exact scoring; 5s inactivity auto-submit preserving saved + unanswered; candidate cannot self-repeat/self-join/self-retake; admin authorizations w/ mandatory reason; cross-round & cross-participation no-repeat; consolidated one-row-per-participation + XLSX/CSV columns; review queue; preview + tokenized preview; answer summary; direct-API bypass + candidate isolation 404).
- Persistence: uploaded question image + CSV bulk-imported question **survive a full backend restart** (served 200 from MongoDB; no ephemeral filesystem).
- **Feature-flag hardening (safety):** `ASSESSMENTS_ENABLED` default changed from `"true"` → `"false"` in `assessments/common.py`, so a production env that never sets the var stays DISABLED (fail-closed). Dev remains enabled via `backend/.env` (`ASSESSMENTS_ENABLED="true"`). Verified: absent var → flag False; guards `require_admin`/`require_candidate` and all public endpoints → 404 when disabled. Production `.env`/data untouched.
- Hiring-website regression: SPOT-CHECK only (not the full ~100-file suite): core endpoints /me, /summary, /job-roles, /applicants, /data/registered, /attended → 200 authenticated; /summary → 401 unauthenticated. Assessment module isolated.
