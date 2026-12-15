# Double-annotation sheets

Blank label sheets for Hooria (`HA/`) and Kamran (`KKR/`). Both folders contain the same rows. Follow
`../ANNOTATION_GUIDELINE.md`.

**Work alone.** Until both of you have finished, do not open the other person's folder, `../ami-labels/`,
`../mock/` or `../MOCK_SCENARIOS.md`. They contain answers.

## How to fill them in

1. Start with `ES2002a` as the pilot. Compare and discuss it before doing the rest.
2. Label each series in meeting order (S2-M1, then S2-M2, and so on). Do not read ahead.
3. **AMI utterances:** label only rows with `label_this = yes`. The other rows are there for context.
   **Mock utterances:** label every row.
4. Put `yes` or `no` in `is_decision` on every row you label. Fill the other columns only when they apply.
5. **AMI decisions and actions:** the rows are AMI's own summary sentences. Fill only the blank columns. Use the
   `decision_id` values from the decisions sheet in the utterances sheet.
6. **Mock decisions:** number them yourself in order of first appearance, continuing across the scenario's
   meetings (`S2-D01`, `S2-D02`, ...). Put `owner` and `deadline` on every row that has a `decision_id`.
7. Save as CSV, keep the file name, and do not add, delete or edit the original rows.

Excel may change dates such as `2026-03-30` to its own format. Check that `deadline` still reads `YYYY-MM-DD` in
the saved file, for example by opening it in VS Code.

## Compare after both are finished

```powershell
.\.venv\Scripts\python.exe scripts\annotation_agreement.py `
  docs\dataset\double-annotation\HA\ES2002a_utterances.HA.csv `
  docs\dataset\double-annotation\KKR\ES2002a_utterances.KKR.csv `
  --disagreements work\labelling\ES2002a_disagreements.csv
```

For decisions sheets add `--key decision_id`; for actions sheets add `--key action_id`. Keep both original files
unchanged after comparing. If you number the same mock decision differently, align the IDs before judging
`decision_id` and `linked_decision_id` agreement.

`scripts/build_double_annotation.py` created these sheets. It never overwrites an existing one.
