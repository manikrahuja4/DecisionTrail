# Midterm demonstration

Updated 20 October 2026. Study [the viva guide](MIDTERM_STUDY_GUIDE.md) before rehearsing; open [the source companion](MIDTERM_SOURCE_COMPANION.html) for code questions. This demo proves the current recording-to-evidence milestone within the full cross-meeting decision-tracking proposal.

1. Start DecisionTrail using `start.ps1`, sign in, and select Meetings. Verify the UI says Transcription ready. On a fresh installation, create the first account with the local setup code described in README.md.
2. Upload a 1–3 minute English meeting recording with a descriptive title.
3. Show the queued/processing state. Explain that inference runs locally.
4. Open the finished transcript and click a timestamp to hear the corresponding audio.
5. Search for a phrase, then download TXT and SRT.
6. Return to the library and refresh to show persistence.
7. If time permits, open a disposable test recording, choose Delete, show Cancel first, then confirm deletion. Refresh and show that it is gone. Use a separate copy you intend to remove; do not delete the main demonstration recording or confidential history. Explain that an active job stops at its next checkpoint and locked-file cleanup can finish later.
8. Briefly open Decisions or Knowledge graph to explain the full project's direction. Point to the example/preview labels and disabled saving before showing the illustrative evidence trail. Return to Meetings for the working implementation.

Suggested timing: problem/proposal 1 minute; architecture/model 1–2 minutes; working upload/transcript/playback/export flow 3 minutes; access/deletion and labelled future UI 1 minute; validation/limitations and next milestone 1 minute. Do not spend the live slot reading every source line.

The Overview, Decisions, Tasks, Knowledge graph, Alerts and Review queue screens show the larger project's planned interface with labelled illustrative data. Meeting tabs beyond Transcript are also previews. Explain this boundary during evaluation; these examples are not extracted from the uploaded recording. Only audio transcription, meeting storage, playback/exports and local account protection are implemented at this stage.

Prepare a longer completed meeting in advance and clearly identify it as preprocessed. Do not rely on downloading model files during the exam. Test your own microphone, room acoustics, and accents before evaluation.

## Before entering the room

- Rehearse on the same machine and hostname, using downloaded local weights. Keep the start terminal open. Restart the API and worker together after backend edits.
- Sign in and check the worker indicator. A recent heartbeat does not prove weights are available or inference is progressing.
- Have a short public/consented English recording, a clearly identified completed fallback and a disposable copy for deletion. Keep setup codes, passwords, private recordings and logs off the projector.
- If fresh inference fails, show the actual error/retry path and explicitly identify any preprocessed fallback. Never present example decision records or controlled test transcripts as recognized speech.
- Open the guide and companion beforehand. Keep `PROJECT_SPEC.md` available for the complete decision states, evidence rules and research evaluation plan.

## Answers to rehearse

Explain Whisper versus faster-whisper versus CTranslate2; upload versus inference progress; the separate durable worker; ownership checks versus disk encryption; deletion checkpoints versus immediate interruption; job states versus decision states; preview interactions versus persisted features; and stubbed tests versus actual inference versus representative WER evaluation.

`STATUS.md` records 29 backend cases, seven browser workflows and the frontend build passing after the authentication-route fix. Those are recorded validation results. The browser audio workflow used actual local inference on a short public fixture; API/worker unit tests use stub engines. Account-route tests check logout URLs, history guards and session changes. No representative meeting accuracy percentage has been established.

## Public audio smoke test

The optional browser test uses the short JFK sample from whisper.cpp:
https://github.com/ggml-org/whisper.cpp/blob/master/samples/jfk.wav

Download it to `work/jfk.wav`:

```powershell
.\.venv\Scripts\python.exe -c "import urllib.request; urllib.request.urlretrieve('https://raw.githubusercontent.com/ggml-org/whisper.cpp/master/samples/jfk.wav', 'work/jfk.wav')"
```

This is a public speech fixture, not a team meeting or an accuracy benchmark. It is used to confirm the software pipeline works. Real meeting performance must be measured separately.

## Evaluation table to fill with your own recordings

Record audio duration, processing seconds, device/model configuration, reference word count, WER, and observed errors for at least three recordings: clean audio, multiple speakers, and background noise. Do not report a single clear speech fixture as representative meeting accuracy.

The evaluation helper ignores punctuation and case, retaining apostrophes inside tokens. Supply plain reference and hypothesis text without titles or timestamps:

```powershell
.\.venv\Scripts\python.exe -m scripts.evaluate work\reference.txt work\hypothesis.txt
```

WER is edit distance divided by reference word count. It can exceed 100% when there are many insertions. Report your normalization method with the results.
