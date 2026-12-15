import pytest

from backend.app.transcript_import import parse_transcript


def test_srt_keeps_cue_times_and_multiline_text():
    segments = parse_transcript(
        "1\n00:00:01,250 --> 00:00:03,000\nWe agreed to ship.\nNext Friday.\n\n"
        "2\n00:00:04.000 --> 00:00:05.250\nI will lead it.",
        ".srt",
    )

    assert segments == [
        {"id": 0, "start": 1.25, "end": 3.0, "text": "We agreed to ship.\nNext Friday."},
        {"id": 1, "start": 4.0, "end": 5.25, "text": "I will lead it."},
    ]


def test_plain_text_does_not_invent_timestamps():
    segments = parse_transcript("Alex: I will prepare the report.\nMina: Thanks.", ".txt")

    assert [segment["text"] for segment in segments] == [
        "Alex: I will prepare the report.",
        "Mina: Thanks.",
    ]
    assert all(segment["start"] is None and segment["end"] is None for segment in segments)


def test_exported_timestamped_text_can_be_imported():
    segments = parse_transcript(
        "Project meeting\n\n[00:00:01.250] Alex: Ship Friday.\n[00:00:02,500] Mina: Agreed.",
        ".txt",
    )

    assert [(segment["start"], segment["end"]) for segment in segments] == [
        (1.25, 1.25), (2.5, 2.5),
    ]


@pytest.mark.parametrize("content,suffix", [
    ("", ".txt"),
    ("1\ninvalid --> timestamp\nWords", ".srt"),
    ("1\n00:00:02,000 --> 00:00:01,000\nWords", ".srt"),
    ("text", ".pdf"),
])
def test_invalid_transcripts_are_rejected(content, suffix):
    with pytest.raises(ValueError):
        parse_transcript(content, suffix)

def test_timestamped_text_without_milliseconds_is_accepted():
    segments = parse_transcript("[00:00:04] Sara: We will move to PostgreSQL.\n[00:01:05] Ahmed: I'll handle it.", ".txt")

    assert [(segment["start"], segment["text"]) for segment in segments] == [
        (4.0, "Sara: We will move to PostgreSQL."),
        (65.0, "Ahmed: I'll handle it."),
    ]


def test_speaker_names_become_labels_with_the_name_removed_from_the_text():
    from backend.app.transcript_import import assign_speakers
    segments = parse_transcript("[00:00:04.000] Sara: We ship Friday.\n[00:00:08.000] Ahmed Khan: I'll test it.\n"
                                "[00:00:12.000] Sara: Good.\n", ".txt")
    labelled, names = assign_speakers(segments)
    assert names == {"SPEAKER_00": "Sara", "SPEAKER_01": "Ahmed Khan"}
    assert [(item["speaker_id"], item["text"], item["start"]) for item in labelled] == [
        ("SPEAKER_00", "We ship Friday.", 4.0), ("SPEAKER_01", "I'll test it.", 8.0), ("SPEAKER_00", "Good.", 12.0)]


def test_a_transcript_without_consistent_speaker_names_is_left_unchanged():
    from backend.app.transcript_import import assign_speakers
    segments = parse_transcript("We ship Friday.\nNote: the build is green.\nI will test it.\n", ".txt")
    labelled, names = assign_speakers(segments)
    assert names == {} and labelled == segments and all("speaker_id" not in item for item in labelled)
