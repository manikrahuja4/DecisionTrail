# FYP1 Dataset Preparation

The dataset plan, annotation guideline, mock-meeting scenarios, recording protocol and AMI datasheet are in [docs/dataset/](dataset/). The AMI conversion is produced by `scripts/convert_ami.py`; inter-annotator agreement by `scripts/annotation_agreement.py`. Labelled data: the AMI subset labels are in `docs/dataset/ami-labels/` (built by `scripts/apply_ami_labels.py`), and the 30 scripted mock meetings with their labels are in `docs/dataset/mock/` (built by `scripts/build_mock_dataset.py`). The preprocessing used for utterance windows is described in [GRAPH_SCHEMA.md](GRAPH_SCHEMA.md).

The annotation dataset is a prerequisite for speaker, decision-extraction, and model evaluation work. This workflow exports only selected completed meetings from the local SQLite database. It copies transcript text and timing into a CSV; it does not invent labels, run inference, or modify the database.

## Export

Choose meeting IDs from the local meeting pages and export only recordings approved for research use:

```powershell
.\.venv\Scripts\python.exe scripts\export_annotation_template.py `
  --database data\decisiontrail.db `
  --meeting-id <meeting-id> `
  --output work\annotations.csv
```

Repeat `--meeting-id` to include additional meetings. Existing output files are protected; use a new path or pass `--force` when replacement is intentional. Keep recordings, transcripts, and completed annotations local and out of Git unless the dataset license and consent explicitly allow sharing.

## Annotation Columns

The exporter fills `utterance_key`, meeting/segment IDs, timestamps, and the exact transcript text. All label columns are left blank for human annotation:

- `speaker_label` and `speaker_name`: diarization label and confirmed identity, or `Unknown`.
- `is_decision`: `yes` or `no` for the utterance window.
- `decision_text`, `owner`, `deadline`, and `reason`: decision fields; use `Unassigned` when responsibility is vague.
- `tasks` and `dependencies`: concise text for task/dependency statements, or blank when absent.
- `update_type`: `no_relation`, `progress`, `risk`, `blocker`, `postponement`, `completion`, `cancellation`, `change`, or `replacement`.
- `status`: one of `Active`, `At Risk`, `Blocked`, `Delayed`, `Completed`, `Cancelled`, or `Superseded` when the example provides enough evidence.
- `annotator` and `notes`: annotator identifier and ambiguity/context notes.

Do not infer completion from silence. Keep labels tied to the utterance evidence and retain uncertainty for adjudication rather than guessing.

## Local Inference Setup

Local extraction uses the Ollama HTTP API only at a loopback address. Install Ollama separately and explicitly pull the selected model with `scripts/setup_local_llm.ps1`. The adapter defaults to `qwen2.5:1.5b`; override `DECISIONTRAIL_OLLAMA_MODEL` only when the replacement model has been downloaded. It returns decision, owner, deadline, reason, task and dependency drafts with segment IDs. Only timestamped completed transcripts can be extracted, and a person must review each draft before saving. API tests mock the local response; they do not measure model quality.

Diarization uses sherpa-onnx on the CPU (pyannote segmentation-3.0 exported to ONNX with a CAM++ speaker-embedding model). `setup.ps1` installs it, and `scripts/download_diarization_model.py` downloads hash-pinned models into `data/models/diarization`; no Hugging Face token is needed. With a known speaker count each Whisper segment is embedded and clustered; otherwise speaker turns are aligned to segments by time overlap. Speaker identity mapping is manual; no voice biometrics are used.

## Extraction Evaluation Input

`scripts/evaluate_extraction.py` evaluates human-labelled records supplied as JSONL. It groups by `scenario_id` and rejects a scenario assigned to multiple splits. Each row has `scenario_id`, `split` (`train`, `validation`, or `test`), `gold_decisions`, and `predicted_decisions`. Each decision requires `evidence_segment_ids`; `owner` and `deadline` are optional exact-match fields. Decision detection is scored by exact evidence-span match, with precision, recall and F1 plus owner/deadline accuracy on matched spans.

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_extraction.py --input work\extraction-eval.jsonl
```

The evaluator does not create labels or run model inference. Do not report metrics until human-reviewed records exist and the test scenarios are held out.

## FYP1 Dataset Targets

Follow the proposal’s targets: AMI decision annotations plus at least eight mock software-project scenarios spanning three to five consecutive meetings each; at least 1,500 labelled utterance windows including decisions and non-decisions; scenario-level train/validation/test splits; and double annotation of a subset with agreement reported. Human-check any synthetic training examples. The exporter, local inference adapter, and evaluator are tooling only; they do not supply or certify these data. Fine-tuning and research evaluation remain blocked until the approved annotations and sufficient compute are available.