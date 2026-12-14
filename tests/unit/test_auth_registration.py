from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'app-processor'))
    import auth_registration
    monkeypatch.setenv('ENV_MODE', 'local')
    monkeypatch.setenv('AUTH_MAIL_MODE', 'simulation')
    return auth_registration

@pytest.fixture
def client(module):
    db = MagicMock()
    app = FastAPI()
    app.include_router(module.create_registration_router(db))
    return TestClient(app), db

def test_simulation_only_local(module,monkeypatch):
    assert module.simulation_enabled()
    monkeypatch.setenv('ENV_MODE','cloud')
    assert not module.simulation_enabled()
    with pytest.raises(RuntimeError): module.mail_config()

def test_invalid_domain(client):
    c,db=client
    r=c.post('/auth/register',json={'first_name':'Demo','last_name':'User','email':'demo@example.com','password':'synthetic-password-123'})
    assert r.status_code==400
    db.assert_not_called()

def test_registration_requires_csrf(client):
    c,db=client
    r=c.post('/auth/register',json={'first_name':'Demo','last_name':'User','email':'demo@temple.edu','password':'synthetic-password-123'})
    assert r.status_code==403

def test_anonymous_session_cookie(client):
    c,db=client
    r=c.get('/auth/session')
    assert r.status_code==200
    assert r.json()['stage']=='anonymous'
    assert len(r.json()['csrf_token'])==43
    assert 'HttpOnly' in r.headers['set-cookie']
    assert 'no-store' in r.headers['cache-control']

def test_cloud_cookie_secure(module,monkeypatch):
    from fastapi import Response
    monkeypatch.setenv('ENV_MODE','cloud')
    r=Response(); module.set_session_cookie(r,'synthetic')
    assert 'Secure' in r.headers['set-cookie']

def test_csrf_wrong_token(module):
    from fastapi import HTTPException
    req=MagicMock(); req.cookies={module.COOKIE:'a'*43}; req.headers={'X-CSRF-Token':'b'*43}
    conn=MagicMock(); conn.execute.return_value.fetchone.return_value={'stage':'anonymous','csrf_token_hash':module.token_hash('c'*43)}
    with pytest.raises(HTTPException) as error: module.require_csrf(conn,req)
    assert error.value.status_code==403
