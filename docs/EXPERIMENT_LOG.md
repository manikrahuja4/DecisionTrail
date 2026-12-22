# DecisionTrail experiment log

For the short list of numbers to quote, see [FYP1_RESULTS.md](FYP1_RESULTS.md).

This is the record of every model and method we tried, what happened, and what we learned from it. Failed attempts are included, because they explain why the project looks the way it does. Numbers are copied from saved result files; the file is named under each experiment.

**Last updated:** 17 December 2026

## The journey in short

1. We started with a small ready-made language model (Qwen2.5-1.5B). It found some decisions but reported far too many false ones.
2. Better instructions and a bigger model (3B) helped on scripted meetings. Real meetings stayed hard.
3. Our first fine-tuned model learned to answer "no decisions" every time, although its training numbers looked good.
4. After fixing the training and the data, fine-tuning made the model shorter in its answers and faster, but precision on real meetings stayed near 5%.
5. More real training data (iteration 4), a separate line classifier, and second-opinion checkers (3B and 7B) did not solve it either.
6. Splitting the work into small, focused questions gave the first good result on real meetings: about 52% precision for tasks.
7. We then trained one small model on focused questions, with examples that sound like tasks or decisions but are not. On untouched real meetings it found 71% of tasks at 48% precision, against 42% and 41% for the earlier method. For decisions, on test meetings where every decision was marked by people, 63% of its suggestions were right and it found 63% of the decisions; our earlier model reached 29% precision on the same meetings.

**What the app uses:** the model is chosen in the settings. The built-in default is the ready-made Qwen2.5-1.5B (D3). Our recommended model so far is the fine-tuned iteration 3, epoch 3 (D9).

## How to read the numbers

| Term | Meaning |
|---|---|
| Precision | Of everything the system reported, how much was correct |
| Recall | Of all the real decisions or tasks, how many the system found |
| DER | Diarization error rate: share of speaking time given to the wrong speaker, missed, or wrongly added. Lower is better |
| Mock meetings | Meetings we scripted. Clear wording, so much easier than real ones |
| AMI | Public recordings of real people doing a role-played design project. Our main real-speech test |
| Held-out | Meetings the model never saw in training |

**Test sets are not all the same, so compare only numbers from the same test set.**

| Name used below | What it is | Who labelled it |
|---|---|---|
| Mock held-out | Scenarios S3, S6, S8: 18 decisions | AI-assisted, not yet reviewed by the team |
| AMI ES2002 | 4 meetings, 26 decisions | AI-assisted, not yet reviewed by the team |
| AMI full held-out | 211 decisions, 1,747 passages | AMI's own human annotators |
| AMI tasks | 20 meetings, 28 tasks, last quarter of each meeting only | AMI's own human annotators |

All tests ran on one laptop: i7 10th-gen, 16 GB RAM, Quadro T1000 with 4 GB. No meeting recording was sent to an online AI service.

## Decision extraction: all results together

Precision / recall, with the number of decisions reported in brackets.

| # | Date | Method | Mock held-out | AMI ES2002 | AMI full held-out |
|---|---|---|---|---|---|
| D1 | 12 Dec | Qwen2.5-1.5B, first prompt | 31% / 61% (42) | 2.9% / 35% (487) | not run |
| D2 | 13 Dec | Qwen2.5-1.5B, prompt v1 | 32% / 67% (37) | 2.5% / 62% (918) | not run |
| D3 | 13 Dec | Qwen2.5-1.5B, prompt v2 + guard | 54% / 83% (28) | 4.7% / 54% (916) | not run |
| D4 | 13 Dec | Qwen2.5-3B, prompt v2 + guard | 53% / 94% (30) | 7.4% / 19% (81) | not run |
| D5 | 14 Dec | D4 + 3B checker | 67% / 67% (15) | 14.3% / 7.7% (14) | not run |
| D6 | 13 Dec | Fine-tuned iteration 1 | finds nothing | finds nothing | not run |
| D7 | 13 Dec | Fine-tuned iteration 2 | stopped before finishing | | |
| D8 | 14 Dec | Fine-tuned iteration 3, epoch 2 | 50% / 72% (30) | 4.5% / 54% (358) | not run |
| D9 | 14 Dec | **Fine-tuned iteration 3, epoch 3** | **55% / 94% (33)** | 4.5% / 54% (356) | 4.4% / 54% (3,343) |
| D10 | 14 Dec | D9 + 3B checker | 71% / 67% (17) | 6.2% / 3.8% (16) | not run |
| D11 | 14–17 Dec | Fine-tuned iteration 4, epoch 2 | 52% / 89% (33) | see full set | 4.7% / 59% (3,305) |
| D12 | 14 Dec | DeBERTa line classifier | different measure, see D12 | | |
| D13 | 17 Dec | D9 + 7B checker | not run | 7.7% / 7.7% (26) | not run |
| D14 | 17–18 Dec | Focused training (`focused3`) | not run | not run | **see D14: 63% / 63% on 10 fully marked test meetings** |

Source: `outputs/extraction/<name>/scores_chunk20.json`.

## Decision extraction: each attempt

### D1. Ready-made Qwen2.5-1.5B (12 December)
- **Why:** it fits fully on a 4 GB graphics card. The 7B model named in our proposal does not.
- **Result:** on 16 AMI meetings it reported 1,701 decisions when there were 104, so precision was 2.2%. About 4% of passages failed because it cited transcript lines that do not exist.
- **Learned:** it mistakes ordinary discussion ("maybe we could…") for decisions. The app must check that every cited line exists.
- **Files:** `outputs/extraction/qwen2.5_1.5b/`, `docs/EXTRACTION_BASELINE.md`

### D2 and D3. Better instructions (13 December)
- **Why:** changing the prompt is cheaper than training.
- **Result:** prompt v2 plus a guard (a rule-based filter) raised mock precision from 32% to 54%. On real speech it only went from 2.5% to 4.7%.
- **Learned:** good instructions help when people speak clearly, not enough for real meetings.
- **Files:** `qwen2.5_1.5b_p1_c20`, `qwen2.5_1.5b_p2_c20`

### D4. A bigger model, Qwen2.5-3B (13 December)
- **Result:** far fewer false decisions on AMI (81 instead of 916), but it found only 19% of the real ones.
- **Learned:** more cautious, not clearly better.
- **Files:** `qwen2.5_3b_p2_c20`

### D5 and D10. 3B as a checker (14 December)
- **Why:** let one model suggest and a second one ask "did the group really agree?"
- **Result:** better on mock meetings (up to 71% precision). On AMI it rejected almost everything, including most correct decisions. An even earlier checker prompt rejected nearly everything on mock meetings too.
- **Careful:** the second checker prompt was adjusted using five mistakes from the mock test set, so its mock numbers are too optimistic.
- **Files:** `qwen2.5_3b_p2_c20_verify2`, `decisiontrail-extract-iter3-ep3_p2_c20_verify2_3b`

### D6. Fine-tuning iteration 1: failed (12–13 December)
- **What:** QLoRA training of Qwen2.5-1.5B on 160 examples for 2 epochs, about 4.6 hours.
- **Result:** training looked successful (validation loss fell from 1.72 to 0.24), but the model said "no decisions" for everything.
- **Why it failed:** more than half of the examples had an empty answer, and the way the loss was averaged gave those short answers too much weight.
- **Learned:** a low loss does not mean a useful model. Since then, we also measure how often it is right when the answer is yes and when it is no.
- **Files:** `work/finetune/iter1/`

### D7. Iteration 2: stopped (13 December)
- **What:** the same data with the loss fixed.
- **Result:** it stopped at step 15 of 60 with no error message and no saved model. An earlier start had ended when the session closed. The cause was never confirmed.
- **Learned:** save checkpoints during training so that it can resume. This has helped since, because of power cuts.
- **Files:** `work/finetune/iter2-crashed/`

### D8 and D9. Iteration 3: first useful fine-tuned model (13–14 December)
- **What:** 251 examples, 176 with decisions, plus 34 "hard negatives" (proposals, questions and rejected ideas). 3 epochs.
- **Result:** on AMI ES2002 it gave 356 suggestions instead of 916 while finding the same share of real decisions, and it was much faster. Precision stayed at 4.5%.
- **Learned:** fine-tuning made it shorter and faster, not more accurate on real speech. The full AMI test gave the same picture (4.4%), so the small test had been representative.
- **Files:** `work/finetune/iter3/`, `decisiontrail-extract-iter3-ep3_*`

### D11. Iteration 4: more real data (14–17 December)
- **What:** 516 examples, adding AMI's human labels. About 7 hours of training.
- **Result:** 4.7% precision and 59% recall on the full AMI test, against 4.4% and 54% before. Slightly worse on mock meetings.
- **Learned:** doubling the data with the same approach barely helps. The approach itself had to change.
- **Files:** `work/finetune/iter4/`, `decisiontrail-extract-iter4-ep2_*`

### D12. DeBERTa-v3 line classifier: not used (14 December)
- **Why:** a classifier gives a probability, so we could choose a strict cut-off and aim for 80% precision.
- **Result:** at the cut-off that met the target, it found only about 1% of decisions. Looser cut-offs on the AMI validation meetings gave:

| Cut-off | Precision | Recall |
|---|---|---|
| 0.15 | 10% | 59% |
| 0.20 | 13% | 39% |
| 0.25 | 24% | 28% |
| 0.30 | 41% | 18% |

- **Learned:** it picked up a weak signal. Agreement often spans several lines ("four buttons?" … "okay"), so judging one line at a time is not enough.
- **Files:** `work/linecls/report.json`

### D13. Qwen2.5-7B as a checker: not used (17 December)
- **Why:** 7B is the main model in our proposal, and we expected it to judge better than 3B.
- **Result:** of 356 suggestions it kept 26, and only 2 were right. Precision rose from 4.5% to 7.7%, but recall fell from 54% to 7.7%. It took about 25–30 seconds per passage because it does not fit on the graphics card.
- **Learned:** a bigger model checking afterwards does not fix the problem.
- **Not tested:** the 7B finding decisions by itself. That run failed when the download was interrupted and was not repeated.
- **Files:** `decisiontrail-extract-iter3-ep3_p2_c20_verify2_7b`

### D14. Focused training: running (from 17 December)
- **Why:** asking for everything at once failed, and a focused task step worked (see T2). So the model now learns two small jobs: "which tasks are in this passage?" and "did the group settle on a choice at this line?"
- **Data:** three versions were prepared. Only `focused3` is being trained.

| Set | Examples | What changed |
|---|---|---|
| `focused1` | 1,093 | AMI human labels, including decision passages we had not used before |
| `focused2` | 1,145 | Added a few examples from ELITR project meetings |
| `focused3` | 1,404 | Added AI-reviewed rows and 201 "sounds like a task but is not" passages |

- **Trial runs first:** trial 1 (8 examples) ran but changed nothing, because its single learning step had a learning rate of zero. Trial 2 (40 examples) changed all the trainable weights it should. However, the model swung from nearly always "yes" to always "no", so we must watch for that in the full run.
- **Started:** 17 December, 8:11 pm. 2 epochs. Measured pace: about 130 seconds per step, so about 13.5 hours in total. Stopping the other tests at 8:42 pm did not make it faster, because the graphics card was already at 100%.
- **Halfway check (after epoch 1, 18 December, about 3 am):** validation loss fell from 1.15 to 0.32.

| Job | Right when the answer is yes | Right when the answer is no |
|---|---|---|
| Tasks, before training | 100% | 0% (always said yes) |
| **Tasks, after epoch 1** | **86%** | **89%** |
| Decisions, before training | 97% | 12% (nearly always said yes) |
| Decisions, after epoch 1 | 0% | 100% (always says no) |
| **Tasks, after epoch 2 (final)** | **91%** | **94%** |
| **Decisions, after epoch 2 (final)** | **91%** | **82%** |

- **So far:** the task job learned to tell yes from no. The decision job collapsed to always "no", the same problem as iteration 1 and trial 2. Epoch 2 may change this, or a cut-off on the model's yes-probability may still separate the two. Both will be checked.
- **Final check (18 December, 9:48 am):** training took 13.6 hours and used at most 2.8 GB of graphics memory. In epoch 2 the decision job recovered: it now answers both yes and no correctly most of the time. This is the first fine-tuned model of ours to do that for decisions.
- **Careful:** these validation passages are a balanced sample (as many yes as no). Real meetings have far more "no" passages, so precision on full meetings will be lower. The test on unseen meetings is next.
- **Passage test (18 December, `scripts/evaluate_focused.py`):** the model ranks real decisions and tasks above the others well. AUC (1.0 is perfect, 0.5 is guessing): decisions 0.91 validation, 0.85 test; tasks 0.97 validation, 0.95 test. On the test passages, with cut-offs chosen on validation, decisions 73% precision / 73% recall and tasks 93% / 72%. On the 35 ELITR passages (other meetings, other people), decisions 3 of 3 right, tasks 14 of 14 right. These passage sets are balanced, so real-meeting precision will be lower.
- **Tasks on full meetings:** see T3 and T4 in the task table. On the 23 untouched test meetings: 48% precision and 71% recall, against 41% and 42% for our previous best method.
- **Exported:** Ollama model `decisiontrail-focused3-ep2` (986 MB, same size as the stock 1.5B).
- **Decisions on full meetings (18 December, `scripts/run_decision_lines.py`):** the model was asked about every line with at least two content words in AMI's 23 test meetings: 9,840 lines, 1.3 seconds each, no unusable replies. Lines it said yes to within 3 lines of each other count as one suggestion. A suggestion is right when it is within 2 lines of a human-marked decision.
- **Fairest test:** 10 of the test meetings have every decision passage marked by AMI's annotators (63 decisions after joining overlapping marks). On the same meetings and with the same matching rule:

| Method | Suggestions | Precision | Recall |
|---|---|---|---|
| Our earlier fine-tuned model (iteration 3), reads 20 lines at a time | 686 | 29% (197 of 686) | 86% (54 of 63) |
| Iteration 4, same way | 675 | 30% (200 of 675) | 89% (56 of 63) |
| **Focused model, asks about every line (cut-off 0.5)** | **115** | **63% (72 of 115)** | **63% (40 of 63)** |
| Focused model, cut-off 0.3 | 273 | 48% (130 of 273) | 89% (56 of 63) |
| Focused model, cut-off 0.7 | 67 | 66% (44 of 67) | 48% (30 of 63) |

- **On all 23 test meetings,** counting only the 114 decisions AMI copied into its meeting summaries: the focused model 21% precision and 60% recall (368 suggestions), iteration 3 7.3% and 72% (1,893 suggestions). This gold misses the decisions that did not reach the summary, so these precision figures are lower limits.
- **Learned:** asking about one line at a time with a model trained for that question gives 6 times fewer suggestions than our earlier models, and twice the precision, at lower recall. The cut-off of 0.5 is the model's own choice; it was not tuned on these meetings.
- **Careful:** the matching rule here (within 2 lines) is looser than the one behind the earlier 4.4% figure, so compare only within this table. 63 decisions in 10 meetings is a small test.
- **Result:** clear improvements for both tasks and decisions on real meetings.
- **Status:** added to the app on 18 December as an optional first decision step (System Settings, "Decision line model", cut-off 0.5 by default; `backend/app/decision_lines.py`). Off by default. The extraction model then writes each decision only from the marked lines, and marked lines it writes nothing for go to the review queue. Real-model check: on 60 lines of test meeting ES2014a the app's code gave the same yes/no as the test run on all 60 (probabilities within 0.008), about 0.7 seconds per line. The 63% is for the marked lines; what the extraction model then writes from them has not been measured end to end.
- **Files:** `work/finetune/focused3/`, `scripts/build_reviewed_data.py`

## Task extraction

A task counts as found if the system cites a line within 2 lines of the labelled one. Only the last quarter of each meeting was tested, because that is where work is usually handed out.

| # | Date | Method | Meetings | Precision | Recall |
|---|---|---|---|---|---|
| T0 | 13–14 Dec | Iterations 3 and 4 | | no task examples in their training data | |
| T1a | 17 Dec | 1.5B, separate task prompt | 12 (used for development) | 3.4% | 76% |
| T1b | 17 Dec | 3B, separate task prompt | 12 (used for development) | 22.5% | 76% |
| T1c | 17 Dec | 3B, separate task prompt | 20 held-out | 26% | 75% |
| T2 | 17 Dec | 3B, then a second narrow check | 20 held-out | 52% (16 of 31) | 54% (15 of 28) |
| T3a | 18 Dec | Focused fine-tuned 1.5B (`focused3`, epoch 2), alone | same 20 | 52% (24 of 46) | 86% (24 of 28) |
| **T3b** | 18 Dec | **Focused 1.5B, then its own second check** | **same 20** | **56% (24 of 43)** | **86% (24 of 28)** |
| T3c | 18 Dec | Focused 1.5B, then the 3B second check | same 20 | 57% (17 of 30) | 68% (19 of 28) |
| T4a | 18 Dec | 3B, then a second check (T2's method) | **23 untouched test meetings** | 41% (17 of 41) | 42% (19 of 45) |
| **T4b** | 18 Dec | **Focused 1.5B, then its own second check** | **same 23** | **48% (28 of 58)** | **71% (32 of 45)** |
| T4c | 18 Dec | Focused 1.5B, then the 3B second check | same 23 | 50% (24 of 48) | 69% (31 of 45) |

- **Careful with T3:** these 20 meetings were not trained on, but the training run checked its progress on passages from them. T4 is the clean test: AMI's test meetings, never used for training or for any choice.
- **Learned (T4):** on untouched meetings the old method fell from 52% to 41% precision, and the focused model from 56% to 48%. The focused model is better on both precision and recall, more than twice as fast (1.7 against 3.8 seconds per passage), and named the right person more often (12 of 25 against 3 of 14). With 58 suggestions, the true precision could reasonably lie between 36% and 61%.
- **Learned (T3):** the focused model keeps T2's precision and finds far more tasks (86% against 54%). It is also a 1.5B model, half the size of 3B.
- **Learned (T2):** T2 was our best result on real meetings before focused training. Asking one narrow question at a time works better than asking for everything at once.
- **Careful:** the test is small (28 tasks). With an exact line match, precision is 19% and recall 18%. The right person was named in 5 of 11 found tasks.
- **Status:** added to the app on 18 December as an optional task step (System Settings, "Task model"), using T4b's method with the focused model. Off by default. Not yet tried end to end in the app with the real model, and not measured on whole meetings.
- **Files:** `outputs/tasks/`, `scripts/run_task_extraction.py`

## Finding the owner of a decision

| Date | Method | Mock meetings | AMI |
|---|---|---|---|
| 12 Dec | Qwen2.5-1.5B prompt | 16% | 19% |
| 12 Dec | Our own rules | 96% (49 of 51) | 27% (28 of 104) |

- **Learned:** clear rules beat the language model when people are named. On AMI the rules never found a named owner (0 of 76), because speakers say "you" and not names.
- **Careful:** the rules and the mock scripts had the same author, so 96% is optimistic.
- **Files:** `outputs/owner_rules.json`

## Who is speaking (sherpa-onnx)

Tested on real AMI audio with 4 speakers per meeting. Lower DER is better.

| Meeting | Speaker count given | No count, 0.5 (old default) | No count, 0.9 (default since 17 Dec) |
|---|---|---|---|
| 0 (EN2002b) | 16% | 63% (77 speakers found) | 21% (10 found) |
| 1 (TS3003a) | 12% | 47% (45 found) | 25% (6 found) |
| 2 (ES2004c) | 6% | 40% (44 found) | 7% (7 found) |
| 3 (ES2004b) | 19% | 33% (45 found) | 8% (9 found) |
| 4 (TS3003b) | 6% | 38% (39 found) | 6% (5 found) |
| 5 (IS1009a) | 12% | 48% (31 found) | 13% (6 found) |
| **Average** | **12%** | **45%** | **13%** |

- **Full app path (17 December):** starting from the audio, with the speaker count given, 87% of the app's 2,126 sentences got the right speaker (78–93% per meeting). Source: `outputs/wer_eval.json`.
- **Learned:** entering the number of speakers helps most. Without it, the default setting splits 4 people into dozens. 0.9 was chosen on meetings 0–2 and also worked on 3–5 (40% down to 9%).
- **Status:** the app's default was changed from 0.5 to 0.9 on 17 December.
- **Careful:** on AMI's own, much shorter lines, only 44–70% got the right speaker. Many are just "yeah" or "mm-hmm".
- **Files:** `outputs/speaker_eval.json`

## Linking decisions across meetings and tracking status

First measured on 17 December, on the 8 scripted projects (62 labelled links in 314 statements). This step was given the correct text and the correct earlier decisions.

| # | Method | Link precision / recall | Final status right |
|---|---|---|---|
| L1 | Keyword rules (the app's backup when no model is available) | 74% / 42% | 33 of 51, if every suggestion is accepted |
| L2 | Qwen2.5-1.5B (the app's normal method) | 60% / 42% | 32 of 51 automatically, 37 of 51 if every suggestion is accepted |
| L3 | Qwen2.5-3B | 54% / 48% | 30 of 51 both automatically and if every suggestion is accepted |

- **Finding the right earlier decision:** it is in the top 3 for 97% of links, but the 0.35 similarity cut-off leaves only 66%.
- **Learned:** the rules recognise completions (11 of 11) and miss postponements (0 of 7). The low recall comes from both the cut-off and the keywords.
- **Deadlines:** our date rules got 25 of 25 right and invented 1 in 26 decisions without a deadline.
- **Careful:** scripted meetings, AI-assisted labels, and the same author for rules and scripts. There is no real-meeting test for this step.
- **Model against rules:** the 1.5B model found the same number of right links as the rules but suggested more wrong ones. Its final statuses were still slightly better.
- **Bigger model:** 3B found 4 more right links but also suggested more wrong ones, and mixed up the kind of update more often (15 fully right, against 18). Its reply was unusable in 7 checks, where the rules were used instead. We keep the 1.5B model.
- **Files:** `outputs/linking_eval_keywords.json`, `outputs/linking_eval_1.5b.json`, `outputs/linking_eval_3b.json`, `scripts/evaluate_linking.py`

### L4–L7. One check per decision, on the team's 12 scripts (19 December)
- **Why:** in the full app run on the 12 team meetings, only 3 of 20 status changes were right. The statement-by-statement method sees one line at a time, links small talk to decisions, and can change a decision's status several times in one meeting.
- **New method:** for each open earlier decision, find the three passages of the new meeting most like it (TF-IDF over five-line passages: the line that raises the topic, one line before, four after) and let the model read them together. At most one update per decision per meeting. The passages contain the answer file's evidence for 55 of 60 updates.
- **Test:** `scripts/evaluate_tracking.py` on P1–P3 meetings 2–4 (60 updates in the answer files, 39 of them status changes). The tracker is given the answer files' decisions, so this measures tracking alone. Scripted meetings, AI-assisted labels, written by us.

| # | Method, model | Updates applied | Right | Updates found | Status changes right / applied | Status changes found | Time for 9 meetings |
|---|---|---|---|---|---|---|---|
| L4 | Statement by statement, 1.5B (app until now) | 48 | 38% | 18 of 60 | 6 / 21 | 6 of 39 | 10 min |
| L5 | One per decision, 1.5B, first prompt | 39 | 26% | 10 of 60 | 9 / 37 | 9 of 39 | 5 min |
| L5b | One per decision, 1.5B, fixed prompt | 13 | 46% | 6 of 60 | 5 / 11 | 5 of 39 | 5 min |
| L6 | One per decision, 3B | 93 | 25% | 23 of 60 | 6 / 15 | 6 of 39 | 11 min |
| **L7** | **One per decision, 7B** | 85 | **45%** | **38 of 60** | **22 / 49** | **22 of 39** | 35 min |

- **First prompt:** a sentence I added ("agreeing to do something different is replacement") made 1.5B say "replaced" far too often. Removed.
- **1.5B and 3B** pick the right decisions but name the update type badly (1.5B mostly says "no news"; 3B mostly "still active"). **7B** is the first model that is good at both.
- **7B mistakes:** 31 of its 85 updates went to decisions with no update in the answer file, 14 of those only "still active" (no status change). 4 completions were called "still active".
- **End to end (decisions the app actually saved), on a copy of the database:** tracking re-run with 7B for decisions and 1.5B for tasks. 53 status changes, 7 right (13%), 7 of 60 answer updates found. Before: 20 changes, 3 right (15%), 3 found. The limit is the first meeting: the app had saved the decision being updated for only 25 of the 60 updates, and some saved decisions sit more than 2 lines from the answer file's evidence, so the scorer cannot match them (for example "we'll go with Johar Town").
- **Bug found and fixed:** re-processing an older meeting checked it against tasks first raised in later meetings. Only tasks from the same or earlier meetings are candidates now.
- **Applied to our installation (19 December, morning):** at the team's request, System Settings were switched to one check per decision with qwen2.5:7b and tracking was re-run on the 9 later demo meetings (backup `work/db_backup/decisiontrail-before-tracking-7b.db`). Same result as the copy: 7 of 60 updates found, 7 of 53 status changes right. Side effect: with decisions taken out of the statement path, task matching sends more items to review (149 open task-update suggestions, against 68 before).
- **Decision:** the app keeps the statement method as the default, because the new method needs 7B to be better and 7B is slow on a 4 GB card (about 20 s per open decision). Settings has "Tracking across meetings" and "Decision tracking model" to switch.
- **Files:** `outputs/tracking/*.json`, `outputs/recordings/updates_score_decision_7b.json`, `scripts/evaluate_tracking.py`, `work/rerun_tracking_copy.py`, `work/score_updates.py`

## Speech to text

We use faster-whisper `base.en`, running locally. It works from start to finish in the app, and on 17 December we measured it on six AMI recordings (3.1 hours).

- **Result:** 33% word error rate, or 29% without "um", "uh" and similar. Per recording it ranged from 27% to 46%. It ran about 15 times faster than the recordings, on the processor.
- **Learned:** most errors are missed words (22% of all words), not wrong ones (9%). People talking over each other is part of the test.
- **Files:** `outputs/wer_eval.json`, `scripts/evaluate_wer.py`

### Larger Whisper models (18 December, graphics card)
The same six recordings, on the graphics card (float16), without the speaker step. `base.en` was run again on the graphics card so the speeds compare fairly.

| Model | Word error | Without "um", "uh" | Wrong words | Missed words | Speed |
|---|---|---|---|---|---|
| base.en (the app's default) | 32.0% | 28.8% | 9.1% | 21.6% | 18 times real time |
| small.en | 30.2% | 26.8% | 7.2% | 21.4% | 7 times real time |
| medium.en | 29.2% | 25.8% | 6.2% | 21.2% | 2.5 times real time |

- **Learned:** larger models write fewer words wrongly (about a fifth fewer with `small.en`, a third fewer with `medium.en`) but miss just as many. Missed words are mostly overlapping or quiet speech, which a larger model does not fix.
- **Cost:** on this 4 GB card a 30-minute meeting takes about 2 minutes with `base.en`, 4 with `small.en` and 12 with `medium.en`.
- **Not measured:** whether fewer wrong words give better decisions and tasks.
- **Decision:** our installation now uses `small.en` (System Settings, 18 December) for new uploads. `setup.ps1` still downloads `base.en` by default.
- **Files:** `outputs/wer_base.en.json`, `outputs/wer_small.en.json`, `outputs/wer_medium.en.json`, `scripts/evaluate_wer.py --model`

## Our own recordings

### P3-M1 (recorded and uploaded 18 December)
- **What:** our team recorded the P3-M1 script (4 speakers, 23.5 minutes) on a phone and uploaded it to the app with the number of speakers set to 4.
- **Speed:** the app finished in about 4 minutes while model training was using the graphics card.
- **Speech to text:** 23% word difference from the script (3,368 words). This is only an upper limit on the error, because speakers did not always read the script word for word.
- **Common mistakes:** "Eid" became "either", "Tariq" became "Tarik", "Society Hub" became "Society has called", and "Flutter" was never recognised. Dates such as "20th of May" were correct.
- **Speakers:** 75% of sentences got the right speaker (193 of 259). Almost all of Ali's lines went to Iqbal (41 of 49), and Ali got a label on only 2 sentences. The other three speakers were mostly right.
- **Other methods on the same audio:** the turn-based method gave 82% with the count given, and also 82% with no count at the new 0.9 setting, which found exactly 4 speakers.
- **Why Ali went to Iqbal:** all four recorded on one phone, sitting together, so the voices were hard to tell apart.
- **Fixed by hand:** we moved every sentence to its speaker from the script (66 moves) and named the four labels. A backup of the database was taken first.
- **Problem found:** in the second half, Whisper wrote long unpunctuated sentences that contain two or more people (79 of 262 sentences). The app cannot split a sentence, so each one went to whoever says most of it. A future fix: split sentences at speaker changes using word timings.
- **Files:** meeting `f0423647` in the app; `recordings/P3/P3-M1.script.txt`

### P3-M1 through the whole app with both focused steps (18 December)
- **Setup:** decision line model and task model both `decisiontrail-focused3-ep2` (cut-off 0.5); extraction model `qwen2.5:1.5b`; speakers corrected by hand as above. One run, scored by hand against `recordings/P3/P3-M1.answer.json` (6 decisions, 5 tasks).
- **Speed:** 6 minutes 50 seconds for decisions, tasks and linking (241 lines asked, 26 said yes, 6 passages).
- **Decisions saved: 6.** 4 are right (20 May go-live, 1Link payments, one master list per unit, Monday status email). 1 repeats the 1Link decision from the next line ("I'll own it"), 1 is wrong (a "what if the police ask" line the script marks as hypothetical). Found 4 of 6; missed the Urdu-first guard app and the last-four-CNIC-digits rule.
- **Review queue:** 1 possible decision ("Block C goes live on 20th of May"), which repeats a saved one.
- **Tasks saved: 9.** 4 match the answer file (bank forms, merge the three sheets, email Mr. Tariq about scope and date, Ali's prototype, though its title is garbled by speech-to-text). 5 are wrong: an "investment plan" from a garbled line, Saad's status report, the Monday email (a decision, not a listed task), Bilal leaving early, and "continue with the recap". Found 4 of 5; missed chasing the designer.
- **Problems found:** every task came out "Unassigned" (the model gave no person); deadlines are off because the meeting date in the app is the upload day (18 December), not 6 April 2026 as in the script.
- **In short:** about 4 of 6 decisions right (67%) and 4 of 9 tasks right (44%) on one real recording of ours. One meeting is too small to quote as a precision figure.

### P3-M1 again, after the quick fixes (18 December)
- **Changes:** one decision per flagged passage; possible decisions that repeat a saved decision are left out of the review queue; lines the model is unsure about (0.4 to 0.5) go to the review queue; task owners use the owner rules; a task on a decision's line is linked to it. Run on a copy of the database, so the app's saved results were not changed.
- **Scored automatically** with `scripts/score_recording.py`, which aligns the script to the transcript by words. It is stricter than the hand count above: an item cited only in the recap counts as wrong. With this scorer the first run had decisions 4 right of 6, tasks 3 right of 9.
- **Decisions:** 4 right of 5 saved (80%, up from 67%); the repeat is gone. Still found 4 of 6.
- **Review queue:** 6 unsure passages, 1 of them a real decision (another mention of the 20 May go-live). On AMI test meetings half of such items were real decisions (see "Two levels"), on this meeting only 1 in 6, and it found no new decision here.
- **Tasks:** still 3 right of 9 and 3 of 5 found. Task owners: 4 tasks now have a person (none before); 1 of the 3 right tasks has the right person.
- **Speed:** 7 minutes 4 seconds.
- **Files:** `outputs/recordings/P3-M1.json`, `outputs/recordings/P3-M1_run1_before_fixes.json`, `work/rerun_meeting_copy.py`

### Two levels for decisions (cached AMI answers, no new model calls)
- **What:** lines at 0.5 or above are saved; unsure lines from a lower cut-off up to 0.5, more than 3 lines from any saved line, go to the review queue. Scored on the 10 untouched AMI test meetings with full decision marking (111 marked decisions, before merging overlaps).

| Review from | Review items per meeting | Real decisions among them | Decisions found, saved or in review |
|---|---|---|---|
| none | 0 | – | 62% |
| 0.4 (default) | 6.1 | 51% | 74% |
| 0.3 | 20.5 | 41% | 86% |
| 0.2 | 35.9 | 35% | 95% |

- **Chosen:** 0.4, because 20 items per meeting is too many to review.
- **Files:** `outputs/decisions_lines/decisiontrail-focused3-ep2_test/review_tier.json`, `scripts/score_review_tier.py`

### All 12 team meetings through the app (18–19 December)
- **What:** demo data for the app. P3-M1 is the real recording (re-run after setting its date to 6 April 2026 and mapping speakers to accounts). The other 11 are the team's **scripts imported as text transcripts**: correct words and speaker names, no audio, no timestamps. So for those 11 this tests extraction and linking only, with perfect speech-to-text; it is a best case, not a recording result.
- **Settings:** decision line model and task model `decisiontrail-focused3-ep2` (cut-off 0.5, review from 0.4), extraction model `qwen2.5:1.5b`. Meetings processed in date order so later meetings could link to earlier ones. About 10 minutes per meeting on the graphics card, 1 h 40 min in all, no failures.
- **Scorer fix first:** `score_recording.py` was counting every evidence line of a task as a separate task. It now counts each task once (right if any of its lines is within 2 lines of an answer item).

| | Saved | Right | Precision | Answer items found |
|---|---|---|---|---|
| Decisions | 85 | 32 | 38% | 32 of 68 (47%) |
| Decisions, saved or in the review queue | | | | 50 of 68 (74%) |
| Review queue (possible decisions) | 78 | 24 | 31% | – |
| Tasks | 128 | 32 | 25% | 32 of 47 (68%) |
| Status changes in later meetings | 20 | 3 | 15% | 3 of 60 answer updates |

- **Right person:** decisions 19 of 32 right ones; tasks 14 of 32.
- **Wrong decisions:** 26 not marked in the answer file at all, 4 repeats, and 23 that the answer file marks as non-decisions (rejected 4, postponed 4, proposal 3, hypothetical 3, question 3, status report 3, opinion 2, tentative 1).
- **Wrong tasks:** 54 not marked in the answer file, 10 repeats, 32 marked as non-decisions. The answer files list only clearly assigned tasks (about 4 per meeting), so some unmarked tasks may be reasonable, but this has not been checked.
- **Status tracking is limited by the first meeting:** the answer files have 60 updates in meetings 2–4, but the app had saved the decision being updated for only 25 of them. Of the 20 status changes it applied, 3 were right. Some misses come from the scorer's ±2 line rule: in P3-M1 the "go with 1Link" decision sits 3+ lines from the answer file's evidence lines, so it counts as wrong and its later updates cannot be matched.
- **Compared with AMI:** decision precision here (38%) is lower than the 63% on AMI test meetings. A likely reason, not yet checked: our scripts are dense with proposals, rejections and postponements written in on purpose to test the system.
- **Files:** `outputs/recordings/P1-M1.json` … `P3-M4.json`, `outputs/recordings/updates_score.json`, `work/score_updates.py`, `work/demo_data.py`

## Data we used or looked at

| Source | What we did with it |
|---|---|
| AMI | Main real data for training and testing |
| Mock meetings | 30 scripted meetings for training and early tests |
| ICSI | A few meetings with AI-assisted labels, used in iterations 3 and 4; 3 examples in `focused3` |
| ELITR Minuting Corpus | 120 real project meetings; 69 training examples and 35 separate test examples. Non-commercial licence, must be cited |
| QMSum | 232 meetings, but 137 are AMI, so those were left out to keep the test fair |
| P1–P3 recording scripts | 12 scripts (about 4.5 hours, 68 decisions) for teammates to record. Not recorded yet and not used in training |

## What to be open about in the report

- The ES2002 and mock labels were made with AI help and have not been reviewed by the team.
- The extra rows in `focused3` were reviewed by an AI assistant (Claude), not a person.
- AI assistance was also used for the code, the scripts and this log.
- Mock results are much better than real ones. Always say which one a number comes from.
- Several test sets are small, so a few decisions can move a percentage a lot.
- AMI is role-played design work, so it may not match our own meetings.

## Adding a new entry

Add a row to the summary table, then an entry with: date, why we tried it, what we changed, result, what we learned, and where the files are. Write down failures too, and never replace an old result with a new one.
