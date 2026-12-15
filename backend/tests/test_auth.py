import sqlite3
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.store import Store
from backend.app.auth import COOKIE_NAME, digest, password_hash, password_matches


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path)


def client_for(app):
    return TestClient(app, headers={'X-DecisionTrail-Request': '1'})


def register(client, email='owner@example.com', code=None):
    if code is None:
        path = client.app.state.auth.setup_path
        code = path.read_text() if path.exists() else ''
    return client.post('/api/auth/register', json={'name':'Owner', 'email':email, 'password':'a-long-test-passphrase', 'setup_code':code})


def test_registration_login_logout_and_revocation(app):
    with client_for(app) as client:
        assert client.get('/api/auth/status').json()['setup_required']
        assert client.get('/api/auth/me').status_code == 401
        result = register(client)
        assert result.status_code == 201
        assert 'password' not in str(result.json())
        cookie = result.headers['set-cookie']
        assert 'HttpOnly' in cookie and 'SameSite=strict' in cookie
        token = client.cookies.get(COOKIE_NAME)
        with app.state.store.connection() as db:
            assert db.execute('SELECT token_hash FROM sessions').fetchone()[0] == digest(token)
        assert client.get('/api/auth/me').json()['email'] == 'owner@example.com'
        assert client.post('/api/auth/logout').status_code == 200
        client.cookies.set(COOKIE_NAME, token)
        assert client.get('/api/auth/me').status_code == 401
        client.cookies.clear()
        bad = client.post('/api/auth/login', json={'email':'owner@example.com','password':'wrong'})
        unknown = client.post('/api/auth/login', json={'email':'unknown@example.com','password':'wrong'})
        assert bad.status_code == unknown.status_code == 401
        assert bad.json() == unknown.json()
        good = client.post('/api/auth/login', json={'email':'OWNER@EXAMPLE.COM','password':'a-long-test-passphrase'})
        assert good.status_code == 200
        assert client.cookies.get(COOKIE_NAME) != token


def test_existing_meetings_require_owner_setup_and_are_not_shared(tmp_path):
    store = Store(tmp_path / 'decisiontrail.db')
    meeting_id = str(uuid4())
    store.create(meeting_id, 'Confidential legacy meeting', 'private.wav', 20, 'base.en')
    app = create_app(tmp_path)
    with client_for(app) as owner, client_for(app) as other:
        assert register(owner, code='wrong').status_code == 403
        assert store.get(meeting_id)['owner_id'] is None
        owner_response = register(owner)
        assert owner_response.status_code == 201
        assert not app.state.auth.setup_path.exists()
        assert not owner.get('/api/auth/status').json()['setup_required']
        assert owner.get('/api/meetings').json()[0]['id'] == meeting_id
        assert register(other, 'other@example.com').status_code == 201
        assert other.get('/api/meetings').json() == []
        for suffix in ('', '/audio', '/export', '/export?format=srt'):
            assert other.get(f'/api/meetings/{meeting_id}{suffix}').status_code == 404
        assert other.post(f'/api/meetings/{meeting_id}/retry').status_code == 404
        assert owner.get(f'/api/meetings/{meeting_id}').status_code == 200
        assert owner.get('/api/meetings').headers['cache-control'] == 'no-store'


def test_all_meeting_routes_require_auth(app):
    with client_for(app) as client:
        for path in ('/api/health', '/api/meetings', '/api/meetings/abc', '/api/meetings/abc/audio', '/api/meetings/abc/export'):
            assert client.get(path).status_code == 401
        assert client.post('/api/meetings/abc/retry').status_code == 401
        assert client.post('/api/meetings', files={'file':('a.wav',b'test')}).status_code == 401
        for path in ('/data/decisiontrail.db','/data/owner-setup-code.txt','/data/uploads/file','/api/docs'):
            assert client.get(path).status_code == 404


def test_session_expiry_and_forgery(app):
    with client_for(app) as client:
        register(client)
        with app.state.store.connection() as db:
            db.execute('UPDATE sessions SET expires_at=?', (int(time.time()) - 1,))
        assert client.get('/api/auth/me').status_code == 401
        client.cookies.clear()
        client.cookies.set(COOKIE_NAME, 'made-up-token')
        assert client.get('/api/meetings').status_code == 401


def test_csrf_and_host_protection(app):
    with client_for(app) as client:
        register(client)
        assert client.post('/api/auth/logout', headers={'Origin':'https://evil.example'}).status_code == 403
        assert client.get('/api/auth/me').status_code == 200
        assert client.post('/api/auth/logout', headers={'X-DecisionTrail-Request':''}).status_code == 403
        assert client.get('/api/meetings', headers={'Host':'evil.example'}).status_code == 400
        assert client.post('/api/auth/logout', headers={'Origin':'http://127.0.0.1:8000'}).status_code == 200


def test_account_locks_after_five_failed_logins_and_lock_persists(app):
    """SRS REQ-4: 5 failed logins lock the account for 15 minutes, even with the right password."""
    with client_for(app) as client:
        register(client)
        client.post('/api/auth/logout')
        for _ in range(4):
            assert client.post('/api/auth/login', json={'email':'owner@example.com','password':'wrong'}).status_code == 401
        locked = client.post('/api/auth/login', json={'email':'owner@example.com','password':'wrong'})
        assert locked.status_code == 423 and '15 minutes' in locked.json()['detail']
        assert client.post('/api/auth/login', json={'email':'owner@example.com','password':'a-long-test-passphrase'}).status_code == 423
        another_app = create_app(app.state.store.path.parent)
        with client_for(another_app) as again:
            assert again.post('/api/auth/login', json={'email':'owner@example.com','password':'a-long-test-passphrase'}).status_code == 423
        with app.state.store.connection() as db:
            db.execute("UPDATE account_locks SET locked_until=1")
        assert client.post('/api/auth/login', json={'email':'owner@example.com','password':'a-long-test-passphrase'}).status_code == 200


def test_login_rate_limit_per_address_persists(app):
    with client_for(app) as client:
        register(client)
        for index in range(30):
            response = client.post('/api/auth/login', json={'email':f'nobody{index}@example.com','password':'wrong'})
            assert response.status_code == 401
        response = client.post('/api/auth/login', json={'email':'owner@example.com','password':'wrong'})
        assert response.status_code == 429
        assert 'retry-after' in response.headers
        another_app = create_app(app.state.store.path.parent)
        with client_for(another_app) as again:
            assert again.post('/api/auth/login', json={'email':'owner@example.com','password':'wrong'}).status_code == 429


def test_idle_session_expires_after_inactivity_but_background_polls_do_not_extend_it(app):
    with client_for(app) as client:
        register(client)
        assert client.get('/api/auth/me').status_code == 200
        with app.state.store.connection() as db:
            db.execute("UPDATE sessions SET last_seen=last_seen-1700")
        assert client.get('/api/health', headers={'X-DecisionTrail-Background': '1'}).status_code == 200
        with app.state.store.connection() as db:
            db.execute("UPDATE sessions SET last_seen=last_seen-200")
        assert client.get('/api/auth/me').status_code == 401


def test_password_rules_salts_and_duplicate_accounts(app):
    encoded = password_hash('a-long-test-passphrase')
    assert encoded != password_hash('a-long-test-passphrase')
    assert password_matches('a-long-test-passphrase', encoded)
    assert not password_matches('wrong', encoded)
    with client_for(app) as client:
        invalid = client.post('/api/auth/register', json={'name':'Owner','email':'a@example.com','password':'short-pass'})
        assert invalid.status_code == 422
        assert 'short-pass' not in invalid.text
        assert register(client).status_code == 201
        assert register(client, 'OWNER@EXAMPLE.COM').status_code == 409


def test_secure_cookie_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv('DECISIONTRAIL_SECURE_COOKIE','1')
    app = create_app(tmp_path)
    with client_for(app) as client:
        assert 'Secure' in register(client).headers['set-cookie']


def test_new_uploads_belong_to_the_authenticated_account(app):
    with client_for(app) as owner, client_for(app) as other:
        first = register(owner).json()
        register(other, 'other@example.com')
        meeting = owner.post('/api/meetings', files={'file':('meeting.wav',b'test')}).json()
        assert app.state.store.get(meeting['id'])['owner_id'] == first['id']
        assert other.get('/api/meetings').json() == []
        assert other.get('/api/meetings/' + meeting['id']).status_code == 404


def test_migrates_original_database(tmp_path):
    database = tmp_path / 'decisiontrail.db'
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE meetings (id TEXT PRIMARY KEY, title TEXT, filename TEXT, created_at TEXT, status TEXT, stage TEXT, progress REAL, size_bytes INTEGER, duration REAL, processing_seconds REAL, error TEXT, model TEXT, language TEXT, segments TEXT, started_at TEXT, finished_at TEXT)")
        db.execute("INSERT INTO meetings(id,title,segments) VALUES ('legacy','Keep me','[]')")
    app = create_app(tmp_path)
    with client_for(app) as client:
        register(client)
        assert client.get('/api/meetings').json()[0]['title'] == 'Keep me'

