# Midterm demonstration

1. Start DecisionTrail using `start.ps1`. Verify the UI says Transcription ready.
2. Upload a 1–3 minute English meeting recording with a descriptive title.
3. Show the queued/processing state. Explain that inference runs locally.
4. Open the finished transcript and click a timestamp to hear the corresponding audio.
5. Search for a phrase, then download TXT and SRT.
6. Return to the library and refresh to show persistence.

Prepare a longer completed meeting in advance and clearly identify it as preprocessed. Do not rely on downloading model files during the exam. Test your own microphone, room acoustics, and accents before evaluation.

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
