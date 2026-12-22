# DecisionTrail: measured results for the FYP-1 evaluation

Every number here was measured on our laptop (i7 10th-gen, 16 GB RAM, 4 GB Quadro T1000) and can be repeated with the script named beside it. No figure is an estimate. The full history, including failed attempts, is in [EXPERIMENT_LOG.md](EXPERIMENT_LOG.md).

**Last updated:** 17 December 2026. Nothing is running now.

## Say which kind of meeting it was

| Short name | What it is | Who wrote the correct answers |
|---|---|---|
| **Real** | AMI: public recordings of real people talking in role-played design meetings | AMI's own human annotators, unless noted |
| **Scripted** | 30 meetings we wrote ourselves, with clear wording | AI-assisted, not yet checked by the team |

Scripted results are always better. Never give one without saying "on scripted meetings".

## Results at a glance

| Part of the app | Result | Tested on | Quote it? |
|---|---|---|---|
| Speech to text | 33% word error rate (29% without "um", "uh" and similar) | Real: 6 recordings, 3.1 hours | Yes |
| Speech-to-text speed | 15 times faster than the recording, on the processor only | Real: same 6 | Yes |
| **Right speaker on each sentence, number of speakers given** | **87% of 2,126 sentences** (78–93% per recording) | Real: same 6, full app path from audio | **Yes** |
| Speaking time wrong (DER), number of speakers given | 12% | Real: same 6 | Yes |
| Speaking time wrong (DER), number not given | 13% (45% before we changed the setting) | Real: same 6; 9% on the 3 not used to choose the setting | Yes |
| **Task finding, our fine-tuned 1.5B model** | **48% precision, 71% recall** | **Real: 23 untouched test meetings, last quarter of each** | **Yes, our best real result** |
| Task finding, earlier method (3B) | 41% precision, 42% recall | Real: same 23 | Yes, as the comparison |
| Person responsible for a task | 12 of 25 correct | Real: same 23 | Only with the count |
| **Decision finding, focused fine-tuned 1.5B** | **63% precision, 63% recall** | **Real: 10 untouched test meetings where people marked every decision (63 decisions)** | **Yes** |
| Decision finding, earlier fine-tuned model | 29% precision, 86% recall | Real: same 10 meetings | Yes, as the comparison |
| Decision finding (earlier fine-tuned model) | 55% precision, 94% recall | Scripted: 18 decisions | Only as "scripted" |
| Owner of a decision | 27% (28 of 104) | Real | Yes |
| Owner of a decision | 96% (49 of 51) | Scripted | Only as "scripted" |
| Deadline to calendar date | 25 of 25 correct, 1 invented in 26 without a deadline | Scripted | Only as "scripted" |
| Finding the earlier decision a statement is about | In the top 3 for 97% (60 of 62), first for 90% | Scripted | Only as "scripted" |
| Linking, keyword rules (backup method) | 74% precision, 42% recall | Scripted: 62 links | Only as "scripted" |
| Linking, 1.5B model (the app's normal method) | 60% precision, 42% recall | Scripted: 62 links | Only as "scripted" |
| Final status of each decision, 1.5B model | 63% (32 of 51) automatically, 73% (37 of 51) if a person accepts every suggestion | Scripted | Only as "scripted" |
| Final status of each decision, keyword rules | 65% (33 of 51), if a person accepts every suggestion | Scripted | Only as "scripted" |
| Software tests | 184 of 184 backend tests pass; frontend builds | Our code | Yes, but this is not AI accuracy |

## Details

### Speech to text
Whisper `base.en`, the app's own settings, compared with AMI's human transcripts.

| Recording | Word error rate | Without "um", "uh" | Right speaker on each sentence |
|---|---|---|---|
| EN2002b | 46% | 45% | 78% |
| TS3003a | 31% | 27% | 87% |
| ES2004c | 28% | 26% | 91% |
| ES2004b | 30% | 27% | 93% |
| TS3003b | 27% | 21% | 86% |
| IS1009a | 31% | 27% | 90% |
| **All words or sentences together** | **33%** | **29%** | **87%** |

- Most errors are missed words (22% of all words). 9% were written wrongly and 2% were added.
- People often talk over each other in these meetings. We did not remove that speech, and it raises the error rate.
- Tested on the processor. The app normally uses the graphics card, where results can differ slightly.
- Source: `outputs/wer_eval.json`, `scripts/evaluate_wer.py`
- **Larger models, on the graphics card:** `base.en` 32.0%, `small.en` 30.2%, `medium.en` 29.2%. They write fewer words wrongly (9.1% → 7.2% → 6.2%) but miss as many. `small.en` is 2.5 times slower than `base.en`, `medium.en` 7 times. Source: `outputs/wer_*.en.json`

### Speakers
Real AMI audio, 4 people in each meeting.

The 87% above is what a user sees: the app writes the sentences, then labels each one. It counts the main speaker of each sentence, so a short "yeah" from someone else inside it is not counted.

On AMI's own, much shorter lines, the same method got only 44–70% right. Many of those lines are a single "yeah" or "mm-hmm".

DER is the share of speaking time that is missed, wrongly added or given to the wrong person. Lower is better.

| Recording | Count given | No count, 0.5 (old default) | No count, 0.9 (app default now) |
|---|---|---|---|
| EN2002b | 16% | 63% | 21% |
| TS3003a | 12% | 47% | 25% |
| ES2004c | 6% | 40% | 7% |
| ES2004b | 19% | 33% | 8% |
| TS3003b | 6% | 38% | 6% |
| IS1009a | 12% | 48% | 13% |
| **Average** | **12%** | **45%** | **13%** |

- Without a count, the app still finds a few speakers too many (5–10 instead of 4), so a user may need to merge some.
- We chose 0.9 using the first three recordings. On the other three, the error fell from 40% to 9%.
- DER tests a slightly different method from the one the app uses when the count is given.
- Source: `outputs/speaker_eval.json`

### Tasks
Two steps: find possible tasks in each passage, then check each one with a narrow question. Tested on AMI's test meetings, which were never used for training or for choosing settings. 45 real tasks.

| Method | Precision | Recall | Right person | Seconds per passage |
|---|---|---|---|---|
| Ready-made 3B, then a 3B check | 41% (17 of 41) | 42% (19 of 45) | 3 of 14 | 3.8 |
| **Our fine-tuned 1.5B, then its own check** | **48% (28 of 58)** | **71% (32 of 45)** | **12 of 25** | **1.7** |
| Our fine-tuned 1.5B, then the 3B check | 50% (24 of 48) | 69% (31 of 45) | 11 of 25 | |

- "Right" means within 2 lines of the labelled line. With an exact match the fine-tuned model gets 38% precision and 47% recall.
- The test is small. The true precision could reasonably lie between 36% and 61%.
- On a second set of 20 meetings the fine-tuned model got 56% precision and 86% recall, and the 3B method 52% and 54%. Training checked its progress on those meetings, so quote the 23-meeting test.
- AMI marks only the tasks that reached its meeting summary, so some "wrong" suggestions are real minor tasks. Precision here is a lower limit.
- **In the app since 18 December** as an optional step (System Settings, "Task model"), off by default. The numbers above come from the test script, on the last quarter of each meeting. The app reads whole meetings, where precision is probably lower, and that has not been measured. Say "in our tests".
- Source: `outputs/tasks/`, `scripts/run_task_extraction.py`

### Decisions

| Method | Real (AMI) precision / recall | Scripted precision / recall |
|---|---|---|
| Ready-made 1.5B (app's built-in default) | 4.7% / 54% * | 54% / 83% |
| Ready-made 3B | 7.4% / 19% * | 53% / 94% |
| Our fine-tuned model, iteration 3 | 4.4% / 54% | 55% / 94% |
| Our fine-tuned model, iteration 4 | 4.7% / 59% | 52% / 89% |
| Iteration 3 checked by the 7B model | 7.7% / 7.7% * | not run |
| Focused training (`focused3`) | see below | not run |

\* Smaller real test: 4 meetings, 26 decisions, AI-assisted labels. The others use 211 human-labelled decisions, so do not compare them directly.

\* The earlier figures in this table used a strict matching rule. The new test below uses a looser one (within 2 lines), so compare only within each table.

- Source: `outputs/extraction/*/scores_chunk20.json`

**New test, 18 December.** The focused model was asked about every line of AMI's 23 test meetings (9,840 lines). The fairest gold is the 10 meetings where AMI's annotators marked every decision passage.

| Method | Suggestions | Precision | Recall |
|---|---|---|---|
| Our earlier fine-tuned model (iteration 3), reads 20 lines at a time | 686 | 29% (197 of 686) | 86% (54 of 63) |
| Iteration 4, same way | 675 | 30% (200 of 675) | 89% (56 of 63) |
| **Focused model, asks about every line (cut-off 0.5)** | **115** | **63% (72 of 115)** | **63% (40 of 63)** |
| Focused model, cut-off 0.3 | 273 | 48% (130 of 273) | 89% (56 of 63) |
| Focused model, cut-off 0.7 | 67 | 66% (44 of 67) | 48% (30 of 63) |

- On all 23 meetings, counting only the 114 decisions that reached AMI's summaries: 21% precision and 60% recall, against 7.3% and 72% for the earlier model. That gold misses many real decisions, so precision there is a lower limit.
- The cut-off of 0.5 is the model's own choice and was not tuned on these meetings.
- 63 decisions is a small test; the true precision could reasonably lie between 53% and 71%.
- **In the app since 18 December** as an optional first step (System Settings, "Decision line model"), off by default. The 63% measures the lines it marks; the app then has the extraction model write each decision from those lines, and that full chain has not been scored. Say "in our tests".
- Source: `outputs/decisions_lines/`, `scripts/run_decision_lines.py`
- **Review queue for unsure lines (0.4 to 0.5):** on the same 10 meetings this adds about 6 items per meeting for a person to check, half of them real decisions, and raises decisions found (saved or in review) from 62% to 74%. Source: `scripts/score_review_tier.py`
- **Our own recording P3-M1, through the whole app** (one meeting, scored with `scripts/score_recording.py`): 4 of 5 saved decisions right, 4 of 6 found; 3 of 9 saved tasks right, 3 of 5 found. Too small to quote as a rate; use it as a demo.

### Linking and status across meetings
Eight scripted projects, 314 statements, 62 of them about an earlier decision. We gave this step the correct text and the correct earlier decisions, so mistakes from earlier steps are not included.

| | Keyword rules (backup) | 1.5B model (normal method) | 3B model |
|---|---|---|---|
| Links suggested | 35 | 43 | 56 |
| Right decision linked | 26: precision 74%, recall 42%, F1 0.54 | 26: precision 60%, recall 42%, F1 0.50 | 30: precision 54%, recall 48%, F1 0.51 |
| Right decision and right kind of update | 23 (F1 0.47) | 18 (F1 0.34) | 15 (F1 0.25) |
| Kind of update, average F1 over the nine kinds | 0.44 | 0.33 | 0.36 |
| Final status right, changed automatically | nothing is changed automatically | 32 of 51 (63%), average F1 0.41 | 30 of 51 (59%), average F1 0.42 |
| Final status right, all suggestions accepted | 33 of 51 (65%), average F1 0.46 | 37 of 51 (73%), average F1 0.56 | 30 of 51 (59%), average F1 0.45 |

If the app did nothing, 18 of 51 statuses (35%) would be right, because those decisions never changed.

- Keyword rules have no confidence score, so every suggestion goes to a person for review. Nothing changes automatically.
- The rules and the 1.5B model recognise completions well (11 and 10 of 11) and postponements badly (0 and 1 of 7). The 3B model got 5 of 11 and 3 of 7.
- The 3B model is not better overall, so the app keeps the 1.5B model.
- The similarity cut-off (0.35) loses many links: the right decision is in the top 3 for 97%, but only 66% remain after the cut-off.
- The status rules gave the expected status for all 62 labelled updates when told the correct kind of update. This shows the rules follow our design. It is not an accuracy figure.
- The keyword rules and the scripts have the same author, so these figures are optimistic.
- Source: `outputs/linking_eval_keywords.json`, `outputs/linking_eval_1.5b.json`, `outputs/linking_eval_3b.json`, `scripts/evaluate_linking.py`

## What we cannot claim yet

| Question | Honest answer |
|---|---|
| How well does it work on your own meetings? | We have 12 scripts ready but no recordings yet |
| How well do linking and status work on real meetings? | Not measured. AMI has no labels for this |
| Did two people agree on the labels? | Not measured. The second labelling has not been done |
| How good is the 7B model at finding decisions? | We only tested it as a checker |
| How accurate is the whole chain, from audio to final status? | Not measured. Each step was tested separately |
| Did you reach 50%? | For decisions, yes: 63% precision on untouched real meetings where every decision was marked, finding 63% of them. For tasks, nearly: 48%, or 50% with an extra check, finding 71% |

## Short answers for the jury

**"How accurate is your system?"**
"We measured each step separately, on real meetings our models never saw. For decisions, 63% of what our fine-tuned model reports is right and it finds 63% of them; our earlier model was at 29%. For tasks, it finds 71%, and about half of what it reports is right. Finding decisions is still hard: our system finds about half of them, but reports many false ones."

**"How did you get decision precision up?"**
"In real meetings people rarely say 'we decided'. They say 'okay' after a long discussion, and our first models confused suggestions with decisions: about 5% of what they reported was right. A bigger model and more data did not fix it. What worked was asking one narrow question about each line, 'did the group settle on something here?', and training our small model for exactly that question with examples that only sound like decisions. On meetings it never saw, 63% of its suggestions are right."

**"Then how is it useful today?"**
"Every suggestion shows the sentence it came from, and a person can correct it. The app is designed to help a reviewer, not to replace one."

**"Why not use ChatGPT?"**
"Meeting recordings are private, so everything runs on the user's own computer. That limits us to small models, and it is the main trade-off in the project."
