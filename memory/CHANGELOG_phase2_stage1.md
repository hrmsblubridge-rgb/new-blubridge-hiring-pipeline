
## 2026-12-02 — Phase 2 Stage 1: 4-tab redesign + reusable round templates

Structural redesign of the Online Assessments admin (dev-only, no production changes).

### New top-level structure (`/assessments`)
Four tabs, visible immediately (no need to open a campaign first):
- **Test Campaigns** — dashboard stats, campaign list, create/edit with **round selection + ordering**, publish/pause/resume, copy candidate link.
- **Create Rounds** — reusable **round templates**; each round has sub-tabs: Settings (duration, max-questions, category quotas, shuffle, screen-activity), Question Bank (MCQ/non-MCQ, image upload via data-URL, bulk JSON import), Form Builder, Instructions, Result Pages (shortlist / not-shortlisted / thank-you / button labels), Preview. Rounds can be created, edited, duplicated (copies its question bank with fresh logical IDs), activated/deactivated, published, archived. Shows question count + campaign usage count.
- **Candidate List** — campaign picker + candidate management (add / bulk / reissue password).
- **Results** — campaign picker + attempts table, per-question review, Results & Answers CSV export.

### Data model (migrated, reversible)
- Rounds are now **templates** (`is_template`, `active`, `campaign_id=null`), owning their own form/instructions/messages.
- Questions are **round-scoped** (`round_id`) instead of campaign-scoped.
- Campaigns reference ordered `round_ids`; publish freezes each round's version (`frozen_round_versions`).
- Candidate flow updated: rounds come from `campaign.round_ids` (ordered), registration form from the first round, scoring/allocation now keyed by `round_id` (no-repeat ledger still per campaign+candidate).
- Migration (`assessments/migrate_stage1.py`): idempotent, backed up all `at_*` to `at_*_bak_20261202_131027` first. Converted 2 campaigns, 3 rounds, 17 questions with zero history loss.

### Backend endpoints (new/changed)
`POST/GET/PUT/DELETE /rounds`, `/rounds/{id}/{publish,duplicate,activate,deactivate}`, `/rounds-available`, `/rounds/{id}/categories`, round-scoped `/questions` (+bulk-import by round_id), campaign `round_ids` + publish freeze.

### UI note
Admin assessment screens render inside the existing BluBridge **app-shell light theme** (cream/navy). Inputs & primary buttons were made theme-consistent (light inputs with dark text; white text on colored buttons).

### Verification
- Backend: `tests/test_assessments_stage1.py` — **16/16 pass** (template CRUD, round-scoped questions, campaign round selection + ordering, round reuse across 2 campaigns, duplicate independence, candidate flow, scoring, shortlist progression).
- Migration integrity verified (17/17 questions got round_id; 2 campaigns have round_ids; 3 templates).
- Frontend E2E (testing agent): iteration_71 (all main flows), iteration_72 (fixes: picker stale-reset, final-round message), iteration_73 (fixes: input contrast, rounds loading state) — all pass; regression flows pass.

### NOT in Stage 1 (planned next, awaiting approval)
Stage 2: candidate participations + strict IST test-date rule + one-campaign restriction + same/different-campaign & round-retake authorizations. Stage 3: results regrouped to one row per participation + multi-round XLSX/CSV. Stage 4: image folder storage, Excel question import, admin campaign preview, pre-test check, review queue, between-round page + the 11 improvement checks + full regression.
