import io
import wave
import pytest
from fastapi.testclient import TestClient
from backend.app.main import create_app, timestamp
from backend.app.store import Store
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

def test_upload_is_persistent_and_safe(client):
    response = client.post('/api/meetings', files={'file': ('../../meeting.wav', wav_bytes(), 'audio/wav')})
    assert response.status_code == 202
    meeting = response.json()
    assert meeting['status'] == 'queued'
    assert meeting['filename'] == 'meeting.wav'
    assert client.get('/api/meetings').json()[0]['id'] == meeting['id']
    assert 'segments' not in client.get('/api/meetings').json()[0]
    assert Store(client.app.state.store.path).get(meeting['id'])['title'] == 'meeting'

@pytest.mark.parametrize('name,content,code', [('notes.txt', b'hello', 415), ('empty.wav', b'', 422)])
def test_invalid_upload(client, name, content, code):
    assert client.post('/api/meetings', files={'file': (name, content)}).status_code == code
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
