# Team Score Enhancement — Stage 4 (Comparison + dynamic import/export + polish)
Date: 2026-12-08 | DB: hiring_ai_testing (dev only; production hr_analytics untouched)

## 1. Multi-employee comparison popup
`ComparisonModal` in `frontend/src/pages/TeamScore.js`, wired to "Compare Selected" (≥2 rows).
- Summary cards per employee (avg %, total, recorded rounds), add/remove employees inside popup (min 2).
- Union-of-recorded-rounds logic (backend `/compare`): rounds nobody recorded are omitted; N/A for missing, real 0 kept as 0; inactive/archived rounds with historical scores included and tagged.
- Raw Scores vs Normalized % toggle; per-round bar chart (N/A = no bar, gap marker; real 0 = labelled bar); detailed comparison table + average row.
- Overall ranking shown ONLY when all selected share identical recorded-round sets; otherwise a "different coverage — ranking omitted" note.

## 2. Dynamic CSV/XLSX export (`_collect_export_rows` rewritten)
- Columns: base employee cols + ACTIVE custom-field columns + ACTIVE round columns (`Round(max)`), scores read from the new per-round-id `scores` model (legacy `round_scores` fallback), formatted `score/max (pct%)`, `N/A` when unrecorded.
- `?historical=1` includes inactive/archived fields & rounds (tagged). `?template=1` returns headers-only active template.
- Spreadsheet formula-injection protection: any cell starting with = + - @ tab/CR is prefixed with `'` (verified `=HYPERLINK(1)` → `'=HYPERLINK(1)`).
- Import: `preview` param coerced to int on direct calls; existing workbook import (header auto-detect, round auto-create, unnamed-row review, import_key dedupe, score clamping to max) retained. Per-round-id score audit on import and dynamic custom-field import remain future items (documented).

## 3. Baseline import/export test failures — RESOLVED
- `test_export_active_inactive_separation`: stale test (expected Name at col 0; `Team` is now col A). Updated test to read the Name column at index 1. Export behaviour unchanged.
- `test_import_creates_missing_rounds_and_splits_status`: root cause = endpoint `preview: int = Query(0)` default is a truthy Query object when the function is called directly in tests → dry-run branch returned `{preview:True}` without `success`. Fixed by coercing non-int `preview` to 0. 
- `test_iter133_team_score.py` now: **6 passed, 0 failed**.

## 4. Polish (verified by E2E)
First five frozen columns Select/Status/Actions/Team/Name (Actions 3rd) hold on horizontal scroll; detail popup, dynamic Add/Edit, Configure Fields, Rounds lifecycle, filters & pagination all working.

## Tests
- testing_agent Stage 4 frontend E2E (`/app/test_reports/iteration_85.json`): all flows PASS, 0 bugs. EXACT spec example verified: Emp1(R1,R2,R4) vs Emp2(R1,R2,R3), neither R5 → comparison shows R1–R4, R5 omitted, Emp1 R3=N/A, Emp2 R4=N/A; real 0 shown as 0/20 (0%); no-ranking on differing coverage, ranking on identical coverage; add/remove employees; inactive round with history retained; CSV/XLSX download with custom+round columns.
- Backend: `test_iter133_team_score.py` 6/6 pass; dynamic export + formula guard verified via curl; `/compare` union logic verified.
- Hiring Website smoke: assess/admin dashboard 200, no backend tracebacks. Changes isolated to team_score module.

## Clean dev state
10 sample employees, 6 active custom fields, 5 active rounds (R1 10 / R2 20 / R3 30 / R4 40 / R5 20). All sample docs tagged `sample:true`, removable via /dev/clear-sample.

## Status
Stages 1–4 complete. No production changes. Awaiting approval before any deployment.
