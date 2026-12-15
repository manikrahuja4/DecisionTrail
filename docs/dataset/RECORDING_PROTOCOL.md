# Mock Meeting Recording Protocol and Consent

Version 1.0, 9 December 2026. Applies to the 30 mock meetings in `MOCK_SCENARIOS.md`.

## 1. Before the session

- Book a quiet room for about 2 hours per two scenarios (8 meetings × 10–15 min, plus breaks).
- 3–4 participants. Each signs the consent form below **before** recording. Keep signed forms on paper or as a
  scan outside the Git repository.
- Print each participant's lines from the scenario script (`mock/scripts/S<n>.txt`, or the plain transcript in
  `mock/transcripts/S<n>-M<k>.txt`). Participants read their own lines in a natural voice; small filler words are
  fine, but every line with a label tag must be said. Note any deviation in the session log so that meeting can
  be relabelled.
- Equipment: one laptop or phone in the middle of the table (or a Google Meet/Zoom call recorded locally).
  Do a 10-second test and play it back.

## 2. During each meeting

1. Moderator: "This is the <project> meeting on <date>, meeting <k>." (This date is the meeting date used for
   deadlines.)
2. Participants speak as their personas, covering every beat in their own words.
3. Include natural non-decision talk: greetings, a question, a rejected idea, a short tangent.
4. Do not use real names, real clients or personal information.
5. Stop after 8–15 minutes once all beats are covered.

## 3. After the session

1. File name: `S<n>-M<k>.wav` (or `.m4a`). Store under `data/` or another folder that is **not** committed to Git.
2. Upload each file to DecisionTrail in a project called "Mock dataset", one meeting per recording, titled `S<n>-M<k>`.
3. Transcript correction (gold transcript):
   1. Download the SRT from the meeting page.
   2. Correct every word against the audio, keeping the cue timings. Add the persona name at the start of each
      cue: `Sara: …`. Do not fix grammar, remove filler, or tidy the speech: transcribe what was said.
   3. Save as `S<n>-M<k>.gold.srt` and import it in DecisionTrail as `S<n>-M<k> (gold)`.
   4. Keep the original Whisper SRT as well: the pair is the reference for word error rate (WER).
4. Export the gold meetings for labelling:
   ```powershell
   .\.venv\Scripts\python.exe scripts\export_annotation_template.py --database data\decisiontrail.db `
     --meeting-id <gold-meeting-id> --output work\labelling\S<n>-M<k>.csv
   ```
5. Fill in the session log.

## 4. Session log

| Date | Scenario | Meetings | Participants (initials) | Persona mapping | Duration | Issues |
|---|---|---|---|---|---|---|
| | | | | | | |

---

## Participant Information and Consent Form

**Project:** DecisionTrail — AI-Based Cross-Meeting Decision Status Tracking with Explainable Evidence.
BSCS Final Year Project, SZABIST University, Karachi. Supervisor: Ms. Aiman Daud.
Researchers: Hooria Ali (2312419), Kamran Khan Rahuja (2380280).

**What you will do.** Take part in short, role-played software-project meetings (about 10–15 minutes each)
using a fictional persona. The meetings are audio recorded.

**How the recordings are used.** Recordings are transcribed and labelled (decisions, owners, deadlines and
status changes) to build a dataset for training and evaluating DecisionTrail. Speech recognition runs locally on
the researchers' computer. Model training may use free cloud GPUs (Google Colab or Kaggle) with the **transcripts and
labels only**; the audio is not uploaded. Excerpts of transcripts may appear in the project report and presentations.

**Privacy.** You will use a fictional name and must not mention real personal information. Your real name is
recorded only on this form, which is kept separately from the recordings. Audio is stored on the researchers'
computers and is not published.

**Voluntary participation.** Participation is voluntary. You may stop at any time and may ask, until the dataset is
finalised, for your recordings to be deleted.

| | Yes | No |
|---|---|---|
| I agree to be audio recorded for this project. | ☐ | ☐ |
| I agree that transcripts of my speech may be labelled and used to train and evaluate models. | ☐ | ☐ |
| I agree that short anonymised transcript excerpts may be quoted in the report and presentations. | ☐ | ☐ |
| I agree that the anonymised transcripts and labels may be shared with the supervisor and examiners. | ☐ | ☐ |

Name: ______________________  Signature: ______________________  Date: ____________

Researcher: ______________________  Signature: ______________________
