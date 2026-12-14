from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]/'app-processor'))
    import auth_reset
    return auth_reset

@pytest.fixture
def setup(module, monkeypatch):
    db=MagicMock(); conn=db.return_value.__enter__.return_value
    monkeypatch.setattr(module,'check_rate',lambda *a:None)
    monkeypatch.setattr(module,'require_csrf',lambda *a:None)
    monkeypatch.setenv('ENV_MODE','local'); monkeypatch.setenv('AUTH_MAIL_MODE','simulation')
    app=FastAPI(); app.include_router(module.create_reset_router(db))
    return TestClient(app),conn


def test_unknown_account_generic(module,setup):
    client,conn=setup; conn.execute.return_value.fetchone.return_value=None
    r=client.post('/auth/forgot-password',json={'email':'absent@temple.edu'})
    assert r.status_code==202 and r.json()=={'message':module.MESSAGE}


def test_cloud_never_returns_token(module,setup,monkeypatch):
    client,conn=setup; conn.execute.return_value.fetchone.return_value={'id':'user'}
    monkeypatch.setenv('ENV_MODE','cloud')
    monkeypatch.setattr(module,'mail_config',lambda:('host','user','pass','sender'))
    monkeypatch.setattr(module,'send_reset',lambda *a:None)
    r=client.post('/auth/forgot-password',json={'email':'student@temple.edu'})
    assert r.status_code==202 and r.json()=={'message':module.MESSAGE}
    sql,args=conn.execute.call_args.args
    assert 'password_reset' in sql and len(args[0])==64


def test_invalid_token_does_not_change_password(module,setup):
    client,conn=setup; conn.execute.return_value.fetchone.side_effect=[{'id':'user'},None]
    r=client.post('/auth/reset-password',json={'email':'student@temple.edu','token':'a'*43,'password':'new-long-password'})
    assert r.status_code==400 and conn.execute.call_count==2


def test_reset_revokes_sessions_preserves_totp(module,setup):
    client,conn=setup; conn.execute.return_value.fetchone.side_effect=[{'id':'user'},{'user_id':'user'}]
    r=client.post('/auth/reset-password',json={'email':'student@temple.edu','token':'a'*43,'password':'new-long-password'})
    assert r.status_code==200
    calls=conn.execute.call_args_list
    assert module.hash_password and calls[2].args[1][0].startswith('$argon2id$')
    assert 'totp' not in calls[2].args[0]
    assert 'auth_sessions SET revoked_at' in calls[-1].args[0]


def test_missing_csrf_denied(module):
    app=FastAPI(); app.include_router(module.create_reset_router(MagicMock()))
    r=TestClient(app).post('/auth/forgot-password',json={'email':'student@temple.edu'})
    assert r.status_code==403
