# Team Score — Correction Pass (iter181)
Date: 2026-12-08 | DB: hiring_ai_testing (dev only; production hr_analytics untouched)

## Import root cause (investigated)
The importer mapped columns only to BASE fields and treated everything else as a round, writing numeric values into the **legacy `round_scores` map (by round name)**. It never populated **custom fields** (`ts_field_defs`) nor the **versioned per-round-id `ts_employees.scores`** that the table/detail/comparison/export read from → imported round scores & custom fields appeared blank.

## Delivered & tested (testing_agent iteration_86.json, 0 bugs)
1. **Import fixed** (`import_team_scores`):
   - Active custom-field columns resolve by label → stable `field_id`, validated by type, stored in `custom_fields` (merged on re-import to preserve prior values).
   - Round scores now also written to the **versioned `scores` model** (resolve round name→id, snapshot current version+max). Real 0 preserved; blank stays missing (not 0); scores above max still clamped on legacy path (documented).
   - **Audit event per imported score change** (prev/new, editor, reason "Imported from spreadsheet (<file>)", kind initial|correction) → visible in Single Employee → Round Scores history.
   - Prior `scores`/`custom_fields` preserved across re-import (ReplaceOne no longer wipes them).
2. **Total Score removed** from main table, employee detail Overview, and comparison cards/modal; export already had no Total. Avg % retained (clearly labelled, recorded-only).
3. **Compare Selected contrast** fixed (disabled = readable light grey; enabled = dark/white) — verified in real browser.
4. **Show in Table (YES/NO)** per custom field: backend `show_in_table` (default true, backward-compatible) on create/update/duplicate/public; Configure Fields row toggle + editor checkbox; main table shows only `show_in_table` fields while Add/Edit, detail and exports keep all active fields.

## Regression
`test_iter133_team_score.py`: 6 passed / 0 failed. Dev state clean: 10 sample employees, 6 active custom fields, 5 rounds.

## DEFERRED (not built this pass — budget/scope; need approval + more credits)
- **Round attendance-date tracking** (§9–§13): per-round `Require Attendance Date`, config versioning on toggle, `Round Date | Round Score` column ordering across table/detail/import/export, Add/Edit date picker, historical N/A. (Largest remaining item.)
- **Interactive import preview/confirm UI** (§20): row-level error report screen, explicit update-mode with mandatory reason prompt, proposed-create/update diff, idempotent confirmation. (Backend already audits imported changes and does not silently create unknown rounds into the scores model.)
- Full §23 backend matrix & §24 E2E scenarios A–H (ran focused coverage of delivered items only).

Estimated additional effort for the deferred items: a further dedicated pass (attendance-date suite is the bulk). Awaiting approval before continuing or deploying.
