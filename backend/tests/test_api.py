import io
import wave
import pytest
from fastapi.testclient import TestClient
from backend.app.main import create_app, timestamp
from backend.app.store import Store
from backend.app.transcription import validate_gpu_runtime
from backend.app.worker import process_job
from scripts.evaluate import wer

@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        c.headers['X-DecisionTrail-Request'] = '1'
        code = (tmp_path / 'owner-setup-code.txt').read_text()
        response = c.post('/api/auth/register', json={'name': 'Test owner', 'email': 'owner@example.com', 'password': 'a-long-test-passphrase', 'setup_code': code})
        assert response.status_code == 201
        yield c

def wav_bytes():
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x00" * 16000)
    return output.getvalue()

def upload(client, data=None):
    return client.post('/api/meetings', data={'title': 'Project meeting'}, files={'file': ('meeting.wav', data if data is not None else wav_bytes(), 'audio/wav')})

def test_gpu_preflight_rejects_missing_cuda_device(monkeypatch):
    monkeypatch.setattr('ctranslate2.get_cuda_device_count', lambda: 0)
    with pytest.raises(RuntimeError, match='no CUDA-enabled NVIDIA GPU'):
        validate_gpu_runtime('cuda', 'float16')

def test_cpu_override_skips_cuda_runtime_validation():
    validate_gpu_runtime('cpu', 'int8')

def test_upload_is_persistent_and_safe(client):
    response = client.post('/api/meetings', files={'file': ('../../meeting.wav', wav_bytes(), 'audio/wav')})
    assert response.status_code == 202
    meeting = response.json()
    assert meeting['status'] == 'queued'
    assert meeting['filename'] == 'meeting.wav'
    assert client.get('/api/meetings').json()[0]['id'] == meeting['id']
    assert 'segments' not in client.get('/api/meetings').json()[0]
    assert Store(client.app.state.store.path).get(meeting['id'])['title'] == 'meeting'

@pytest.mark.parametrize('name,content,code', [('notes.pdf', b'hello', 415), ('empty.wav', b'', 422)])
def test_invalid_upload(client, name, content, code):
    assert client.post('/api/meetings', files={'file': (name, content)}).status_code == code
    assert client.get('/api/meetings').json() == []

def test_import_srt_creates_completed_text_meeting_with_timing(client):
    content = b'1\r\n00:00:01,250 --> 00:00:03,000\r\nMina: We will ship Friday.\r\n'
    response = client.post('/api/meetings/import', data={'title': 'Planning notes'},
                           files={'file': ('planning.srt', content, 'application/x-subrip')})

    assert response.status_code == 201
    meeting = response.json()
    assert meeting['source_type'] == 'text'
    assert meeting['status'] == 'completed'
    assert meeting['segments'] == [{
        'id': 0, 'start': 1.25, 'end': 3.0, 'text': 'We will ship Friday.', 'speaker_id': 'SPEAKER_00',
    }]
    assert client.get(f"/api/meetings/{meeting['id']}/audio").status_code == 409
    assert '00:00:01,250 --> 00:00:03,000' in client.get(
        f"/api/meetings/{meeting['id']}/export?format=srt"
    ).text
    assert (client.app.state.store.path.parent / 'uploads' / meeting['id']).read_bytes() == content

def test_import_plain_text_keeps_timestamps_unknown_and_is_owner_scoped(client):
    content = b'Alex: I will prepare the report.\nMina: Thanks.\n'
    meeting = client.post('/api/meetings/import', files={'file': ('notes.txt', content)}).json()
    assert meeting['source_type'] == 'text'
    assert [segment['start'] for segment in meeting['segments']] == [None, None]
    assert 'Alex: I will prepare the report.' in client.get(
        f"/api/meetings/{meeting['id']}/export?format=txt"
    ).text
    assert client.get(f"/api/meetings/{meeting['id']}/export?format=srt").status_code == 409
    # Untimed text imports can still cite a sentence; its timestamp stays unknown (never invented).
    untimed = client.post(f"/api/meetings/{meeting['id']}/decisions", json={
        'text': 'Prepare the report', 'evidence_segment_id': 0,
    })
    assert untimed.status_code == 201
    assert untimed.json()['evidence_start'] is None and untimed.json()['evidence_text'] == 'I will prepare the report.'
    point_timed = client.post('/api/meetings/import', files={
        'file': ('timed.txt', b'[00:00:01.250] A timed utterance.', 'text/plain'),
    }).json()
    assert point_timed['segments'][0]['start'] == point_timed['segments'][0]['end'] == 1.25
    assert client.get(f"/api/meetings/{point_timed['id']}/export?format=srt").status_code == 409

    client.post('/api/auth/logout')
    assert client.post('/api/auth/register', json={
        'name': 'Other member', 'email': 'import-other@example.com',
        'password': 'another-test-passphrase',
    }).status_code == 201
    assert client.get(f"/api/meetings/{meeting['id']}").status_code == 404

def test_import_rejects_malformed_and_unsupported_transcripts(client):
    assert client.post('/api/meetings/import', files={
        'file': ('bad.srt', b'1\nnot a timestamp\nWords', 'application/x-subrip'),
    }).status_code == 422
    assert client.post('/api/meetings/import', files={
        'file': ('notes.docx', b'not a supported transcript'),
    }).status_code == 415
    assert client.get('/api/meetings').json() == []

def test_title_length(client):
    assert client.post('/api/meetings', data={'title': 'x' * 121}, files={'file': ('a.wav', wav_bytes())}).status_code == 422

def test_size_limit_cleans_file(client, monkeypatch):
    monkeypatch.setattr('backend.app.main.MAX_UPLOAD_BYTES', 8)
    assert upload(client).status_code == 413
    assert not list((client.app.state.store.path.parent / 'uploads').iterdir())

def test_atomic_claim_and_restart_recovery(client):
    meeting_id = upload(client).json()['id']
    store = client.app.state.store
    assert store.claim()['id'] == meeting_id
    assert store.claim() is None
    store.recover()
    assert store.claim()['id'] == meeting_id

def test_processing_and_exports(client):
    class Engine:
        def transcribe(self, path, model, progress):
            assert path.exists()
            progress(50, 'Transcribing audio')
            return [{'id': 0, 'start': 0, 'end': 1, 'text': 'We will ship the prototype.'}]
    meeting_id = upload(client).json()['id']
    store = client.app.state.store
    assert client.get(f'/api/meetings/{meeting_id}/export').status_code == 409
    process_job(store, store.claim(), store.path.parent, Engine())
    result = client.get(f'/api/meetings/{meeting_id}').json()
    assert result['status'] == 'completed'
    assert result['duration'] == 1
    assert result['progress'] == 100
    assert 'We will ship' in client.get(f'/api/meetings/{meeting_id}/export').text
    assert '00:00:00,000 --> 00:00:01,000' in client.get(f'/api/meetings/{meeting_id}/export?format=srt').text
    assert client.get(f'/api/meetings/{meeting_id}/export?format=html').status_code == 422
    assert client.get(f'/api/meetings/{meeting_id}/audio').headers['content-type'] == 'audio/wav'
    assert client.post(f'/api/meetings/{meeting_id}/retry').status_code == 409

def test_decisions_are_evidence_linked_and_owner_scoped(client):
    class Engine:
        def transcribe(self, path, model, progress):
            return [{'id': 0, 'start': 1.25, 'end': 3.5, 'text': 'We will ship the prototype Friday.'}]

    meeting_id = upload(client).json()['id']
    store = client.app.state.store
    process_job(store, store.claim(), store.path.parent, Engine())
    payload = {
        'text': 'Ship the prototype Friday',
        'evidence_segment_id': 0,
        'owner': 'Mina',
        'deadline': '2026-12-11',
        'reason': 'Agreed in the meeting',
    }
    response = client.post(f'/api/meetings/{meeting_id}/decisions', json=payload)
    assert response.status_code == 201
    decision = response.json()
    assert decision['status'] == 'Active'
    assert decision['source'] == 'manual'
    assert decision['owner'] == 'Mina'
    assert decision['deadline'] == '2026-12-11'
    assert decision['evidence_text'] == 'We will ship the prototype Friday.'
    assert decision['evidence_start'] == 1.25
    assert client.get(f'/api/meetings/{meeting_id}/decisions').json() == [decision]
    assert client.post(
        f'/api/meetings/{meeting_id}/decisions',
        json={**payload, 'evidence_segment_id': 9},
    ).status_code == 422

    client.post('/api/auth/logout')
    response = client.post('/api/auth/register', json={
        'name': 'Other member',
        'email': 'other@example.com',
        'password': 'another-test-passphrase',
    })
    assert response.status_code == 201
    assert client.get(f'/api/meetings/{meeting_id}/decisions').status_code == 404

def test_task_crud_is_meeting_and_account_scoped(client):
    class Engine:
        def transcribe(self, path, model, progress):
            return [{'id': 0, 'start': 0, 'end': 1, 'text': 'We will deliver the release.'}]

    meeting_id = upload(client).json()['id']
    store = client.app.state.store
    process_job(store, store.claim(), store.path.parent, Engine())
    decision = client.post(f'/api/meetings/{meeting_id}/decisions', json={
        'text': 'Deliver the release', 'evidence_segment_id': 0,
    }).json()
    payload = {
        'title': 'Prepare the release checklist',
        'description': 'Confirm the build and deployment notes.',
        'assignee': 'Jordan',
        'due_date': '2026-12-15',
        'decision_id': decision['id'],
    }
    assert client.post(
        f'/api/meetings/{meeting_id}/tasks',
        json={**payload, 'decision_id': 'not-a-decision-in-this-meeting'},
    ).status_code == 422

    response = client.post(f'/api/meetings/{meeting_id}/tasks', json=payload)
    assert response.status_code == 201
    task = response.json()
    assert task['status'] == 'To Do'
    assert task['source'] == 'Manual'
    assert task['decision_id'] == decision['id']
    assert task['assignee'] == 'Jordan'
    assert client.get(f'/api/meetings/{meeting_id}/tasks').json() == [task]

    response = client.patch(f'/api/tasks/{task["id"]}', json={
        'status': 'In Progress', 'assignee': 'Sam',
    })
    assert response.status_code == 200
    assert response.json()['status'] == 'In Progress'
    assert response.json()['assignee'] == 'Sam'
    assert client.patch(f'/api/tasks/{task["id"]}', json={'status': None}).status_code == 422

    client.post('/api/auth/logout')
    response = client.post('/api/auth/register', json={
        'name': 'Other member',
        'email': 'task-other@example.com',
        'password': 'another-test-passphrase',
    })
    assert response.status_code == 201
    assert client.get(f'/api/meetings/{meeting_id}/tasks').status_code == 404
    assert client.patch(f'/api/tasks/{task["id"]}', json={'status': 'Completed'}).status_code == 404
    assert client.delete(f'/api/tasks/{task["id"]}').status_code == 404

    client.post('/api/auth/logout')
    assert client.post('/api/auth/login', json={
        'email': 'owner@example.com',
        'password': 'a-long-test-passphrase',
    }).status_code == 200
    assert client.delete(f'/api/tasks/{task["id"]}').status_code == 204
    assert client.get(f'/api/meetings/{meeting_id}/tasks').json() == []

    client.post(f'/api/meetings/{meeting_id}/tasks', json={'title': 'Temporary task'})
    assert client.delete(f'/api/meetings/{meeting_id}').status_code == 204
    assert store.list_tasks(meeting_id) == []
    assert store.list_decisions(meeting_id) == []

def test_corrupt_audio_and_retry(client):
    meeting_id = upload(client, b'not real audio').json()['id']
    store = client.app.state.store
    process_job(store, store.claim(), store.path.parent, None)
    assert store.get(meeting_id)['status'] == 'failed'
    assert 'decoded' in store.get(meeting_id)['error']
    assert client.post(f'/api/meetings/{meeting_id}/retry').status_code == 202
    assert client.post(f'/api/meetings/{meeting_id}/retry').status_code == 409
    assert store.get(meeting_id)['error'] is None

def test_model_failure_is_recoverable(client):
    class BrokenEngine:
        def transcribe(self, *args):
            raise RuntimeError('Missing model')
    meeting_id = upload(client).json()['id']
    store = client.app.state.store
    process_job(store, store.claim(), store.path.parent, BrokenEngine())
    assert store.get(meeting_id)['status'] == 'failed'
    assert 'model' in store.get(meeting_id)['error']

def test_empty_transcript_is_completed(client):
    class SilentEngine:
        def transcribe(self, *args):
            return []
    meeting_id = upload(client).json()['id']
    store = client.app.state.store
    process_job(store, store.claim(), store.path.parent, SilentEngine())
    assert store.get(meeting_id)['stage'] == 'No speech detected'
    assert store.get(meeting_id)['segments'] == []

def test_unknown_ids_and_worker_status(client):
    assert client.get('/api/meetings/not-an-id').status_code == 404
    assert client.get('/api/health').json()['worker_online'] is False
    client.app.state.store.heartbeat()
    assert client.get('/api/health').json()['worker_online'] is True

def test_timestamps_and_wer():
    assert timestamp(59.9996, True) == '00:01:00,000'
    assert wer('We will ship Friday.', 'we will ship Friday') == 0
    assert wer('We will ship Friday', 'We ship Friday') == .25
