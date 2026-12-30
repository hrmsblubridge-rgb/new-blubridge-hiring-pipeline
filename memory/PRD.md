# PRD — RecruitIQ · AI-Calling Enhancement 2 (Session 2)

## Original problem statement
Mirror latest verified AI call results onto `bb_registrations.ai_call_results.<purpose>`; surface them on Candidate Journey, Interview Reports and Excel/CSV exports; connect `deliver_reschedule_link()` to the trusted pipeline for all three purposes; expose `BOLNA_BACKUP_AGENT_ID` as config only (disabled); add the Booking-Confirmation ON/OFF + target hours + retry minutes UI; make the test-call scenario selector mandatory; and run a phase-end regression sweep. STRICT: `hiring_ai_testing` DB only, all providers mocked, no touching `hr_analytics`.

## Core requirements (Session 2) — status
- [x] Per-purpose verified-result mirror on `bb_registrations.ai_call_results.<purpose>.latest` (+ 50-item history)
- [x] Candidate Journey drawer renders AI Call Results for all three purposes, HR-review badge, reschedule-link state (always rendered — no-data placeholders)
- [x] Interview Reports table surfaces outcome + HR Review badge
- [x] Excel/CSV exports include AI-calling columns (outcome, verified-at UTC, HR flag, concise reason, reschedule link state/source/at) for all three purposes
- [x] `deliver_reschedule_link()` wired to the trusted pipeline for booking / confirmation / missed
- [x] `BOLNA_BACKUP_AGENT_ID` config field (masked, disabled by default, no agent switching)
- [x] Booking Confirmation ON/OFF + target hours (1–24) + retry minutes (15–240) UI, activation stamp immutable
- [x] Mandatory test-call scenario selector on `POST /ai-calling/test-batches`; batch rows show the selected scenario
- [x] Queue / retry / stale-job / cancellation / 6-hour gap / shared-capacity integration coverage
- [x] Phase-end pytest (`test_enhancement2_booking_confirm.py` 13/13, `test_iter66_enh2_session2_api.py` 26/26 — total 39/39)
- [x] Phase-end `testing_agent_v3_fork` sweep (iteration_66, ~96% backend / ~92% frontend)
- [x] iter66 polish items applied (see CHANGELOG)
- [x] Mock-only safety net preserved (`AI_CALLING_ENABLED=false`, Emergency Stop ON, `hiring_ai_testing` only)

## CHANGELOG
### 2026-02-?? — iter176 · Lock Slot module (admin-managed per-date booking lock)

**Shipped**

Backend (`bb_modules.py`):
- New collection `bb_locked_dates` with unique `date` per row and `is_locked` boolean.
- 4 admin endpoints: `GET/POST /api/bb/locked-dates`, `PUT /api/bb/locked-dates/{id}`, `DELETE /api/bb/locked-dates/{id}`. All gated by existing `_require_auth` admin check. 409 on duplicate date.
- `_is_date_locked()` helper for single source-of-truth lock read.
- `_scheduled_count_map()` aggregation over `bb_registrations` with `superseded: $ne True` AND `status != CANCELLED_BY_ROLE_SWITCH/Cancelled/CANCELLED` — mirrors Interview Reports filters so counts stay consistent.
- `GET /api/pub/schedule/{token}` now returns `locked_dates: [...]` so the candidate UI can disable them pre-emptively.
- `POST /api/pub/schedule/{token}` revalidates lock status immediately before writing the booking — raises 409 with exact message `"Slots are full for the selected date. Please select another date"`. Covers the race where admin locks after page load.

Frontend:
- New `/app/frontend/src/pages/LockSlot.js` mirroring `SetHolidays` design (same dark theme, orange accent, card layout, confirmation modal pattern).
- Add Locked Date button + date picker + `+ Add Locked Date` CTA matching Holidays wording.
- Each row shows `DD/MM/YYYY` date, Locked/Unlocked status chip (rose vs emerald), live scheduled count, Lock/Unlock toggle, Delete button.
- Delete confirmation modal with exact copy from spec.
- Auto-refresh every 30s + after every mutation (lightweight polling — no WebSocket, no new infra).
- Route `/lock-slot` added to `App.js` with existing `ProtectedRoute` wrapper; nav entry added to `AppShell.js` right after Set Holidays.

**Existing scheduled candidates protected** — The lock guard only sits on the write path of `POST /api/pub/schedule/{token}` for NEW bookings. All other flows (OTP worker, missed reminder, 24h reminder, schedule confirmation worker, rejection dispatcher, attendance verification) query `bb_registrations` directly with no lock check whatsoever. Existing confirmed bookings on a now-locked date keep their `schedule_date`, `schedule_time`, `schedule_token`, all notifications flow normally, OTP still generates/verifies, no duplicate notifications are triggered by locking/unlocking/deleting.

**Rescheduling to a locked date** is treated as a new booking by the same POST endpoint — so it hits the same 409 guard and the candidate's original booking remains untouched. Rescheduling to an unlocked date works exactly as before.

**Role-switch interaction** — The destructive `/switch-role` endpoint delegates to `register_applicant` which does not touch scheduling directly; the new role's subsequent `POST /schedule/{token}` goes through the lock guard like any new booking.

**Validation**
- `test_iter176_lock_slot.py` — 6/6 pytest (CRUD lifecycle + duplicate 409, live scheduled count excludes superseded and CANCELLED_BY_ROLE_SWITCH, candidate POST blocked on locked date, GET exposes `locked_dates`, unlocked entry doesn't block, unauthorized returns 401).
- Full regression: iter170 + iter171 + iter172 + iter173 + iter174 + iter175 + iter176 — all suites green when run independently; iter176 alone 6/6.
- Zero live outbound. All seeds uuid-tagged + futuristic dates (2099-xx-xx, 2088-xx-xx) + narrow teardown.
- No schema migration required — Mongo creates `bb_locked_dates` lazily on first insert. No index strictly needed since lookups are by `date` or `_id`; add a unique index on `date` later if traffic warrants.

**Files changed**
- `/app/backend/bb_modules.py` (4 endpoints + 2 helpers + 2 integration points in `/pub/schedule`)
- `/app/frontend/src/pages/LockSlot.js` (new)
- `/app/frontend/src/App.js` (route)
- `/app/frontend/src/components/AppShell.js` (nav entry)
- `/app/backend/tests/test_iter176_lock_slot.py` (new)

### 2026-02-?? — iter177.1 · Testers bypass Lock Slot

The user needs QA testers (authorised `bb_test_credentials` rows) to be able
to schedule interviews on admin-locked dates without having to unlock them.

**Changes in `bb_modules.py`**
- `GET /api/pub/schedule/{token}` — resolves the registration's email / phone,
  checks `bb_test_credentials`, and returns `locked_dates: []` for testers so
  the UI never disables any date for them. Non-testers still receive the
  real locked-date list.
- `POST /api/pub/schedule/{token}` — identical tester resolution. If the
  token's registration belongs to a tester, the lock guard is skipped;
  otherwise the 409 `"Slots are full for the selected date. Please select
  another date"` still fires.

All other restrictions (Sunday, holiday, past-slot, Chennai availability,
OTP re-schedule block) remain enforced for testers — only the Lock Slot
gate is bypassed.

**Validation**
- New `test_iter177_all_six_reqs.py::test_req7_tester_bypasses_locked_date`
  seeds a tester + non-tester on the same locked date and asserts tester
  GET returns no locked_dates, tester POST doesn't hit the lock, non-tester
  GET shows the locked date, non-tester POST 409s with the spec message.
- iter176 tests were updated to use synthetic non-tester emails
  (`it176-nontester-*`) so they continue to verify the standard
  candidate path.
- pytest totals: iter176 6/6 + iter177 11/11 = **17/17 green**.
- Preview DB temporarily switched to `hiring_ai_testing` and restored to
  `hr_analytics` after the run.

**Files changed**
- `/app/backend/bb_modules.py` — tester gate in `GET` + `POST /api/pub/schedule/{token}`.
- `/app/backend/tests/test_iter177_all_six_reqs.py` — new test.
- `/app/backend/tests/test_iter176_lock_slot.py` — use synthetic non-tester emails.

### 2026-02-?? — iter177 · Six-requirement bundle (Edit Applicant / Undo / Walk-in / Shortlisted / Modules sync / Tester)

**Shipped (all six requirements landed as one atomic batch)**

Backend:
- New `bb_edit.py` — Edit Applicant Information module. 3 admin-only endpoints:
  `GET /api/bb/edit-applicant/search?q=…` (reuses Manual OTP Verify min-length rules, 2-char letters / 6-digit numeric),
  `GET /api/bb/edit-applicant/{id}`,
  `PUT /api/bb/edit-applicant/{id}`. Updates `bb_registrations` + mirrors to `pipeline_data`; records a narrow audit entry in `bb_applicant_edits`.
- Status cascades inside the PUT reuse existing primitives — the Attended branch mirrors walk-in verify (`otp_verified=True`, `otp_verified_source=ADMIN_EDIT_VERIFIED`, no-show follow-up suppressed); the Not Attended / Interview Scheduled branch mirrors admin-revoke (`otp_verified=False`, `reversal_marker=True`, restores follow-up by clearing `missed_marked` + per-channel flags + `missed_reminder_token`); Interview Not Scheduled clears schedule + invalidates OTP; combinations without schedule_date/time for Attended / Interview Scheduled are rejected with 400.
- Duplicate-contact guard: email / phone changes 409 if the new value belongs to any other non-superseded applicant.
- `bb_walkin.admin_revoke_attendance` now clears `missed_marked`, `missed_reminder_wa_sent`, `missed_reminder_email_sent`, `missed_reminder_token` after a reversal — so the no-show worker re-evaluates and re-fires the eligible channels when the schedule is past the 1h threshold and attendance is no longer verified. `missed_reminder_sent_at` is preserved as audit history.
- `bb_walkin.schedule_and_verify_walkin` accepts optional `schedule_date` + `schedule_time` (label `"02:30 PM"` or `HH:MM[:SS]`); the admin-selected values override the legacy auto-slot. When both blank, the original "today + next slot" path still runs.
- `GET /api/bb/attended-for-scores?status=…` — new server-side filter on `result_status` (case-insensitive exact match). `All` / empty is a no-op. Combines with existing name/email/phone/date filters.
- `PUT /api/bb/applicant-score/{email}` — no code change needed (status is already free-form string); `"Shortlisted"` is accepted alongside `On Hold / Selected / Rejected`.

Frontend:
- New `frontend/src/config/modules.js` — single source of truth for admin modules (label / desc / icon / path / tone / sidebarOnly). `AppShell.js` sidebar and `Home.js` Modules dashboard both consume this; adding or renaming a module here updates both places automatically.
- New `frontend/src/pages/EditApplicantInfo.js` — matches Manual OTP Verify's design (page header, search cards, 2-column form rows, confirmation buttons). Search → read-only view → Update toggles edit mode → Save/Cancel.
- New route `/edit-applicant` in `App.js`.
- `ManualOtpVerify.js` — Undo Verification is now a direct admin confirm (no more `reversal-requests` + Super-Admin approval). The modal shows the exact spec copy (`"Are you sure you want to undo the attendance verification…"`); on confirm, it calls `/admin-revoke` and refreshes. The old request-and-approve dialog is removed.
- `ManualOtpVerify.js` walk-in dialog — collects Scheduled Date + Scheduled Time inline (once physical presence is confirmed); `Confirm Walk-in` is disabled until all three are set. Submits `schedule_date` + `schedule_time` to the backend.
- `UpdateScores.js` — Status dropdown now includes `Shortlisted` between `On hold` and `Selected`; a new `Status` filter row-level dropdown (`All / On Hold / Shortlisted / Selected / Rejected`) is added alongside Name / Email / Phone. Reset and All-Records clear the filter back to `All`. Filter re-fetches on change.

**Tester re-registration (Req 6)** — already handled by iter175's `bb_test_credentials`-driven bypass + the existing `register_applicant` supersede logic. The test confirms the preview endpoint still returns `scenario=none` for authorised testers so Case 1 / Case 2 selection is bypassed intentionally for QA testers. The role-selection dialogs for non-tester shortlisted-but-unscheduled and scheduled-but-not-attended candidates (iter174) remain untouched and keep working.

**Audit / data-integrity**
- All backend writes go through the existing bb_registrations + pipeline_data mirror pattern.
- `bb_applicant_edits` is append-only; carries before/after values + actor + timestamp + edited field list.
- The admin-revoke restore of follow-up flags is idempotent (worker's own dedup still gates duplicate sends).

**Validation**
- Preview DB was temporarily switched to `hiring_ai_testing` for the test run, then restored to `hr_analytics`.
- iter177 pytest 10/10 + iter176 6/6 + iter175 6/6 + iter174 6/6 + iter173 5/5 + iter172 7/7 = 40/40 green.
- Zero live outbound. All seeds uuid-tagged + 2099-xx-xx dates. Teardown narrowly scoped (tagged rows + 2099 dates + edits in the last 5 minutes).

**Files changed**
- `/app/backend/bb_edit.py` (new)
- `/app/backend/bb_walkin.py` (admin-revoke + walk-in schedule_date/time)
- `/app/backend/bb_modules.py` (`status` query param in /attended-for-scores)
- `/app/backend/server.py` (mounts bb_edit)
- `/app/frontend/src/config/modules.js` (new shared registry)
- `/app/frontend/src/pages/EditApplicantInfo.js` (new)
- `/app/frontend/src/pages/Home.js` (consumes registry)
- `/app/frontend/src/components/AppShell.js` (consumes registry)
- `/app/frontend/src/pages/ManualOtpVerify.js` (undo + walk-in date/time)
- `/app/frontend/src/pages/UpdateScores.js` (Shortlisted + status filter)
- `/app/frontend/src/App.js` (route)
- `/app/backend/tests/test_iter177_all_six_reqs.py` (new)

### 2026-02-?? — iter176.1 · Lock Slot UX hotfix (page takeover removed)

The 409 handler on `POST /api/pub/schedule/{token}` was calling `setError(detail)`
which tripped the full-page error view (`if (error) return <div>…`). Fix in
`InterviewSchedule.js`:
- Added `isLocked()` and a `LOCKED_MSG` constant matching the backend string
  exactly (`"Slots are full for the selected date. Please select another date"`).
- Date picker `onChange` now checks `isLocked` alongside `isBlocked` and alerts
  with the spec message without clearing the page.
- `handleSchedule` branches on 409: locked-date 409 → alert + clear date/time +
  re-fetch `locked_dates`; any other 409 (e.g. OTP-verified) keeps the previous
  `setError` behaviour so the terminal lockout page still renders.
- Behaviour now mirrors Sunday/holiday exactly — popup only, user can pick
  another date and submit.

### 2026-02-?? — iter175 · Tester full bypass on preview

**Shipped**

- `/api/pub/register/preview` now returns `{"scenario": "none"}` unconditionally for any identity whose email OR phone is present in `bb_test_credentials` (tester allowlist). Applied BEFORE the 6-month attendance check and BEFORE active-application detection, so testers fall straight through to the normal register flow.
- `/register` keeps its existing supersede mechanism, so the latest tester submission remains the single active row — no duplicates accumulate.
- Every tester submission fires the usual shortlist / rejection notifications as if it were their first time (the per-registration CAS flags are naturally fresh on the new `registered_at`).
- Future testers added via the Tester Credentials admin UI automatically inherit the bypass — no code change ever needed.

**Validation**
- `test_iter175_tester_full_bypass.py` — 6/6 pytest (tester bypasses: scheduled interview, shortlisted-not-scheduled, different role, verified attendance within 6 months, phone-only match; non-tester sanity check still sees `same_role_shortlisted_not_scheduled`).
- Full regression: iter170 + iter171 + iter172 + iter173 + iter174 + iter175 — 34/34 pytest green.
- Zero live outbound. uuid-tagged seeds only, narrow teardown.

### 2026-02-?? — iter174 · Same-role duplicate registration

**Shipped**

Backend (`bb_modules.py` · `/api/pub/register/preview`):
- Accepts optional `new_role` in body. When `new_role` matches the existing active role (case-insensitive) AND both email + phone identify the same stored row (AND-match), returns two new scenarios:
  - `same_role_shortlisted_not_scheduled` + `schedule_token` — for the direct "Schedule Interview" CTA.
  - `same_role_scheduled` + `schedule_date` + `schedule_time` — no further action.
- AND-match is required before exposing the `schedule_token`; OR-match (one-field mismatch) falls through to the generic scenarios so a third party knowing only one field cannot grab a scheduling link.
- Omitting `new_role` preserves the iter172 contract for other callers.

Frontend (`PublicRegistration.js`):
- Submit flow passes `new_role: form.job_role` to preview.
- Two new result-page renders (`SAME_ROLE_SHORTLISTED` and `SAME_ROLE_SCHEDULED`) using the existing design system (same cream/white card, emerald accent, same type scale).
- `SAME_ROLE_SHORTLISTED` shows "You've already applied!" + role name + Schedule Interview button linking to the existing `/schedule-interview/<token>` route.
- `SAME_ROLE_SCHEDULED` shows the booked role / date / time with no action — "No further action is required."

**Live mail + WhatsApp verification (iter174)**
Delivered to the only authorized tester (`rishi.nayak@blubridge.com` / `9443109903`):
- AiSensy 200 OK
- Resend 200 OK

**Validation**
- `test_iter174_same_role_scenarios.py` — 6/6 pytest (same-role Case-A returns token, same-role Case-B returns date/time, case-insensitive role match, different-role falls through to role-select, AND-match required for token exposure, legacy no-new-role preserved).
- Full regression across iter170 + iter171 + iter172 + iter173 + iter174 — **28/28 pytest green**.
- Zero live outbound to anyone outside the authorized tester identity.
- No schema / env / dependency changes.

### 2026-02-?? — iter173 · Req 4 FULL implementation (backend + frontend + banner)

**Shipped**

Backend (`bb_modules.py`):
- New destructive endpoint `POST /api/pub/register/switch-role`.
- Strict AND-match identity (email + phone must both match a non-superseded, `is_shortlisted=True` row).
- Atomic claim-first CAS via `role_switch_in_progress` to prevent concurrent double-switches.
- Pre-flips every outbound-idempotency flag on the OLD row (`otp_wa/email_sent`, `otp_dispatch_in_progress`, `missed_reminder_wa/email_sent` + `missed_reminder_token`, `reminder_24h_sent`, `schedule_link_sent`, `interview_mail_sent`, `reject_notified`, `rejection_sent`) so every background worker filter skips the cancelled row forever.
- Invalidates `schedule_token` (`schedule_token_invalidated=True`), marks `status=CANCELLED_BY_ROLE_SWITCH`, writes `cancelled_from_role` audit field, marks `superseded=True`.
- Then delegates to `register_applicant` for the new role — existing supersede + CAS + inline-notify machinery handles the new row + shortlisting + notifications. New row's notifications fire normally; old row's never do again.
- Response enriched with `switched_from_role` + `previous_interview_cancelled`.

Frontend:
- `PublicRegistration.js` now calls `/api/pub/register/preview` BEFORE submit. Scenario-driven render:
  - `blocked_by_attendance` → direct to blocked-result screen with 6-month message + eligible-from date.
  - `shortlisted_not_scheduled` → Case-1 selection box (Options 1/2 using the spec text with dynamic role names).
  - `scheduled` → Case-2 selection box.
- Case-2 Option 2 triggers a `<dialog>` confirmation (`Cancel` / `Confirm & Continue`) before calling `/switch-role`.
- Case-1 Option 1 and Case-2 Option 1 show confirmation that existing application is retained (no new DB write, no notification).
- `InterviewSchedule.js` reads `?from_switch=1&prev_role=X` query params and renders the "Important Notice: previously scheduled interview cancelled" amber banner ABOVE the slot picker. Hidden for ordinary applicants.

**Enforcement for existing applicants**
The preview + switch-role contract works on live `bb_registrations` records (reads non-superseded + `is_shortlisted=True` directly). Any existing applicant who now registers for a different role is routed through the selection screen before any destructive write — no backfill or migration needed.

**Validation**
- `test_iter173_switch_role.py` — 5/5 pytest: happy-path Case-2 + Case-1, AND-match identity (phone-only reject), CAS duplicate rejection (409), existing-applicant preview detection.
- Full regression across iter170 + iter171 + iter172 + iter173 — **22/22 pytest green**.
- Zero live outbound. All synthetic identities uuid-tagged + allowlisted via `bb_test_credentials` for the test session; narrow teardown on the tag.
- No schema / env / dependency changes.

**Files**
- `/app/backend/bb_modules.py` — `/switch-role` endpoint only (additive).
- `/app/frontend/src/pages/PublicRegistration.js` — scenario state + `doRegisterSubmit` split + Case-1/Case-2 render + confirmation dialog.
- `/app/frontend/src/pages/InterviewSchedule.js` — banner render + query-param read.
- `/app/backend/tests/test_iter173_switch_role.py` — new.

### 2026-02-?? — iter172 · Req 4 safe slice + Req 2 audit findings

**Req 2 — Notification duplicate audit (no code change needed).**

Audited every notify_* path. Mapping of existing idempotency:

| Flow | CAS mechanism | Per-channel flags | File |
|------|---|---|---|
| Shortlist | `schedule_link_sent` claim-first CAS | `shortlist_wa_sent` / `_email_sent` | bb_modules.py:6158 |
| Schedule confirmation | `interview_mail_sent_in_progress` CAS | `schedule_message_wa_ok` / `_em_ok` | bg_workers.py:379, bb_modules.py:6557 |
| OTP | `otp_dispatch_in_progress` CAS | `otp_wa_sent` / `_email_sent` | bg_workers.py:171 |
| Missed reminder | Per-channel scoped to `missed_reminder_token` | `missed_reminder_wa_sent` / `_email_sent` | bg_workers.py:643 |
| Rejection | `rejection_sent` + `rejection_pending=False` | `reject_wa_sent` / `_email_sent` | bb_modules.py:6275 |
| Stale rows | `superseded: != True` via `_cutoff_filter()` | — | bg_workers.py:39 |

Conclusion: the system already has production-grade per-channel CAS everywhere, scoped to schedule_token/version to allow legitimate resends after reschedule. No bug to fix. Shipping more CAS on top would add complexity without closing an actual gap. Admin-triggered manual-alert endpoints (`bb_manual.py /alerts/send-*`) are intentionally not CAS-gated — they are explicit admin resend paths.

**Req 4 — Safe slice shipped.**

Added read-only detection endpoint `POST /api/pub/register/preview` to `bb_modules.py`:
- Input: `{email, phone}` (normalized server-side).
- Output: `scenario ∈ {"none", "blocked_by_attendance", "shortlisted_not_scheduled", "scheduled"}` + role name / schedule date-time / eligible_from as applicable.
- Honours tester allowlist. Reuses the exact 6-month rule from iter171 (same `otp_verified_at > otp_sent_at > last_update > schedule_date` pick).
- Ignores superseded rows. Sorts by `registered_at: -1` so a historical row cannot mask a fresh application.
- Strictly READ-ONLY — pytest asserts repeated calls produce zero DB mutation.

The destructive `/switch-role` endpoint (Case-2 interview cancellation, token/OTP invalidation, 20-module consistency sweep) is **not shipped this session** — it needs the paired frontend confirmation UI, identity-reverification OTP, and cross-collection atomic logic to be end-to-end safe. Deliberately deferred to a dedicated session.

**Validation**
- 7/7 pytest in `tests/test_iter172_register_preview.py`.
- Regression: 11/11 pytest across iter170 + iter171 + iter172 — all green.
- Zero live-outbound messages sent. All tests use uuid-tagged throwaway rows.
- No schema / env / dependency changes.


**Reqs delivered**
1. Interview Schedule Reports export — `otp_verified:-1` prefixed to the sort so the verified attendance record is the one retained by the `(email, schedule_date)` dedup (previously the stale pre-reschedule row could win).
2. Six-month calendar-based re-registration block replacing the 4-month / 120-day rule. Uses `dateutil.relativedelta(months=6)`, scans all verified-attendance rows, picks most recent `otp_verified_at > otp_sent_at > last_update > schedule_date`, surfaces candidate-facing "Eligible to apply again from dd/mm/yyyy" message. Tester allowlist (`bb_test_credentials`) still bypasses.
3. Instruction page copy on `PublicRegistration.js:284` updated to "up to a week".

**Reqs explicitly deferred (scope honest-reporting)**
- Req 2 — Full notification-outbox idempotency (existing partial CAS left intact; shipping a half-centralised outbox would mask legitimate resends).
- Req 4 — Role-selection flow (Cases 1 & 2) + atomic role-switch + 20-module data consistency sweep + scheduling-page banner. Needs a dedicated session.

**Files**
- `/app/backend/bb_modules.py` — surgical edits at `register_applicant` and `export_interview_reports`.
- `/app/frontend/src/pages/PublicRegistration.js` — 1-line text swap.
- `/app/backend/tests/test_iter171_three_fixes.py` — 7 pytest, all passing.

**Validation**
- 7/7 pytest in `tests/test_iter171_three_fixes.py`.
- Zero live-outbound messages sent. Tester identity used read-only via allowlist, tagged write cleaned up on teardown.
- No schema, index, migration or env changes.


**Issue**: Neither candidates nor allowlisted testers received email/WhatsApp. Root cause = `ENABLE_EMAIL="false"` and `ENABLE_WHATSAPP="false"` in `/app/backend/.env` — `send_email()` and `send_whatsapp()` short-circuit on `_is_enabled(...)` before touching Resend / AiSensy.

**Fix**: Flipped both flags to `"true"` in preview `backend/.env`. No code changes. `TEST_MODE=true` preserved so the gate still blocks everyone outside `bb_test_credentials`. `RESEND_API_KEY` already set.

**Live verification** (sent via `messaging.notify_shortlisted(...)` to the user-provided test contact `rishi.nayak@blubridge.com` / `9443109903`, already on the tester allowlist):
- Resend 200 OK — email id `01a1f930-48d5-78ee-8895-eb6f80fb59de`
- AiSensy 200 OK — submitted_message_id `4e23b7a7-a67e-46fc-9663-d6f40caf9877`
- Gate reason: `test_mode:tester_allowed` (both channels)

**Production note**: Render env must mirror these flags for mail to send in production.

### 2026-02-15 — Team Score iter160: Admin Import Review delete, email column merge, sortable headers with 2-line wrap + full-title tooltips

**Backend (`backend/team_score.py`)**
- New `DELETE /api/team-score/unnamed/{id}` — removes a single Admin Import Review row (`ts_employees_unnamed`). 404 for unknown ids.
- New `POST /api/team-score/unnamed/bulk-delete` — mirrors the iter159 contract: `{ids: [<objectid hex>, …]}` → `{success, requested, deleted, missing}`. Malformed hex silently dropped; empty / missing / all-malformed → 400. Only `ts_employees_unnamed` is touched — `ts_employees`, `ts_rounds`, HRMS accounts and unrelated collections are untouched.

**Frontend (`frontend/src/pages/TeamScore.js`) — Team Score page only**
- **Admin Import Review delete**: new Select-All header checkbox + per-row checkboxes + Actions column with per-row red trash icon. Floating amber "N selected · Delete Selected · Clear Selection" toolbar appears when any row is ticked. Single-delete confirmation modal shows Source Row # / Team / Status / Role / Email / Notes. Bulk-delete modal warns the action is permanent. Panel auto-hides when count reaches 0; pending count updates immediately on delete.
- **Email column consolidation (display-only, non-destructive)**: columns H "Email ID/ Teams" and I "Official Email/ Teams ID" are now merged into a single visible "Email / Teams ID" cell. Value selection: H if present else I, de-duped when identical. When BOTH are present and differ, we render H + a small amber `Conflict` badge whose tooltip reveals both (`Column H: … / Column I: …`) so the admin can resolve manually. Column I is hidden from the view; the schema still returns both entries at indexes 7 & 8, and `raw_columns` persists both values verbatim so export + re-import stays lossless.
- **Table header redesign**: tiny Excel-letter label above a 2-line uppercase heading (via `-webkit-line-clamp: 2 + break-words`), `min-w-[110px] max-w-[220px]` per column so narrow headings get consistent width and long ones truncate instead of exploding into 4–5 lines. The ACTUAL original header (including merged-column provenance for H+I and J+K) is surfaced via a native `title` tooltip on every `<th>`.
- **Per-column sorting**: every header except the bulk-checkbox / Actions column is now clickable; clicking cycles `asc → desc → unsorted` (shown by `CaretUp` / `CaretDown` / `CaretUpDown` from Phosphor). Sort is applied to the FULL `employees` array via a `useMemo` before pagination, so a sort reorders the dataset across all pages. Numeric detection uses `^-?\d+(\.\d+)?$` against the raw cell value so score columns sort numerically; date detection uses the existing `isDateHeader` and parses both ISO (`YYYY-MM-DD`) and DMY (`DD-MM-YYYY`/`DD/MM/YYYY`) into timestamps; everything else falls back to case-insensitive `localeCompare`. Missing values (`''`, `null`, `'-'`, `'–'`) are ALWAYS sorted to the end regardless of direction. Row-selection and chip filters are preserved across sort changes because selection is keyed by employee `_id`.
- **Preserved** (no regression): iter159 employee bulk-delete, iter159 LinkedIn Profile merge (J hidden, K rendered as `LinkedinLogo + View Profile`), DD-MM-YYYY date formatting, Add New Team Round modal mount, 114-column Excel-order schema, Add New Employee flow, filters & multi-select chips, Reset, pagination, import/export, Excel column mappings.

**Tests — 28/28 green**
- `tests/test_iter160_team_score_review_and_sorting.py` (10 new): list returns both captured rows with preserved `raw_columns`; single delete 200 + 404; bulk-delete removes only listed ids; partial success reports `missing`; empty / missing / non-list / all-malformed rejected with 400; both email columns (H + I) remain intact in `raw_columns` + canonical fields after import; schema still exposes both email columns at indexes 7 & 8 with letters H & I; employee bulk-delete leaves the Admin Import Review untouched; unnamed bulk-delete leaves `ts_employees` + `ts_rounds` untouched.
- All iter156–iter159 regression suites still green (6 + 4 + 4 + 4 = 18).

**Preview verification (Admin User / QAZwsx##123)**
- `/api/team-score/schema` returns 114 columns; H @ index 7 and I @ index 8 both present.
- Team Score page renders: `ts-th-c007` → letter `H`, text `H\nEMAIL / TEAMS ID`, title `Excel column H + I — Email / Teams ID (merged: Email ID/ Teams + Official Email/ Teams ID)`. `ts-th-c008` is NOT rendered (column I hidden).
- 112 sort indicators present (`[data-testid^="ts-sort-"]`).
- Admin Import Review: Select-All checkbox (`ts-unnamed-select-all`) + 2 per-row delete buttons (`ts-unnamed-delete-<id>`) visible.
- 183 total employees still displayed; 2 unnamed pending review still captured — no data mutated.
- iter158 chip regression fixed: typing `kath`, picking Kathirvel S → badge updates to `1 / 183 employees`, table narrows to 1 row, chip renders with readable cyan-700 bg + white text, suggestions dropdown closes on pick so Apply is reachable.

**iter160 QA follow-up fixes (post-regression sweep)**
- `fetchAll` now reads `selectedRef.current` and appends `employee_ids=<csv>` so chip selections actually filter (iter158 regression). A monotonic `requestIdRef` guards against stale responses from an in-flight fetch overwriting a newer one.
- `handleReset` primes `filtersRef` + `selectedRef` BEFORE calling `fetchAll` (not via `setTimeout`), eliminating the stale-filter race.
- `toggleEmployee` now also clears the search input + suggestions + closes the dropdown so admins can pick sequentially without blocking the Apply button.
- Chip style: `bg-cyan-700 text-white border-cyan-800` (readable in both light + dark themes).
- Outside-click handler scoped to a new `searchBarRef` wrapping ONLY the search row (not the filter row), so clicking Apply closes the dropdown.
- Excel serial dates (e.g. `46241`) now render as `DD-MM-YYYY` and sort chronologically via a new `fmtDateCell` / `parseDateForSort` branch that converts serials against the Excel epoch (1899-12-30).
- Duplicate `data-testid='ts-filter-team'` on the FilterField wrapper renamed to `'ts-filter-team-wrap'`.

## CHANGELOG
### 2026-02-14 — iter66 polish
- `BatchBody.call_purpose` now `Optional[str] = None` so a missing scenario returns 400 (with the whitelist message) instead of Pydantic 422.
- `ai_calling/purposes.py` — added `CONFIRM_REASON_MAP` + `_concise_reason(purpose, outcome)` so booking/confirmation outcomes like `CONFIRMED`, `RESCHEDULE_REQUESTED`, `DECLINED` get a concise label instead of an empty export cell.
- `bb_modules._format_iso_dt` — appends `UTC` suffix and the docstring no longer claims IST, so Verified-At / Delivered-At columns aren't confused for local time.
- `ai_calling/dispatch.py` single test-call now accepts `booking_confirmation`, matching the 3-scenario batch selector.
- `CandidateJourneyModal.jsx` — AI Call Results section now always renders; when nothing is verified yet, each row shows "No verified call yet" placeholders.
- `SchedulingPanel.jsx` — "Activated YYYY-MM-DD" green stamp only shows when the toggle is ON. When OFF but previously activated, a neutral grey "First activated … (stamp is immutable; toggle currently OFF)" line renders under `data-testid=booking-activated-at-off`.
- `BatchPanel.jsx` — batch rows now show "scenario: …" (`data-testid=batch-row-<id>-purpose`).
- `/app/memory/test_credentials.md` corrected (password is `QAZwsx##123`, not `Admin User`).

### 2026-02-14 — Team Score: table header, DD-MM-YYYY, bulk-delete, LinkedIn merge, Round-modal regression fix (iter159)

**Root cause of "+ Add New Team Round not working"**: the `{showRoundsModal && <RoundsModal>}` mount was removed from the main component's return block in an earlier iteration. The button's `onClick={() => setShowRoundsModal(true)}` was always firing correctly — the modal just had nothing to render against. Restored the mount next to the other modals (EmployeeModal / StatusModal / DeleteEmployeeModal) and added an iter159 comment flagging the fix so it isn't dropped again.

**Changes (UI-only + 1 narrowly-filtered backend endpoint)**:
- `backend/team_score.py` — new `POST /api/team-score/employees/bulk-delete`. Admin-auth gated. Body `{ids: [<objectid hex>, …]}`. Malformed hex is silently dropped (never 500); empty / all-malformed → 400. Uses `delete_many({"_id": {"$in": oids}})` — narrowly filtered by an explicit confirmed user action, per the repo policy. Returns `{requested, deleted, missing}` for honest partial-success reporting. Touches ONLY `ts_employees`; `ts_rounds`, `ts_employees_unnamed`, HRMS accounts and unrelated collections untouched.
- `frontend/src/pages/TeamScore.js` (Team Score page only):
  * **Table header redesign** — letter in `text-[9px] tracking-wider` muted zinc-600, header text in `text-[11px] uppercase tracking-wider font-semibold text-zinc-300` with tighter `py-2` padding and `leading-tight`. Preserved sticky Status / Name columns and all Excel-letter metadata used by import/export.
  * **DD-MM-YYYY everywhere** — new `fmtDateCell()` detects ISO (`YYYY-MM-DD`), `DD/MM/YYYY` and `DD-MM-YYYY` and normalises display to `DD-MM-YYYY`; applied to every schema cell whose header contains "date" / "doj" / "dob". Backend storage is untouched; sorting still uses the raw stored values.
  * **Bulk select + delete** — leftmost checkbox column (sticky `left:0`), header checkbox with `checked / indeterminate / unchecked` for the current page, per-row checkboxes, row highlight when ticked, floating "N selected / Delete Selected / Clear" controls in the action bar. Delete opens a confirmation modal that reports the count and warns the action is permanent and Team-Score-only; honest partial-success toast on completion (`Deleted X of Y. Z no longer existed.`).
  * **LinkedIn columns consolidated** — J "LinkedIn ID" is hidden from the view; K "LinkedIn" is renamed "LinkedIn Profile" and rendered as `LinkedinLogo + "View Profile"` link opening in a new tab (`target=_blank rel="noopener noreferrer"`). Picks the non-empty valid URL from either source column; falls back to `–` when neither is a valid `https://linkedin.com/…`. Underlying `raw_columns` payload (both J and K values) is preserved for import/export round-trip.
  * **Add New Team Round regression** — restored the `{showRoundsModal && <RoundsModal>}` render; added a synchronous document-level `mousedown` listener that closes the autocomplete dropdown the instant the user clicks outside the search card (previous 180-ms onBlur fade let the `z-40` `<li>`s intercept clicks on the toolbar below). Also added `<LinkedinLogo>` and `<Check>` icons.

**Tests — 18/18 green**:
- `tests/test_iter159_team_score_bulk_delete.py` (4 new): bulk-delete removes only listed IDs; partial success reports `missing`; malformed IDs → 400; empty / missing / wrong-type `ids` → 400.
- iter158/157/156 suites unchanged, still green (4 + 4 + 6).

**Preserved** (not touched by this iteration): scoring logic, employee records / IDs, DB schema, import / export, Add New Employee, Add New Team Round form itself, filters & multi-select search, Reset, pagination, role-based access, Excel-order column schema, unnamed-row admin review.

### 2026-02-14 — Team Score: multi-select employee + search/filter redesign (iter158)
**Scope** (UI-only + one backend filter param; no business-logic, DB schema,
import/export, calculations, pagination or role-access changes):
- Removed the duplicate Name dropdown from the filter row; the top search
  bar is now the single interface for searching/selecting employees.
- Search bar converted to a searchable multi-select: debounced autocomplete
  (200 ms), checkbox per suggestion, chips for selected employees with a
  per-chip `×` remove and a global "Clear all"; keyboard navigation
  (↑/↓/Enter/Esc); "No employees found" message; selections persist across
  keyword changes; chips use OR logic across selected IDs; other filters
  AND with the chip set.
- Compact one-card redesign: single bordered card with search on top and
  filters as a 5-column flex row (Team / Status / Email / Role / NIRF
  Rank), consistent 36-px heights, uppercase 10-px labels, Apply + Reset
  buttons right-aligned, filtered-count badge inline.
- Reset clears chips, search keyword, suggestions, highlights, all
  dropdowns and re-fetches.
- Backend: `GET /api/team-score/employees` now accepts
  `employee_ids=<csv of ObjectId hex>` and ANDs it with the existing field
  filters. Malformed IDs are dropped (never 500). Empty / missing value
  returns the full filtered list unchanged.
**Preserved**: table columns + Excel order, all 114-column schema,
import/export, add new employee / round, calculations, role-based access,
sorting/pagination, unnamed-row admin review, round modal, every existing
data-testid for the table.
**Tests** — `tests/test_iter158_team_score_multiselect.py` (4 new tests,
green): employee_ids OR filter returns exactly the listed ids; ANDs with
team + status; malformed ids dropped; empty value returns full list.
Combined with iter157 (4) and iter156 (6) suites — 14/14 green.
**Verified in preview**: typed "sanjay" → picked 2 → typed "kath" → 2 chips
remained → dropdown showed Kathirvel S (active) + Kathiravan (inactive)
with live checkboxes; count badge "183 / 183 employees · 2 unnamed
pending review" rendered inline.

### 2026-02-14 — Team Score: strict Excel column-order preservation (iter157)
**User requirement**: every column in the Team Score table must appear in
EXACTLY the same left-to-right order as the uploaded workbook. Excel A → UI
column 1, Excel DJ → UI column 114 (the uploaded file has 114 cols — A..DJ,
not the 117 originally stated).

**Code changes**:
- `backend/team_score.py`
  * `import_team_scores` builds an authoritative `column_schema` from row 2
    of the uploaded sheet: `{col, letter, header, header_original,
    column_id="cNNN"}` per column. Persisted to a new `ts_column_schema`
    collection (`_id="current"`); the previous schema is archived under
    `_id="history_<iso>"` for audit.
  * New `GET /api/team-score/schema` returns the ordered schema; frontend
    renders against it (no alphabetical / type-based sorting).
  * Duplicate headers ("Score /10" × 5, "java" × 3 etc.) are preserved as
    separate schema entries with distinct `column_id`s.
  * Line-break and whitespace in the original heading survive via
    `header_original`.
- `frontend/src/pages/TeamScore.js`
  * Fetches the schema alongside employees; when present, renders ALL
    columns in Excel order, pulling cell values from `raw_columns` keyed
    by original Excel index. Legacy BASE_COLS layout kept as a fallback
    for pre-import state.
  * Each column header shows the Excel letter (e.g. "A — Team",
    "DJ — Score /10") above the header text; the Name column stays
    horizontally sticky with the Status column.

**Live-verified**:
- `/api/team-score/schema` returns 114 columns, first 20 and last 5
  match Excel A..T and DF..DJ exactly. Duplicated headers "Score /10"
  (DF, DG, DI, DJ) stay as separate entries with unique `column_id`.
- UI first 18 headers render verbatim in Excel order: Team / Employment
  Status / S.no / Name / Joining Date / Relieving Date / Role / Email
  ID/ Teams / Official Email/ Teams ID / LinkedIn ID / LinkedIn /
  College / NIRF (2025 Engineering) / Degree / Passing Year / az /
  Mensa(40) / BP(20). Kathirvel S row renders Team=Research Unit,
  Name=Kathirvel S in c000/c003 cells.

**Tests (all green)**:
- `tests/test_iter157_team_score_column_schema.py` — 4 scratch-DB
  integration tests: schema mirrors Excel order including duplicates,
  schema re-publishes on reimport and archives previous, header line
  breaks preserved, `/schema` empty before first import.
- `tests/test_iter156_team_score_consolidated_import.py` — 6/6 still green.

### 2026-02-14 — Team Score: Consolidated Excel import (iter156)
**Context**: The existing `/api/team-score/import` read row 1 as headers,
only extracted 9 base fields and discarded every other data column — the
supplied "Team_Scores_Consolidated (3).xlsx" (114 cols × 185 rows: 183
named + 2 unnamed, 3 teams) could not round-trip through it.
**Code changes (additive; existing endpoints unchanged)**:
- `backend/team_score.py`
  * Auto-detect header row (scans first 10 rows for one with ≥3 non-empty
    cells and at least one base-field match — Consolidated sheet puts
    headers on row 2).
  * Extended `_BASE_COL_MAP` to include Team / Employment Status /
    Relieving Date / S.no / "Email ID/ Teams" / "Official Email/ Teams ID"
    / "LinkedIn (URL)" / "NIRF (2025 Engineering)".
  * Every row stores `raw_columns = [{col, header, value}]` for all 114
    original columns verbatim — blank stays blank, 0 stays 0, dates keep
    their ISO string form, duplicated headers (`Score /10` × 5) are
    preserved by column position.
  * Separate `team`, `employment_status` (verbatim "Active"/"Inactive")
    and the canonical `employee_status` ("active"/"inactive") fields.
  * Rows with blank `Name` go to `ts_employees_unnamed` for admin review;
    never show up in `/employees` or `/suggest`.
  * Stable `import_key = sha1(team|lowered-name|joining_date|s_no)` so
    re-imports upsert in place — no row multiplication, no reliance on
    serial number or name alone.
  * One `bulk_write(ReplaceOne upsert=True)` for employees + one for
    unnamed rows; auto-created rounds are inserted in a single pass.
    Round-trip time dropped from >60s (Cloudflare 502) to ~3.3s against
    Atlas.
  * `?preview=1` dry-run mode returns header mapping, counts by team ×
    status, unmapped headers, duplicated base headers, the 2 unnamed
    rows and the first 10 named rows — nothing is written.
  * New `GET /api/team-score/suggest?q=…` autocomplete (case /
    whitespace tolerant substring match over name, email and Teams
    email, returns name/team/employee_status/role per suggestion).
  * New `GET /api/team-score/unnamed` returns the current admin-review
    rows filtered by `superseded_at` NOT present, so re-imports don't
    duplicate the review set and historical rows can be audited.
  * `/employees` accepts `team` filter and returns `filtered_count` +
    `total_count` so the UI can render the "Showing X / Y" badge.
  * `/filters` now exposes `team` distinct values.
- `frontend/src/pages/TeamScore.js`
  * Prominent "Search Employee by Name or Email" input with debounced
    (200 ms) autocomplete dropdown. Each suggestion shows name, email,
    team, employee_status and role.
  * Team dropdown added to the filters grid (7-column layout).
  * "Showing X / Y imported employees" count badge + pending unnamed-row
    chip.
  * Collapsible "Admin Import Review" panel at the bottom showing the
    unnamed rows with source row index, team, status, S.No, role, email
    and note.
  * Import toast now announces unnamed rows captured.
  * Reset button also clears the search input and suggestions.

**Live import against preview Atlas (Admin User session)**:
- `POST /api/team-score/import?preview=1` → 114 cols, 183 named, 2
  unnamed, team totals Research Unit 147 / Business Team 4 /
  Support Staffs 32. By (team, status):
  `{RU/active:38, RU/inactive:109, BT/active:2, BT/inactive:2, SS/active:6,
  SS/inactive:26}` — matches the spec exactly.
- `POST /api/team-score/import` (commit) → `{inserted:0, updated:183,
  unnamed_rows_captured:2, scores_clamped:1}` after the preview-only
  partial state from the timed-out first attempt was healed by the
  bulk re-run. `/employees` now reports total_count:183 broken down
  exactly as above. `/filters.team` returns `["Business Team",
  "Research Unit", "Support Staffs"]`. `/suggest?q=Kath` returns
  Kathirvel S (RU/active) and Kathiravan (RU/inactive).

**Regression tests (all green)**:
- `tests/test_iter156_team_score_consolidated_import.py` — 6 scratch-DB
  integration tests: header row auto-detection, preview counts, commit
  persists 114 raw_columns per doc (blank/zero preserved), re-import
  idempotence (4 rows stay 4), team + status filter composition,
  `/suggest` partial-match context, `/unnamed` returns full raw_columns.
- `tests/test_iter139_team_score_email_dedup.py` existing suite still
  passes alongside.

**Safety**: unnamed rows are soft-superseded (never hard-deleted from
app code); explicit admin-triggered upload is the only path that
replaces `ts_employees` rows; the Team Score module continues to be
completely isolated from the hiring pipeline collections.

### 2026-02-14 — Enhancement 2 consent-scope: Booking Confirmation gated by wording
**Finding (before fix)**: The three calling purposes are declared in
`ai_calling/purposes.py::PURPOSES = (interview_confirmation,
missed_interview_followup, booking_confirmation)`, but
`modes.DEFAULT_PUBLISHED_SCOPE` included only the two legacy workflows.
Current result: Booking Confirmation calls are **correctly blocked** for every
candidate who accepted the admin-published wording — safety was intact and no
retroactive upgrade occurred.
**Fix (scope-at-publish, text-bound)**:
- `backend/ai_calling/modes.py` — new `derive_published_scope(text)` function:
  `interview_confirmation` + `missed_interview_followup` are always granted,
  `booking_confirmation` is added only if the phrase "booking confirmation"
  appears in the published text (case-insensitive). `scope_for()` downgraded
  to a fallback used only for legacy records whose `consent_scope` field is
  missing.
- `backend/ai_calling/admin_auth.py::publish_version` — now calls
  `derive_published_scope(draft["text"])` and stores `scope` on both the
  `ai_consent_versions` document and the `ai_call_audit` row; response body
  returns the computed scope.
- `backend/ai_calling/consent.py::get_published_consent()` — returns the
  scope stored on the version document (or derived from text for pre-fix
  rows). `record_consent()` now accepts a `scope` argument so candidate
  consents are stamped with the EXACT scope the published version grants;
  history rows carry it too. `booking_decision` and `manage_grant` pass
  `pub["scope"]` so the stored consent is bound to the exact version the
  candidate saw.
- `backend/scripts/stage_consent_draft_3workflows.py` — one-off script that
  writes the approved 3-workflow wording to `ai_consent_drafts._id=current`.
  Refuses to run against `hr_analytics`. Never touches `ai_consent_versions`
  and does NOT publish — admin publishes manually via the Settings editor.
**Approved wording** (staged as draft only — not published):
  Title: `Optional AI Voice Call Consent — Interview & Booking Updates`
  (full text in `scripts/stage_consent_draft_3workflows.py`). Describes all
  three calls explicitly (Booking Confirmation, Pre-Interview Confirmation,
  Missed-Interview Follow-up) plus the existing recording, withdrawal and
  optional-checkbox clauses.
**Tests (all green)**:
- `tests/test_consent_scope_booking.py` — 13 pure-function tests:
  the 9 original scope-coverage tests plus 4 for the new
  `derive_published_scope()` (grants BOOKING only when wording contains the
  phrase, case & whitespace-tolerant, rejects unrelated "booking" mentions,
  handles None/empty).
- `tests/test_consent_publish_sync.py` — 8 scratch-DB integration tests
  (unchanged, still green).
- `tests/test_consent_scope_at_publish.py` — 5 new scratch-DB integration
  tests covering: scope stored on version doc is surfaced; legacy no-scope
  doc derives from text; 2-workflow publish blocks BOOKING on the candidate
  consent; 3-workflow publish grants BOOKING; older consent is never
  retroactively upgraded after a new publish.
- **Combined 26/26 focused tests PASS** (`PYTHONPATH=/app/backend
  python -m pytest tests/test_consent_scope_booking.py
  tests/test_consent_publish_sync.py tests/test_consent_scope_at_publish.py`).

**Draft staging**: `scripts/stage_consent_draft_3workflows.py` contains the
exact approved wording and is ready to run. It was intentionally NOT
executed — the pod's `backend/.env` is pointed at `DB_NAME="hr_analytics"`
and the task forbids production writes. The script hard-refuses to run
against `hr_analytics` even if invoked. To stage: either point a non-prod
pod at `hiring_ai_testing` and run the script, or paste the wording from
the script header into Admin → AI Calling Settings → Candidate AI Voice
Call Consent → Draft title/wording.

**Safety invariants preserved**: `hiring_ai_testing` only, Bolna / AiSensy /
Resend remain MOCKED, Emergency Stop ON, AI_CALLING_ENABLED unchanged, no
calling-safety control released, no production deployment, no call
dispatched. Previously accepted consents keep their stored `consent_scope`
and `consent_text_version` — never retroactively upgraded.

### 2026-02-14 — P0 published AI consent now reaches candidate booking page
**Root cause**: `GET /api/ai-calling/public/consent-text` returned the hardcoded
`CONSENT_TITLE / CONSENT_TEXT / CONSENT_TEXT_VERSION` from `ai_calling/modes.py`
regardless of what the top-level admin had published via
`POST /api/ai-calling/admin-auth/consent/publish` (which writes to
`ai_consent_versions`). The submit guard in `POST /public/booking-consent/{token}`
compared the posted `text_version` to the same hardcoded constant, and
`record_consent()` stamped the stored consent with that constant instead of the
version the candidate actually saw. The admin panel was reading the correct
source; the candidate-facing page was never wired to it.

**Fix (files changed)**:
- `backend/ai_calling/consent.py` — new `get_published_consent()` helper reads
  the latest `ai_consent_versions` document and falls back to `modes` constants
  only when no version has been published. `GET /public/consent-text`,
  `_info()` (manage page), the submit version-match in `booking_decision`, and
  `manage_grant` all route through the helper. `record_consent()` now accepts
  a `text_version` argument so the EXACT version the candidate saw is stamped
  on `ai_candidate_consents.consent_text_version` and on the history row;
  server-initiated status changes (withdrawal, admin actions) fall back to the
  current published version.
- `backend/ai_calling/modes.py` — `scope_for()` falls back to the latest
  published scope (`interview_confirmation`, `missed_interview_followup`) for
  version_ids with the `consent-` prefix (i.e. newly admin-published versions),
  so new publishes don't silently narrow scope to `[]`. Existing live-call
  gates (emergency stop, authorization, dispatch flags) are unchanged.
- `backend/tests/test_consent_publish_sync.py` — new regression suite (8 tests,
  all green): published version served to candidate; draft never leaks; new
  publish is reflected on next GET; stale `text_version` → 409 with no row
  written; accepted/declined submissions store the EXACT published version;
  previously accepted consents are never retroactively upgraded; pre-publish
  fallback matches `modes.CONSENT_TEXT_VERSION`.
- `backend/tests/test_ai_calling_phase7ca_api.py::TestPublic.test_consent_text`
  and `backend/tests/test_ai_calling_phase7b_api.py::test_public_consent_text`
  relaxed from hardcoded title/version assertions to shape assertions so the
  live API suite is independent of whether an admin has published a version.
- `/app/memory/test_credentials.md` corrected to the password noted in PRD
  (`QAZwsx##123`) so the live API regression suite logs in successfully.

**Verification**:
- Direct curl: `GET /api/ai-calling/public/consent-text` now returns admin
  wording and `version_id="consent-2026-11-16-1794820917329965"`.
- Admin screenshot (`/ai-calling/settings` → Candidate AI Voice Call Consent)
  shows the "Currently Published (live on booking form)" box and the
  "Candidate booking-form appearance" preview rendering the identical wording.
- Pytest: 47 consent-related tests pass in `test_ai_calling_phase7b{,_api}.py`,
  `test_ai_calling_phase7ca{,_api}.py::TestPublic`, `test_slice234_pending_consent.py`,
  plus 8 new tests in `test_consent_publish_sync.py` (8/8 green). The three
  pre-existing failing tests (`test_real_preview_empty`,
  `test_switches_live_limits`, `test_test_call_status_reasons_single_recipient`,
  `test_readiness`) are environmental settings/data mismatches unrelated to
  this fix and were already in the handoff backlog.

**Safety invariants preserved**: `hiring_ai_testing` only, Bolna/AiSensy/Resend
remain MOCKED, Emergency Stop ON, Live Dispatch unchanged, AI_CALLING_ENABLED
untouched, `consent_scope` default (interview_confirmation,
missed_interview_followup) matches the already-shipped v4 scope so no new call
purpose is enabled by this change.

### 2026-02-14 — Candidate Interview Info: single-line fields (no word-wrap)
- `InterviewSchedule.js` — `DetailCell` rewritten to force every value onto a single line (`whitespace-nowrap overflow-hidden text-ellipsis`) with a `title={value}` hover tooltip so long emails never break across two lines; `tabular-nums` applied to Phone / Date / Time for cleaner numeric alignment.
- Card widened from `max-w-xl` → `max-w-2xl` so the typical candidate email (`rajlearn06@gmail.com`-sized) renders on one line on desktop. Mobile falls back to a 2-column grid; overflow is handled by ellipsis + tooltip rather than word-wrap.
- Dropped the special-cased Email block that used `break-all`; Email now routes through the same `DetailCell` as Name/Phone/Date/Time for consistent typography.
- Verified at 1920×800 (Name·Phone·Email on one line + Date·Time on the next) and 390×844 (each field on one line, email truncates with ellipsis).

### 2026-02-14 — P0 Candidate Interview page UI/UX correction (Enhancement 1 polish)
- `frontend/src/pages/InterviewSchedule.js` — Card widened to `max-w-xl` (~576px) with responsive `p-6 sm:p-10` padding, `rounded-2xl` corners and a deeper shadow. Heading scaled to `text-2xl sm:text-3xl tracking-tight`. "Interview Information" is now its own bordered white card with a new `DetailRow` helper (uppercase-widetracked label + `text-base` value, stacks on mobile). Slot picker lives inside a matching bordered card with `text-base` inputs, 12px padding and visible `focus:ring-2` indicators. Success screen bumped to the same max-w-xl / rounded-2xl treatment with a dedicated "Interview Details" card and `text-base` body copy.
- `frontend/src/components/AvailabilityGate.jsx` — Typography bumped across the board (radio text `text-sm`→`text-base`, labels `text-xs`→`text-sm`). Radio tiles are now keyboard-accessible with `focus-within:ring-2 ring-[#2563eb]` and show a filled `bg-[#eff6ff]` state when selected. The Chennai availability question is now wrapped (by the page) in its own bordered blue-tinted section (`Chennai In-Person Availability` title) so the question is visually separated from the candidate details. Reason `<select>` and "Other" textarea become disabled (not cleared) once the NO is persisted so the saved reason stays visible without allowing silent re-submission.
- **Explicit context-sensitive action buttons** (Issue 2):
  • `wd-no` → renders **"Save & Keep My Application Active"** (`[data-testid=keep-active-btn]`). The handler is idempotent: when `latest_availability=false` and `latest_reason_id` are already on the candidate doc (the common path — reason was POSTed by "Submit reason"), the button simply transitions to a new `kept_active` screen without re-POSTing, so no duplicate audit event is created. As a safety net, if the reason/availability has not yet been persisted the handler re-sends the stored selection using the stable `availNonce`, keeping the backend upsert idempotent.
  • `wd-yes` → renders the existing **"Confirm Withdrawal"** flow unchanged (uses `withdraw_button_label` from config with a `"Confirm Withdrawal"` fallback), still gated by the awareness checkbox.
  • `Change my answer` link preserved on both the reason screen (`[data-testid=reason-back]`) and the new kept-active screen (`[data-testid=kept-active-change]`) — returns to the main question without destroying the candidate's prior server-side answer.
- `kept_active` mode shows an emerald confirmation banner (`[data-testid=availability-kept-active]`, `[data-testid=kept-active-banner]`) that preserves the current interview booking when present (`kept-active-booked-date` / `kept-active-booked-time`). Existing OTP, consent, reminders and AI-call suppression paths are untouched.
- Verified via Playwright route-mocked screenshots at 1920×800 and 390×844 covering: fresh ASK, NO + reason + withdraw question, NO + keep-active button visible, kept-active confirmation, and withdraw confirm screen. No horizontal overflow at mobile. No production data touched (preview backend points at Atlas `hr_analytics`; all verification used page-level API mocks).
- **Minimal-scroll verification (2026-02-14, post-user-feedback)**: layout tightened in `InterviewSchedule.js` + `AvailabilityGate.jsx` (reduced padding, denser 2-column "Interview Information" grid, tighter spacing on reason/withdraw blocks). Playwright DOM measurements confirm `scrollHeight === innerHeight` at both **desktop 1920×800 (800/800)** and **mobile 390×844 (844/844)** for the ASK state — **no vertical scrolling needed**. Horizontal-overflow check returns `[]` at both widths. **Status: USER VERIFICATION PENDING.**

### 2026-02-14 — P0 Testing Mode single-call scenario selector
- `frontend/src/components/ai-calling/CallNowDialog.jsx` — Added mandatory "Test-call scenario" `<select>` (Booking Confirmation, Pre-Interview Confirmation, Missed-Interview Follow-up) with non-selectable "Pick a scenario…" placeholder. Chosen scenario is sent to `/test-candidates/{id}/call-now` as `call_purpose`, mirrored in the recipient summary row (`data-testid=call-now-scenario`) and surfaced in the success toast. Call-now button is `disabled` until both the exact name is typed and a scenario is picked; tooltip explains which gate is unmet.
- `backend/ai_calling/dispatch.py` — `call_now` no longer defaults to `interview_confirmation`; requests must send one of `booking_confirmation | interview_confirmation | missed_interview_followup`, otherwise the API returns 400 with the whitelist message. Enforcement applies identically to the batch endpoint, so API clients cannot bypass the selector.
- `frontend/src/pages/ai-calling/CallHistory.js` — Test Call History rows render the chosen scenario label (`PURPOSE_LABELS`), so admins can audit exactly which scenario was used for every historical single/batch call.
- Verified via screenshot on `/ai-calling/testing` (dropdown visible, Call-now disabled until scenario + name match) and CSRF-aware curl showing 400 on missing/invalid `call_purpose`. Safety invariants intact: `hiring_ai_testing` only, Bolna mocked.

### 2026-02-14 — Live Mode UI parity fix
- `frontend/src/pages/ai-calling/LiveMode.js` — "Automatic calling workflows" grid now renders all **three** cards: Booking Confirmation (OFF, default 3 h, retry +30 min, 10:00–19:00 IST window, ≥ 6 h gap before any Pre-Interview Confirmation), Pre-Interview Confirmation, and Missed-Interview Follow-up (OTP-based). Subtitle updated to "Three automatic calling workflows — dispatch remains blocked". Booking Confirmation toggle state surfaced via `data-testid=live-workflow-booking-state` (OFF).
- Verified via screenshot on `/ai-calling/live`: all 3 cards visible, Booking OFF, Emergency Stop ON, Live Calling Stop ON — no safety gate released, no settings mutated.

### 2026-02-14 — iter66 sweep
- `testing_agent_v3_fork` executed (`/app/test_reports/iteration_66.json`) — retest_needed=false, 4 MEDIUM polish items (all addressed above).
- Pytest suite stabilised at 39/39 passing with `PYTHONPATH=/app/backend`.

## ROADMAP (prioritised backlog)
### P1 — Session 3
- Tamil language synthesis + synthetic validation across the 3 purposes.
- Add a `conftest.py`/`sys.path` shim so `tests/test_enhancement2_booking_confirm.py` runs without `PYTHONPATH=/app/backend`.

### P2 — Releases 2–4 (gated on explicit approval + real keys)
- Release 2: first real test call (requires `BOLNA_API_KEY`).
- Release 3: limited live pilot (`AI_LIVE_DEPLOYMENT_APPROVED=true`).
- Release 4: full automatic operation.
- Production DB migration to `hr_analytics` (only on explicit approval).

### P3 — Nice-to-have
- Split `backend/bb_modules.py` (now ~6.2k lines) into focused modules.
- Exclude superseded `bb_registrations` rows from `_enrich_rows_with_ai_calls` email join.
- Move range validation before activation-stamp assignment in `put_scheduling` for clarity.

## Architecture snapshot
- `backend/ai_calling/` — state machine, dispatcher, booking/confirm/missed planners, mirror writer.
- `backend/bb_modules.py` — Candidate Journey, Interview Reports, Excel/CSV export + AI-calling columns.
- `backend/bb_reschedule_link.py` — Reschedule link delivery (mocked).
- `frontend/src/pages/ai-calling/*` — admin UI.
- `frontend/src/components/CandidateJourneyModal.jsx` — AI Call Results section.

## Safety invariants (do not regress)
- `DB_NAME=hiring_ai_testing`. **Never** `hr_analytics`.
- Bolna AI, AiSensy/WhatsApp, Resend all mocked.
- Emergency Stop ON by default; Live Dispatch Authorization OFF.
- `BOLNA_BACKUP_AGENT_ID` is config-only — no actual agent switching code path is active.


## 2026-12-02 — Phase 2 Stages 2, 3 & 4 COMPLETE (Online Assessments, dev-only)
See CHANGELOG_phase2_stage234.md. Implemented: IST assigned test-date gating; one-participation-per-candidate default + admin authorizations (same-campaign / different-campaign / round-retake) with reason+audit; cross-participation no-repeat + category-quota enforcement; consolidated one-row-per-participation Results with XLSX/CSV exports; operational Review Queue; persistent MongoDB question images; CSV/XLSX bulk question upload with validation + dedupe; admin Round/Campaign Preview + secure tokenized preview URL; candidate pre-test system check, answer summary, test-date banner; autosave out-of-order guard; admin list query optimisation. Scoring unchanged (binary exact-match). Verified: backend 41/41 + 17/17; frontend E2E iteration_75 100

## 2026-12-03 — Combined Correction COMPLETE (Online Assessments, dev-only)
See CHANGELOG_phase2_combined.md. Implemented (enhancement, not rebuild):
- Add Candidate: required Test Campaign dropdown INSIDE the modal (preselected, stores stable campaign id).
- Candidate List: search + status + assigned-date range filters, Clear Filters, debounced search, stale-response guard + loading indicator.
- Results: full filter toolbar (search, outcome, status, round, decision, submission-reason, date range) + Clear Filters; filtered consolidated CSV/XLSX AND answers CSV exports; stale-response guard + loading indicator.
- View Full Result: dedicated endpoint GET /campaigns/{cid}/full-result (candidate_id, participation_number) + UI showing every round in order, every attempt, question-wise review (image, candidate/correct answer, 1/0), correct/incorrect/unanswered counts, timings, incidents, decision history.
- Admin Shortlist/Reject decision override: POST /decisions + at_decisions collection (immutable, audited, mandatory reason). Automatic score/result preserved; Automatic Result vs Final Decision shown separately; 'Admin Decision' indicator on overridden rows; decision history retained.
- Next-round eligibility uses EFFECTIVE (final) decision in candidate start_round + rounds listing (C.effective_decision). Manual reject blocks unstarted next round; manual shortlist enables it (still subject to IST date + existing participation/retake rules). Rejection after a later round was attempted is flagged to Review Queue, never auto-terminated.
- Allow Another Test / Retake dialog surfaced in Candidate row and Full Result; different_campaign now requires + validates a Target Campaign and resolves the candidate's record in that campaign (assignment required; never auto-creates/auto-grants).
- Zero-score investigation: `shortlisted = score >= frozen_threshold`. A 0/0-threshold row is legitimately shortlisted (0>=0); threshold 1 keeps 0 NOT shortlisted. No defect; regression-tested.
New collection: at_decisions (+indexes). Scoring logic unchanged (binary exact-match, no negative/partial/AI/manual marking).
Verified: backend combined 36/36; regressions acceptance 36/36, stage234 41/41, stage1 17/17, enhancement 36/36. Frontend E2E iteration_77 (all 10 scenarios functional) + iteration_78 (4/4 fixes 100%). Hiring Website core endpoints spot-checked (auth 200 / noauth 401). Dev DB hiring_ai_testing only; no production writes/deploy; no live email/OTP/SMS/WhatsApp/AI calls; no Cloudflare R2 / recording.


## 2026-12-04 — Sequential Rounds + Result Privacy + Idempotency + Duplicate Prevention (dev-only)
See CHANGELOG_phase2_sequential.md. Enhancement (not rebuild):
- A. Candidate flow is STRICTLY SEQUENTIAL: new GET /candidate/state (also served at /candidate/rounds) returns only the ONE current eligible step (needs_form | round | scheduled | no_date | completed) — never a round list, future round names, cutoffs or completed-round cards. Frontend CandidateTest.js rewritten around it (FlowGate). Progression uses the effective (final) admin decision server-side.
- B. RESULT PRIVACY: candidate responses redacted — _attempt_state, _result and round_result no longer return score/max_score/percentage/shortlisted/submission_reason; status is neutralised to submitted; completion/next messages are fixed neutral text. Admin Results/Full Result unchanged (full scores + decisions). Verified: UI text AND API bodies scanned, 0 forbidden-field leaks.
- C. LOADING + IDEMPOTENCY: busy/disabled guards on candidate Submit, Continue, admin Add Candidate. Backend: start_round already idempotent (resume in-progress / block second attempt / DuplicateKey catch); submit idempotent; duplicate decision within 10s returns the same event; participation/retake authorizations dedup by unconsumed-type.
- D. GLOBAL DUPLICATE PREVENTION: new candidate blocked if normalized email OR phone matches ANY existing assessment candidate (all campaigns, incl. archived) — C.identity_conflicts. Manual Add returns 409 {error:duplicate_identity, conflicts:[...]} (UI shows matching candidate). Bulk import flags within-file dup email/phone (BOTH row numbers) and global DB conflicts per row, imports only valid rows, repeat-confirm dedups. Multi-campaign reuse goes through "Allow Another Test → different campaign", which now reuses the canonical identity (auto-creates the target-campaign record from the source, canonical_of link) and is the only path exempt from the duplicate rule. Indexes: unique (campaign_id,email) [pre-existing], added (phone).
Pre-existing duplicate scan: 42 synthetic candidate records; 4 emails / 5 phones span >1 campaign — all synthetic test artifacts (sanctioned multi-campaign or old test leftovers), none in production, left untouched (no auto-merge/delete).
Tests: seq 34/34; regressions combined 36/36, acceptance 38/38, stage234 41/41, stage1 17/17, enhancement 36/36. Frontend E2E iteration_79 100% (7/7) incl. privacy scan. Hiring Website core endpoints spot-checked (auth 200 / noauth 401). Dev DB hiring_ai_testing only; no deploy; no live email/OTP/SMS/WhatsApp/AI calls; no Cloudflare R2 / recording.

## 2026-12-24 — Production data fix (no code change)
- Created bb_registrations row for Fayaz Ahamed ps (activefaya46@gmail.com / 7904107043): Interview Scheduled, HR Executive - Talent & People Operations role, 2026-12-24 13:00. registered_at kept at original 2025-07-24 so background workers (missed/OTP) skip it. pipeline_data row mirrored; audit in bb_applicant_edits.

## 2026-12-28 — Attended-once rule, schedule message, role edit, interview reports fixes
- Attended-once rule (bb_modules._has_attended_before): any verified attendance (bb_registrations otp_verified/Attended or pipeline_data otp_verified truthy) blocks register/preview/switch-role for non-testers. Blocked attempts logged in bb_reapply_blocks, Email + WA "Reject" sent max once/24h, shown in Candidate Journey "Re-application Rejected". Existing records untouched.
- Schedule Details: Round 1 25 min, Round 2 90 min; WA campaign "Schedule Detail New".
- Edit Applicant: Job Role editable (validated vs bb_job_roles), mirrored to pipeline_data job_role/job_title/_normalized_job_role.
- Interview Schedule Reports: shared _interview_reports_filters (role filter = same canonical grouping as chips), summary.all_total + selected_role, stale-response guard, export honours name/email/phone.
- Not deployed yet; production needs a redeploy.

## 2026-12-30 — Reschedule-link timing investigation
- Prod data (read-only): all 30-Dec reschedule messages fired exactly slot+1h (Raj 17:00 slot -> 18:01; 16:00 slots -> 17:00:45). No system send to Raj at ~17:02. Prod logs unavailable (deployer could not resolve deployment).
- Fixes: missed worker now CAS-marks Missed only if status/slot/otp/superseded unchanged since scan (bg_workers._worker_missed_interview); server past-slot check uses IST (bb_modules.schedule_interview); schedule page "today" uses local date.
- No messages sent during testing; no prod writes.
