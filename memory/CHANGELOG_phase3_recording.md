# Phase 3 — Mandatory Recording + Cloudflare R2 + Admin Playback (2026-12-04, dev only)

Enhancement to the existing assessment module. NOT a rebuild. Dev DB `hiring_ai_testing` only.
No production deploy, no real candidates recorded, no live email/OTP/SMS/WhatsApp/AI calls.
Feature is FAIL-CLOSED: `RECORDING_ENABLED` default **false**; left false after testing.

## Code
- `backend/assessments/recording.py` (new): R2 S3-compatible provider (boto3) with a sanctioned
  mock mode (`R2_MOCK`) for creds-free tests; `at_recordings` model + lifecycle; candidate endpoints
  (`/candidate/recording/config|consent|session|{sid}/chunk|finalize|abandon|interrupt`); admin
  endpoints (`/campaigns/{cid}/recordings`, `/recordings/{id}/playback-url|download`, `/recordings/status`).
  Statuses: PENDING/READY/RECORDING/UPLOADING/COMPLETE/PARTIAL/FAILED/ABANDONED/EXPIRED/DELETED.
  Object keys server-generated: `assessments/{campaign}/{participation}/{round}/{session}/{screen|camera}/chunk_*.webm`.
  Admin playback uses short-lived (600s) presigned GET URLs; every play/download audited to `at_recording_access_log`.
- `backend/assessments/candidate.py`: `start_round` now calls `enforce_recording_for_start` BEFORE the form
  check (fail-closed when enabled) and `link_session_to_attempt` after atomic attempt creation. No-op when disabled.
- `backend/assessments/__init__.py`: registers recording routes + exports `RECORDING_ENABLED`, `recording_status`.
- `backend/assessments/common.py`: `at_recordings` indexes (session, candidate+round+status, campaign+participation, attempt, retention).
- `frontend/CandidateTest.js`: `RecordingGate` (consent + getDisplayMedia + getUserMedia[video+audio] + MediaRecorder
  5s-timeslice chunk upload) shown BEFORE the form when enabled; `useRecordingController` keeps capture alive across
  phases and stops/finalizes on completion; screen-track `onended` reports an interruption.
- `frontend/AssessmentsHub.js`: `RecordingsPanel` in Results → View Full Result (per-attempt Screen + Camera/Mic,
  status/size/segments/retention, Play/Download, capture incidents).

## Env vars (backend-only)
`RECORDING_ENABLED` (default false), `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ACCOUNT_ID`
(secure secrets store), `R2_BUCKET_NAME=blubridge-assessment-recordings-dev`, `R2_RECORDING_RETENTION_DAYS=90`,
`RECORDING_INTERRUPTION_GRACE_SECONDS=5`. `R2_MOCK` for tests only.

## Tests
- `tests/test_assessments_recording.py`: **25/25** against BOTH mock AND the real dev R2 bucket (fail-closed gate;
  consent required; all 3 permissions mandatory; session; real chunked uploads; idempotent chunk; attempt linking;
  finalize COMPLETE; camera audio_present; retention deadline; interrupt incident; admin grouped list;
  real presigned playback+download; audit; candidate blocked from admin endpoints; abandon without consuming attempt).
- Direct boto3 Stage-C probe: head_bucket, put, head, presigned GET integrity, delete — all OK on the real bucket.
- Regressions with flag OFF: seq 34/34, stage1 17/17 (normal candidate flow unaffected). combined/acceptance/
  stage234/enhancement unaffected (recording isolated + flag off).

## Known limitations / NOT done (blocked or out of scope)
- Real-BROWSER capture E2E (getDisplayMedia permission prompt) cannot be driven by the automated harness — the
  frontend components are implemented and compile, but a human must verify the actual browser permission flow.
- Direct browser→R2 uploads were NOT used; a backend upload proxy is used (no R2 secrets in the browser, no CORS).
  Document bandwidth/timeout implications for production (below).
- Test objects from the real-R2 run are tiny synthetic bytes under `assessments/...REC_Camp...`; they self-expire
  via the 90-day lifecycle.

## Production-readiness (REPORT ONLY — nothing deployed)
- Keep `RECORDING_ENABLED` unset/false until a production R2 bucket + creds are configured and approved; fail-closed.
- Provision a SEPARATE production bucket (private) + scoped token; set R2_* in production secrets. Do NOT reuse the dev bucket.
- Retention nuance: the R2 lifecycle deletes by OBJECT age (upload time); recording starts before the form and uploads
  over time, so object deletion may precede "90 days after attempt". `retention_deadline` is stored per recording; a
  reconciliation/cleanup job should mark EXPIRED/DELETED and the UI already hides Play/Download without segments.
  If exact attempt-end retention is required, adjust the lifecycle (needs approval) — flagged, not changed.
- Add a background reconciliation worker (object-exists vs status) and PARTIAL/FAILED alerting before a real pilot.
- Cost/bandwidth: estimate ~ (screen+camera) bitrate × duration × candidates; a 30-min dual-stream session at modest
  bitrate is on the order of a few hundred MB/candidate — validate against the R2 monthly allowance before pilot
  (billing alert is not a hard cap). Not guaranteed; measure in a pilot.
- Admin playback/download already: backend-verified admin identity, private objects, short-lived signed URLs, audit log.
- Deployment sequence: provision prod bucket → set prod secrets → deploy with RECORDING_ENABLED=false → smoke-test
  admin status → enable for a controlled pilot campaign → monitor → broaden. Rollback: set RECORDING_ENABLED=false
  (candidates proceed without recording gate; no data loss; existing recordings remain viewable).

## 2026-12-04 — Recording lifecycle bug fix (early-stop + stuck RECORDING)

Root cause
- Problem 1 (capture stops at instructions, test period missing, status COMPLETE): recording was
  only ever finalized from the Result screen's "Continue" button, and nothing protected against a
  MediaRecorder stopping mid-session. If the recorder stopped, capture ended silently and the later
  finalize still marked COMPLETE because some chunks existed — so the test interval was missing.
- Problem 2 (stuck in RECORDING): finalize only ran on that same "Continue" click; closing the tab
  left the backend session unfinalized forever and the admin panel showed that stale status.

Fixes — frontend (CandidateTest.js)
- One recording controller in the top-level component survives every phase change; recorders/streams
  held in a ref, never torn down on unmount/route change.
- Auto-heal: MediaRecorder.onstop re-creates the recorder if the session is live and tracks are live.
- Finalize moved to the authorized attempt-end (manual submit / timer expiry / inactivity / server-
  detected) in TestScreen.finalize; flushes final chunk (requestData) and awaits in-flight uploads
  before /finalize; idempotent.

Fixes — backend (recording.py)
- Verified finalize (_verify_and_status): HEADs every chunk in R2; COMPLETE only if all present,
  PARTIAL if some, FAILED if none/error; stores duration_ms + verified_chunks; never fabricates.
- reconcile_recordings(): closes sessions whose attempt is terminal/past deadline (verified finalize)
  or idle pre-test > RECORDING_STALE_MINUTES (default 15 → ABANDONED). Runs on admin recordings load;
  also POST /admin/recordings/reconcile.
- Anti-resurrection: chunk endpoint treats COMPLETE/PARTIAL as closed (409).
- Assembled playback: GET /admin/recordings/{id}/stream (inline) + /file (attachment) concatenate all
  WebM segments in order into one playable stream; audited; candidate tokens blocked.

Fixes — admin UI (AssessmentsHub RecordingsPanel)
- In-page player streams the whole assembled recording via backend proxy (cookie auth, no R2 CORS);
  shows real duration + verified/total segments, PARTIAL state, Play+Download for COMPLETE/PARTIAL,
  Refresh button.

Tests — test_assessments_recording.py: 35/35 on REAL dev R2 (adds reconcile-closes-finished-attempt,
reason+duration+verified, late-chunk 409, assembled stream order, file attachment, audit, candidate
blocked). Regressions flag-OFF: seq 34/34, stage1 17/17. RECORDING_ENABLED restored false in .env and
the tmpfs snapshot.

NOT verified (needs human): real interactive Chrome permission prompts and onstop auto-restart in a
real browser; media visibly spanning form→test — the automated harness cannot grant capture prompts.

## 2026-12-04 — Combined correction (perf, submit-lock, recording windows, logo, job role, slug, contrast)

Correction 1 — faster form Continue: after the registration form the candidate now goes
straight to the round Instructions (one state load, no intermediate "Start Round" hop); the
Continue button shows a loading state and is disabled against double-clicks; recording stays
active across the transition (gate runs before the form).

Correction 2 — faster submit + full action locking (CandidateTest.js): one idempotent submit
request; a SUBMITTING overlay ("Submitting your assessment…"); Submit, Keep going, Previous,
Next, option buttons and answer inputs all disabled once submission starts; Enter key blocked
during submit. Backend already atomic/idempotent — TESTED (jobrole_slug suite): duplicate submit
is a no-op, no duplicate scoring, answers frozen (409) after finalize, form submit idempotent.

Correction 3 — final recording lifecycle (CandidateTest.js + recording.py): recording is NO
LONGER stopped at submit. ResultScreen keeps capturing and then stops & finalizes THIS round's
session — 3s on the final thank-you page, or during a fixed 5s next-round continuation window
(not exam time; starts no timer). Continuing closes round N and the next round opens a fresh,
separate session via the recording gate. Per-round separate sessions + round-scoped R2 object
keys (assessments/{campaign}/{participation}/{round}/{session}/{type}/chunk_*) mean no segment is
shared across rounds. Backend reconciliation, verified COMPLETE/PARTIAL/FAILED, anti-resurrection
and assembled playback all retained — recording suite 35/35 on real R2. The 3s/5s timing is
front-end only and needs real-browser verification.

Correction 4 — BluBridge logo (/blubridge-logo.png) in the candidate Header (shown on permission,
form, instructions, test, next-round and thank-you screens) and on the login card.

Correction 5 — candidate Job Role (admin.py + AssessmentsHub.js): optional field on manual Add /
Edit, CSV & XLSX import, both sample templates (job_role column), candidate list (column + search +
?job_role filter) and results-consolidated (filter + existing Job Role export column). Validated
against the Hiring Website catalog (bb_job_roles, case-insensitive) — unrecognized roles raise a
row-specific error; blank is allowed; empty catalog accepts free text. TESTED 26/26.

Correction 6 — auto-generated campaign URL slug (admin.py + common.py + AssessmentsHub.js):
lowercase, hyphenated, uniqueness-checked; editable by admin; never silently changed on a name
edit; candidate public endpoints resolve a slug OR an ObjectId so {PUBLIC_BASE_URL}/assessment/{slug}
works while old ID links still work; Copy Link button + slug shown in the campaign form and list.
TESTED (slug generation, uniqueness, no-auto-change, admin edit, slug login, old-id compat).

Correction 7 — contrast: available-round chips are now solid indigo with white text and selected-
round labels are zinc-100 (was near-white on light). Candidate screens use dark-on-light.

Correction 11 — admin recordings now return + display the round name per group
("Round · Attempt #N"); the player streams all segments and shows real duration + verified/total
segments (covered by recording suite 35/35).

Tests: jobrole_slug 26/26, recording 35/35 (real R2), seq 34/34, stage1 17/17. Frontend compiles.
RECORDING_ENABLED restored to false (fail-closed) in .env and the tmpfs snapshot. Dev DB
hiring_ai_testing only; hr_analytics untouched; no deploy; no live messaging.

NOT verified in-tool: interactive Chrome capture of the candidate screens (logo, submit overlay,
3s/5s recording windows) — the automation browser is flagged as a bot by the app's analytics and
showed a persistent "Loading…"; recommend a manual Chrome pass.

## 2026-12-04 — Synchronized dual-video admin player + candidate logo

Synchronized viewer (AssessmentsHub.js `SyncPlayer` + recording.py):
- "▶ Watch Both Recordings" button per round/attempt group in Results → View Full Result →
  Recordings. Opens a modal with Screen (left) + Camera/Mic (right) and ONE shared control bar:
  Play Both, Pause Both, Restart, shared seek slider, time display, volume + mute, Fullscreen, Close.
- Alignment uses a single session-relative JS clock; each video's target = sharedTime − offset,
  where offsets come from `capture_start_ms` (added to `_rec_out`). Drift corrected only when >0.3s
  (no stutter). Out-of-range footage shows a "not available yet" overlay (no fabrication).
- Screen video always muted; camera carries audio; one shared volume/mute. Fullscreen shows both.
  Close pauses both, revokes blob URLs, cancels the rAF loop.
- Playback streams the backend-assembled webm (`/recordings/{id}/stream`, admin cookie auth, short-
  lived, audited); individual Download Screen / Download Camera+Mic preserved. No merging/transcoding.
- CRITICAL fix (found + verified by testing agent): Chrome MediaRecorder WebM has no Duration header
  so `video.duration===Infinity` → `primeDuration()` seeks to 1e101, waits for `durationchange`,
  resets to 0, recomputes the timeline. Verified on REAL media: durations 64.85/65.23s & 53.22/53.71s,
  Play Both advances both ~1s/s with max drift 0.09s, Pause freezes, Seek-50% jumps both, Restart
  resets, mute/volume hit camera only, Close unmounts. (iteration_81 ALL PASS.)
- admin_recordings now reads the authoritative `attempt_number` from the attempt doc and includes
  `round_name` so each round/attempt is a distinct, correctly-labelled group.

Candidate logo: replaced the `.png` with the approved `/blubridge-logo.webp` (147×23, exact asset
from hiring.blubrg.com, copied locally for reliable dev loading) in the candidate Header (all
journey screens) + login card; aspect ratio preserved (w-auto), alt "BluBridge Technologies".
Verified rendering in iteration_80 (naturalWidth 147, complete, no errors).

Tests: recording 35/35 (real R2, incl. the attempt-number/grouping change), frontend E2E
iteration_80 (logo + hub regressions + sync viewer mounts) and iteration_81 (real-media synchronized
playback ALL PASS). RECORDING_ENABLED restored OFF (fail-closed) in .env + tmpfs; code defaults OFF
when absent. Dev DB hiring_ai_testing only; hr_analytics untouched; no deploy; no live messaging.
Known limitation: real screen/camera/mic CAPTURE still needs a human (getDisplayMedia can't be granted
in automation); the 3s/5s capture windows from the prior correction remain manual-verify only.

## 2026-12-04 — Deploy fix: remove passlib, use bcrypt directly

Render deploy failed: `ModuleNotFoundError: No module named 'passlib'` — backend/assessments/common.py
imported passlib's CryptContext but passlib was not in the deployed commit's requirements.txt.
Fix: dropped passlib entirely; hash_password()/verify_password() now call bcrypt.hashpw / bcrypt.checkpw
directly (72-byte limit), and bcrypt==4.1.3 is already a committed+installed dependency. Behavior
preserved: bcrypt.checkpw verifies the existing passlib-generated `$2b$12$` hashes identically.
Verified by testing_agent (iteration_82): candidate login with a hash created by the OLD passlib code
succeeds, wrong password is rejected (401), admin login works, assessments hub + candidate list load
with no 5xx. Backend self-test jobrole_slug 26/26. No passlib import remains.
NOTE for deploy: the app deploys from GitHub — Save to GitHub then redeploy to pick up this fix.
RECORDING_ENABLED remains fail-closed (code defaults false when unset); ensure the production secret
is false/unset unless R2 is configured, else enabling it without storage would block candidates.
