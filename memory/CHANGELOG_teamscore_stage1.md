# Team Score Enhancement — Stage 1 (Backend Foundation)
Date: 2026-12-08 | DB: hiring_ai_testing (dev only, production hr_analytics untouched)

## Scope delivered (backend, additive & non-destructive)
File: `backend/team_score.py` (extended; legacy `round_scores` by-name map left intact).
New collections: `ts_field_defs`, `ts_score_audit`, `ts_config_history`.
New per-round-id scores live under `ts_employees.scores` (keyed by round `_id`).

### Dynamic fields (`/api/team-score/fields*`)
- GET /fields?status=active|inactive|archived|non_archived|all
- POST /fields (11 types: text, multiline, number, date, email, phone, url, dropdown, multiselect, yesno, checkbox)
- PUT /fields/{field_id} (label/required/order/options; type-change blocked when values exist unless compatible text<->multiline → 409)
- POST /fields/{id}/status (active/inactive/archived = activate/deactivate/archive/restore)
- POST /fields/{id}/duplicate, POST /fields/reorder
- Stable `field_id` (slug, unique). Soft-delete only; historical values preserved.

### Rounds lifecycle + versioned max score (`/api/team-score/rounds*`)
- Enhanced create/list/update (status, display_order, description, versions[]).
- POST /rounds/{id}/status, /duplicate, /max-score ; POST /rounds/reorder
- Versioning: changing max when recorded scores exist → new version; historical scores keep their own version+max snapshot (verified 18/20 stays 18/20 after max→30).

### Scores + audit (`/api/team-score/employees/{id}/*`)
- PUT /employees/{id}/scores {round_id, score|null, reason}
  - null vs 0 distinct; 0 is valid; score>max rejected (400); mandatory reason on change of existing score.
- GET /employees/{id}/score-history (ts_score_audit: prev/new score+max, editor, reason, kind initial|correction)
- GET /employees/{id} (detail: custom_fields, round_scores_detail with %, analytics)

### Comparison (`/api/team-score/compare?employee_ids=a,b,c`)
- Union of rounds with ≥1 recorded score among selected; rounds nobody recorded are omitted.
- Missing=N/A (null), real 0 preserved; raw score+max and percentage per cell.
- `comparable` true only when all selected share identical recorded-round sets → ranking by avg %, else ranking withheld.

### Config history + dev sample data
- GET /config-history?entity=&entity_id=
- POST /dev/seed-sample & /dev/clear-sample — guarded by `_assert_dev_db()` (only runs on hiring_ai_testing); all sample docs tagged `sample:true`, safely removable.

## Tests
- Full live curl E2E on preview API: seed, field lifecycle, type-change 409, round versioning, score audit+reason+max validation, comparison union (R1–R4 incl, R5 omitted, N/A vs 0), comparable ranking. All passed.
- Regression: existing `test_iter133_team_score.py` → 4 pass; 2 import/export failures are PRE-EXISTING on HEAD (not introduced by this stage).

## Current dev dataset
6 active custom fields, 5 rounds, 10 sample employees (emails @blubridge.dev).

## Next (Stage 2, pending approval)
Main table redesign (5 fixed sticky columns Select/Status/Actions/Team/Name), Configure Fields UI, dynamic Add/Edit Employee form.
