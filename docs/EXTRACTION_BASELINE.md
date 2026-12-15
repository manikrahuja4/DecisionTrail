# Extraction baseline and owner identification results

Version 1.0, 12 December 2026. Covers FYP-I Gantt rows 9 and 10. The fine-tuning comparison for row 11 is added in §4 once training finishes.

All results come from real local inference on this laptop. It has an i7-10th-gen H CPU, 16 GB RAM and a Quadro T1000 4 GB GPU, and runs Ollama 0.40.21. Nothing was sent to a hosted service.

## 1. Setup

| Item | Value |
|---|---|
| Model | `qwen2.5:1.5b` (Ollama, 4-bit, fully on the GPU, about 1.4–1.9 GB VRAM), temperature 0 |
| Prompt | The app's own extraction prompt (`backend/app/extraction.py`) with the JSON-schema constrained output, plus the meeting date so relative deadlines can be resolved. |
| Input | Consecutive chunks of 40 utterances with speaker names. AMI speakers are given as their roles: Project Manager, Industrial Designer, User Interface Designer and Marketing Expert. |
| Data | AMI labelled subset: 16 meetings, 14,908 utterances and 104 evidence-backed decisions. Mock meetings: 30 meetings, 521 utterances and 51 decisions. |
| Gold labels | `docs/dataset/ami-labels/` and `docs/dataset/mock/`, labelled with annotator CLAUDE. They have **not yet been reviewed by the team**, and the numbers may change after review. |
| Runner | `scripts/run_extraction_baseline.py`. Raw predictions are in `outputs/extraction/qwen2.5_1.5b/predictions_chunk40.jsonl` and scores in `scores_chunk40.json`. |

Six AMI decisions come only from AMI's abstractive summaries and have no utterance to cite. They are excluded from scoring. For the mock meetings, only utterances that **make** a decision count as gold decision utterances. Updates to an earlier decision belong to cross-meeting linking, which is FYP-II work.

### Metrics

- **Utterance P/R/F1.** Is the utterance cited as decision evidence?
  - AMI is scored only on the 2,066 selected windows, because the rest were not labelled.
  - Mock is scored on every utterance.
- **Decision recall.** A gold decision counts as found when a prediction cites any of its evidence utterances.
- **Decision precision.** The share of predictions that cite any gold decision utterance.
- **Owner and deadline accuracy.** Measured on found decisions, with null and Unassigned treated as equal.

## 2. Prompted extraction baseline (row 9)

| Set | Utt. P | Utt. R | Utt. F1 | Dec. recall | Dec. precision | Owner acc. | Deadline acc. | Gold / predicted |
|---|---|---|---|---|---|---|---|---|
| AMI all | 0.098 | 0.188 | 0.129 | 0.260 | 0.022 | 0.185 | 1.000* | 104 / 1,701 |
| AMI validation (ES2002) | 0.112 | 0.224 | 0.149 | 0.231 | 0.015 | 0.167 | 1.000* | 26 / 456 |
| Mock all | 0.233 | 0.619 | 0.339 | 0.745 | 0.289 | 0.158 | 0.474 | 51 / 149 |
| Mock test (S3, S8) | 0.273 | 0.522 | 0.359 | 0.667 | 0.312 | 0.125 | 0.500 | 12 / 32 |
| Mock validation (S6) | 0.400 | 0.727 | 0.516 | 0.833 | 0.444 | 0.200 | 0.400 | 6 / 9 |

\* AMI meetings have almost no deadlines, so predicting null is trivially correct. This number is not evidence of deadline skill.

**Reliability and speed**

- 15 of the 381 AMI chunks (3.9%) failed because the model cited segment IDs that do not exist. The app's evidence check rejects these, so they are counted as zero predictions. No mock chunk failed.
- The median time per chunk was 8.1 s. Four chunks ran into the 300 s timeout because the model kept generating.

**What the baseline shows**

1. **Over-prediction on real speech.** On AMI the model proposes about 16 decisions for every real one, so decision precision is 2%. Spontaneous design discussion ("maybe we could...", "I think...") is mistaken for decisions.
2. **Better on clear, scripted dialogue.** The mock meetings state decisions explicitly, so recall reaches 0.75, but most predictions are still wrong (precision 0.29).
3. **Owners are almost never named.** Despite the prompt's first-person rule, the model returns a null owner for most decisions, so owner accuracy is 16–19%.
4. **Hallucinated evidence.** About 4% of AMI chunks cite segments that do not exist. The app's evidence check is necessary.

## 3. Rule-based owner identification (row 10)

`backend/app/owners.py` applies the owner rules from the proposal (Table 4) to each gold decision's evidence and the next three turns:

1. a named person who is addressed and then accepts;
2. a person named in the third person;
3. a first-person commitment;
4. an unnamed request followed by acceptance;
5. otherwise Unassigned.

It only picks names of people present in the meeting, so it cannot invent an owner. The script is `scripts/evaluate_owner_rules.py` and the output is `outputs/owner_rules.json`.

| Set | Accuracy | Named owners | Unassigned |
|---|---|---|---|
| Mock all | **0.961** (49/51) | 0.953 (41/43) | 1.000 (8/8) |
| Mock test (S3, S8) | 1.000 (12/12) | | |
| Mock validation (S6) | 0.667 (4/6) | | |
| AMI all | 0.269 (28/104) | **0.000 (0/76)** | 1.000 (28/28) |

**How the rules were developed.** The addressed-and-accepts rule was added after looking at errors on the train scenarios S1, S2 and S4. The validation (S6) and test (S3, S8) meetings were not used to tune the rules.

**Caveats**

- The mock dialogue was scripted by the same author as the rules (CLAUDE), so its wording matches the rules better than natural speech would.
- **AMI named owners are not stated in the dialogue.** 64 of the 104 AMI owners were inferred from role responsibility (for example, the Industrial Designer owns the components). AMI speakers address each other as "you", not by name. A pure text rule therefore cannot recover them. This needs either speaker-role mapping (a role's area of responsibility) or a model.

**Rules compared with the LLM.** On mock meetings the rules reach 0.96 owner accuracy against 0.16 for the prompted 1.5B model. For explicit assignments, transparent rules are both more accurate and explainable. The LLM is needed only for implicit cases.

## 4. QLoRA fine-tuning (row 11)

Held-out meetings: AMI ES2002 (validation) and mock S3, S6 and S8. These scenarios and series never appear in the training data. Both models use the same 20-utterance chunks.

Training setup:
- Qwen2.5-1.5B-Instruct in 4-bit NF4 with LoRA r=16 (18.5M trainable parameters).
- 2 epochs over 160 chunks: 71 with decisions and 89 without.
- Learning rate 2e-4 with a cosine schedule; effective batch 8.

| Model (20-utterance chunks) | AMI ES2002 utt. F1 | Dec. recall | Dec. precision | Owner acc. | Mock held-out utt. F1 | Dec. recall | Dec. precision | Owner acc. |
|---|---|---|---|---|---|---|---|---|
| qwen2.5:1.5b prompted | 0.178 | 0.346 | 0.029 (487 predicted / 26 gold) | 0.333 | 0.383 | 0.611 | 0.310 | 0.182 |
| Qwen2.5-1.5B + QLoRA | *training in progress* | | | | | | | |

## Reproduce

```powershell
ollama pull qwen2.5:1.5b
.\.venv\Scripts\python scripts\run_extraction_baseline.py --model qwen2.5:1.5b --dataset all
.\.venv\Scripts\python scripts\evaluate_owner_rules.py
```
