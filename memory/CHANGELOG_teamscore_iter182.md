# Team Score — iter182: Per-Round Attendance Date Tracking (dev only)

Date: 2026-12-08 · DB: hiring_ai_testing (production hr_analytics untouched · no deploy)

## Scope
Added optional per-round "Require Attendance Date" to the Team Score module.
Nothing else was rebuilt. All prior Team Score behaviour preserved.

## Backend (`backend/team_score.py`)
- `RoundIn.require_attendance_date: Optional[bool]`.
- `create_round`: persists `require_attendance_date` on the round doc and inside
  the version-1 snapshot.
- New helpers: `_coerce_date` (non-raising, YYYY-MM-DD / DD-MM-YYYY, no tz shift),
  `_parse_attendance_date` (raising, for API paths), `_round_current_req_date`.
- `_apply_round_config(r, new_max, new_req_date, editor)`: unified versioning for
  max-score AND/OR attendance-date changes. Creates ONE coherent new version when
  recorded scores exist (historical scores keep their own version/max/date),
  else edits the current version in place. `_apply_max_score` now wraps it.
- `update_round`: versions when max OR attendance-date requirement changes.
- `_round_public`: exposes `require_attendance_date` (current version).
- Score model entry gains optional `attendance_date`. `_apply_score` and
  `PUT /employees/{id}/scores` enforce the rule: a recorded score (incl. 0)
  under a date-required round needs a valid date; blank score needs none;
  score unchanged + no new date preserves the existing date; invalid date → 400;
  changing an existing score/date requires a reason. Audit now records
  `prev_attendance_date` / `new_attendance_date`.
- Export (`_collect_export_rows`): for date-required rounds emits
  `"<Round> Date (YYYY-MM-DD)"` immediately BEFORE the score column; date cell
  shows DD-MM-YYYY or N/A. No Total Score. Formula-injection guard retained.
- Import: recognizes `"<Round> Date"` columns and `"<Round>(max)"` score columns,
  resolving both to the actual round (strips a trailing `(...)`). Attaches the
  date to the matching score, validates calendar dates (row-level error on
  invalid/missing-required), preserves zero vs missing, audits imported changes.
  Unknown `"<X> Date"` headers are NOT auto-created as rounds.
- `GET /employees/{id}` detail and `GET /compare` return `attendance_date` +
  `require_attendance_date` per round.

## Frontend (`frontend/src/pages/TeamScore.js`)
- Rounds modal: "Require Attendance Date" checkbox (`ts-round-reqdate`) + help
  text; amber "Date" badge in the list; edit loads current value.
- Add/Edit Employee: when a date-required round is selected in a score row, a
  native date input (`ts-emp-score-date-<i>`) appears next to the score; client
  validates the required date; existing dates preserved.
- Main table: date column (`ts-th-round-date-<id>` / `ts-cell-..-round-date-..`)
  rendered immediately BEFORE the score column for date-required rounds only.
  Five frozen columns unchanged (Select, Status, Actions, Team, Name).
- Employee detail Round Scores: shows attendance date (`ts-detail-date-<id>`).
- Comparison detailed table: shows the date under the score when present.

## CSS (`frontend/src/index.css`)
- Fixed a pre-existing global remap `.app-shell .text-white{color:#1a2332}` that
  made solid-coloured button labels (Compare Selected / Add Employee / Add Round)
  unreadable. Added a higher-specificity `:not(:disabled)` exception so enabled
  solid buttons keep white labels while disabled buttons keep dark-on-light.

## Testing
- Backend curl E2E: round ON rejects score w/o date; score=0 WITH date accepted;
  detail/export/CSV+XLSX import round-trip correct; ON→OFF with existing scores
  creates v2 keeping v1+date; re-enable → v3.
- Backend regression `test_iter133_team_score.py`: 6 passed.
- Frontend E2E (testing agent): iter87 scenarios A–E pass; iter89 Compare-Selected
  contrast PASS in both states (100%). No test data left behind.

## Known limitations
- Interactive import preview/confirm UI intentionally NOT built (per request).
- Disabled Compare button label renders #1a2332 (readable) rather than the muted
  slate-500 Tailwind intended, due to the global theme remap — cosmetic only.
