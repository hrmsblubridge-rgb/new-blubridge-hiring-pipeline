# 2026-12-03 — Online Assessment enhancement (Candidate List, login security, imports, images)

Dev-only (`hiring_ai_testing`). No production writes/deploy, no real OTP/email/SMS/WhatsApp/AI, no R2, no recording. All prior features preserved.

## Candidate login security (per-candidate YES/NO override)
- Candidate field `use_phone_as_password`: True → phone-as-password (email + registered phone); False → separate password (email + hashed password); None → campaign default (incl. OTP, still mocked in dev).
- Server resolves the **effective method** from the candidate record (`common.effective_login_method`); candidates cannot switch method client-side. New `POST /api/assess/public/login-method` tells the UI which input to show (falls back to campaign default for unknown emails → no enumeration).
- Generic login errors, rate limiting (existing), and `at_security_log` audit of login attempts (timestamp, campaign, candidate, email fingerprint, ip, failure category) — never stores passwords/phones/OTPs/tokens. Archived candidates cannot log in.

## Candidate List
- Add form: Name, Email, Registered Phone, Test Campaign (via picker, stores stable ID), Assigned Test Date (IST), Use-phone-as-password YES/NO, separate password (required on NO). Edit, Archive (preserves history), Delete (only unused assignments). Search (name/email/phone), status filter (attended/not/in-progress/completed), pagination, sorting. Bulk update (set date / archive).
- Bulk import CSV/XLSX with Download Sample CSV/Excel, validate→preview (valid rows + row-level errors + masked passwords)→confirm. Campaign matching by ID or **case-insensitive name** (whitespace-trimmed); ID/name mismatch, unknown, ambiguous, duplicate-assignment and NO-without-password all rejected with real row numbers. Assignment never auto-authorizes another test (existing participation/authorization rules preserved).

## Question Bank images & imports
- Individual question image upload stays in the editor. New **Round Image Library** (`POST /questions/upload-image-file` with `filename`, `GET/DELETE /rounds/{rid}/images`): duplicate filenames rejected, never overwritten; persistent MongoDB storage.
- Stable URL `/api/assess/assets/rounds/{slug}/images/{filename}` (DB lookup, path-traversal safe, survives restart). Frontend resolves origin from config (no hardcoded domain).
- Bulk question CSV/XLSX import adds `image_filename` → resolved against the round library; a missing image rejects ONLY that row. Download Sample CSV/Excel for questions (all columns incl. image_filename). Randomization/answer-key integrity and no-repeat preserved.

## Results
- Added filters: phone search, test-date range, attended/not-attended, round, shortlisted, submission reason (plus existing search/outcome, pagination, sort, XLSX/CSV).

## Verification
- Backend `tests/test_assessments_enhancement.py` **36/36**; prior suites still green (acceptance 36/36, stage234 41/41, stage1 17/17). Production build compiles.
- Frontend E2E (testing agent iteration_76): **all 8 new flows pass (92%)**; the two flagged medium gaps (stale test-date cell after edit; bulk-preview rows) were then fixed, plus image-remove, testids and width/contrast polish.
- Files: backend/assessments/{common,admin,candidate}.py; frontend/src/pages/assessments/{AssessmentsHub,CandidateTest,RoundsManager}.js. New collections: `at_security_log`; `at_images` gained `filename`/`round_slug`. New indexes for images/security-log/archived candidates.
