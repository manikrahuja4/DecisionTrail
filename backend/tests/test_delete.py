"""Deletion tests use isolated databases and stub inference, never private recordings."""
import threading
from pathlib import Path

import pytest

from backend.app.cleanup import cleanup_pending
from backend.app.store import Store
from backend.app.worker import process_job
from backend.tests.test_api import client, upload, wav_bytes
from backend.tests.test_auth import client_for, register


@pytest.mark.parametrize('status', ['queued', 'completed', 'failed'])
def test_delete_removes_record_and_its_files_only(client, status):
    store = client.app.state.store
    meeting_id = upload(client).json()['id']
    other_id = upload(client).json()['id']
    directory = store.path.parent
    audio = directory / 'audio' / f'{meeting_id}.wav'
    audio.write_bytes(wav_bytes())
    store.update(meeting_id, status=status, segments=[{'id':0,'start':0,'end':1,'text':'Stub test evidence'}])
    assert client.delete(f'/api/meetings/{meeting_id}').status_code == 204
    assert store.get(meeting_id) is None
    assert not audio.exists()
    assert not (directory / 'uploads' / meeting_id).exists()
    assert (directory / 'uploads' / other_id).exists()
    assert store.get(other_id) is not None
    for suffix in ('', '/audio', '/export', '/export?format=srt'):
        assert client.get(f'/api/meetings/{meeting_id}{suffix}').status_code == 404
    assert client.post(f'/api/meetings/{meeting_id}/retry').status_code == 404
    assert client.delete(f'/api/meetings/{meeting_id}').status_code == 404
    assert store.pending_deletions() == []


def test_delete_requires_owner_and_verified_request(client):
    meeting_id = upload(client).json()['id']
    url = f'/api/meetings/{meeting_id}'
    with client_for(client.app) as other:
        assert other.delete(url).status_code == 401
        assert register(other, 'other@example.com').status_code == 201
        assert other.delete(url).status_code == 404
    assert client.delete(url, headers={'X-DecisionTrail-Request':''}).status_code == 403
    assert client.delete(url, headers={'Origin':'https://evil.example'}).status_code == 403
    assert client.delete('/api/meetings/not-a-meeting-id').status_code == 404
    assert client.delete('/api/meetings/../../data').status_code in {404, 405}
    assert client.get(url).status_code == 200


def test_delete_during_inference_does_not_recreate_output(client):
    store = client.app.state.store
    meeting_id = upload(client).json()['id']
    entered, release = threading.Event(), threading.Event()

    class Engine:
        def transcribe(self, path, model, progress):
            entered.set()
            assert release.wait(10)
            progress(50, 'Stub progress checkpoint')
            raise AssertionError('Deleted inference must stop at the checkpoint')

    thread = threading.Thread(target=process_job, args=(store, store.claim(), store.path.parent, Engine()))
    thread.start()
    try:
        assert entered.wait(10)
        assert client.delete(f'/api/meetings/{meeting_id}').status_code == 204
        assert client.get(f'/api/meetings/{meeting_id}').status_code == 404
        assert store.pending_deletions() == [meeting_id]
    finally:
        release.set()
        thread.join(10)
    assert not thread.is_alive()
    assert store.get(meeting_id) is None
    assert not (store.path.parent / 'audio' / f'{meeting_id}.wav').exists()
    assert not (store.path.parent / 'uploads' / meeting_id).exists()
    assert store.pending_deletions() == []
    store.recover()
    assert store.claim() is None


def test_cleanup_survives_restart_and_locked_files(client, monkeypatch):
    store = client.app.state.store
    meeting_id = upload(client).json()['id']
    source = store.path.parent / 'uploads' / meeting_id
    original = Path.unlink

    def locked(path, *args, **kwargs):
        if path == source:
            raise PermissionError('Simulated Windows playback handle')
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'unlink', locked)
        assert client.delete(f'/api/meetings/{meeting_id}').status_code == 204
        assert source.exists()
        assert store.pending_deletions() == [meeting_id]
    restarted = Store(store.path)
    restarted.recover()
    cleanup_pending(restarted, store.path.parent)
    assert not source.exists()
    assert restarted.pending_deletions() == []
    assert restarted.claim() is None


def test_delete_after_claim_before_decoder_and_after_model_return(client):
    store = client.app.state.store
    directory = store.path.parent
    meeting_id = upload(client).json()['id']
    job = store.claim()
    assert client.delete(f'/api/meetings/{meeting_id}').status_code == 204
    process_job(store, job, directory, None)
    assert store.pending_deletions() == []
    assert not (directory / 'uploads' / meeting_id).exists()

    class Engine:
        def transcribe(self, *args):
            assert client.delete(f'/api/meetings/{second_id}').status_code == 204
            return []

    second_id = upload(client).json()['id']
    process_job(store, store.claim(), directory, Engine())
    assert store.get(second_id) is None
    assert not (directory / 'audio' / f'{second_id}.wav').exists()
    assert store.pending_deletions() == []
