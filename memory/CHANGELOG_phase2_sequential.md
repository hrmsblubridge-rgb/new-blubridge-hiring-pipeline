# Online Assessments — Sequential Rounds, Result Privacy, Idempotency, Duplicate Prevention (2026-12-04, dev only)

Enhancement to the existing module — NOT a rebuild. Dev DB `hiring_ai_testing` only.
No production writes/deploy, no live email/OTP/SMS/WhatsApp/AI calls, no Cloudflare R2, no recording.

## A. Strictly sequential candidate flow
- `GET /candidate/state` (also served at `/candidate/rounds`) returns ONLY the current eligible step:
  `needs_form` | `round` (with `is_next`, `is_retake`, `active_attempt_id`) | `scheduled` | `no_date` | `completed`.
  Never returns a round list, future round names/cutoffs, or completed-round score cards.
- Progression decided server-side via `C.effective_decision` (admin final decision wins over automatic).
- Frontend `CandidateTest.js` rewritten around the single-step `FlowGate` (removed the multi-round Dashboard).

## B. Result privacy (candidate-facing redaction)
- `_attempt_state`, `_result`, `round_result` no longer expose score/max_score/percentage/shortlisted/
  submission_reason; terminal `status` neutralised to `submitted`; completion/next messages are fixed neutral text
  (`NEUTRAL_DONE` / `NEUTRAL_NEXT`). Shortlist/not-shortlist admin messages are no longer rendered to candidates.
- Admin Results and `full-result` unchanged — full scores, answers and decisions remain for Admin User.

## C. Loading states + idempotency
- Frontend busy/disabled guards: candidate Submit (`confirm-submit-yes`), Continue (`continue-next-round`),
  admin Add Candidate (`save-candidate`). (Login, form, begin-test, authz, decision already had guards.)
- Backend: `start_round` resumes an in-progress attempt / blocks a 2nd attempt without approval / catches
  DuplicateKey; `submit_attempt` idempotent; identical decision re-submitted within 10s returns the same event;
  participation/retake authorizations dedup on unconsumed type.

## D. Global duplicate-candidate prevention
- `C.identity_conflicts(email_norm, phone_norm)` — global across ALL `at_candidates` (every campaign, incl. archived).
- `_create_candidate` blocks on any email OR phone match → `409 {error:"duplicate_identity", conflicts:[{fields,candidate}]}`
  (UI `dup-conflicts` box names the matching candidate). `allow_identity_reuse` flag exempts the multi-campaign path.
- Bulk import (`_validate_candidate_rows`): two-pass — flags within-file duplicate email/phone with BOTH row numbers,
  and global DB conflicts per row (with matched candidate), imports only valid rows after confirm; repeat-confirm dedups.
- Multi-campaign: `Allow Another Test → different campaign` now REUSES the canonical identity — auto-creates the
  target-campaign candidate from the source (copies name/email/phone/password_hash, `canonical_of` link), exempt from
  the duplicate rule. (Replaces the earlier "must pre-assign" requirement.)
- Indexes: unique `(campaign_id, email)` [pre-existing] enforces same-campaign uniqueness concurrently; added `(phone)`
  for fast global lookup. Global cross-campaign uniqueness is enforced at application level.

## Pre-existing duplicate scan (Section 10)
42 synthetic candidate records; 4 emails / 5 phones span >1 campaign — all synthetic test artifacts (sanctioned
multi-campaign or old test leftovers). None in production. Left untouched (no auto-merge/delete).

## Tests
- `tests/test_assessments_seq.py` — 34/34 (sequential stages, privacy field scan, idempotency, manual + bulk duplicate
  detection, multi-campaign identity reuse, admin still sees full results).
- Regressions updated for the new candidate contract (read score/shortlisted from DB; different-campaign via Allow
  Another Test): combined 36/36, acceptance 38/38, stage234 41/41, stage1 17/17, enhancement 36/36.
- Frontend E2E iteration_79: 100% (7/7) incl. a privacy scan of candidate UI text AND API bodies (0 leaks).
- Hiring Website core endpoints spot-checked (auth 200 / noauth 401).
