# Labelling Plan

Version 1.1, 11 December 2026.

**Status:** every window in both parts now has a complete label set produced by Claude following guideline v1.0
(`annotator = CLAUDE`; `ami-labels/`, `mock/`). The team work below is now (1) **review**: each member checks the
`CLAUDE` labels in their assigned series/scenarios and appends their initials, and (2) **double annotation**: the
double-annotation set is labelled independently by HA and KKR from blank copies, and agreement is measured
between those two files only (never against the `CLAUDE` labels).

## Assignments

| Part | Hooria Ali (HA) | Kamran Khan Rahuja (KKR) | Both independently (double annotation) |
|---|---|---|---|
| AMI subset (16 meetings) | ES2002 b–d, IS1009 b–d | ES2008 b–d, TS3005 b–d | ES2002a, ES2008a, IS1009a, TS3005a (4/16 = 25%) |
| Mock scenarios (30 meetings) | S1, S2, S5, S7 (except double set) | S3, S4, S6, S8 (except double set) | S2 (all 4) and S6 M1–M2 (6/30 = 20%) |

Double-annotated meetings are labelled in separate copies (`<file>.HA.csv`, `<file>.KKR.csv`) and not discussed
until both are finished. Blank copies and instructions are in `double-annotation/`
(created by `scripts/build_double_annotation.py`).

## Order of work

1. **Pilot (day 1–2).** Both label ES2002a and S1-M1 (once recorded). Run the agreement script, discuss every
   difference, update the guideline to v1.0.
2. **AMI subset (week 1–3).** In each `<series>_utterances.csv`, filter `label_this = yes`; fill `is_decision`,
   `decision_id`, `linked_decision_id`, `update_type`, `status`, `annotator`, `notes`. Then fill `owner`,
   `deadline`, `reason`, `dependencies`, `linked_decision_id`, `update_type`, `status` in
   `<series>_decisions.csv`, and confirm owners in `<series>_actions.csv`.
3. **Mock meetings (after recording and transcript correction).** Export with
   `scripts/export_annotation_template.py`; label every row (mock meetings are short).
4. **Agreement and adjudication.**
   ```powershell
   .\.venv\Scripts\python.exe scripts\annotation_agreement.py ES2002a.HA.csv ES2002a.KKR.csv `
     --key utterance_key --disagreements work\labelling\ES2002a_disagreements.csv
   ```
   Report kappa and exact agreement as measured; fill the `final` column together; merge into the gold file.

## Volume check

| Part | Windows to label | Of which AMI decision-linked |
|---|---|---|
| AMI subset | 2,066 | 209 |
| Mock (estimate: 30 meetings × ~120 segments) | ≈ 3,600 | ≈ 51 decisions + updates |
| **Total** | **≈ 5,600** (target ≥ 1,500) | |

Time estimate: about 250–300 windows per hour once practised; AMI subset ≈ 8 hours per annotator plus the double set.

## Tracking

| Meeting | Annotator | Started | Finished | Double? | Agreement run | Adjudicated |
|---|---|---|---|---|---|---|
| ES2002a | HA + KKR | | | yes | | |
