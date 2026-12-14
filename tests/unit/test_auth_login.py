from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]/'app-processor'))
    import auth_login
    return auth_login

def test_no_cookie_denied(module):
    req=MagicMock(); req.cookies={}; req.headers={}
    db=MagicMock()
    with pytest.raises(HTTPException) as e: module.session_row(db,req,('authenticated',))
    assert e.value.status_code==401
    db.execute.assert_not_called()

def test_password_stage_is_not_authenticated(module):
    req=MagicMock(); req.cookies={module.COOKIE:'a'*43}; req.headers={}
    db=MagicMock(); db.execute.return_value.fetchone.return_value={'stage':'password_verified'}
    with pytest.raises(HTTPException) as e: module.require_authenticated(db,req)
    assert e.value.status_code==401

def test_wrong_csrf(module):
    req=MagicMock(); req.cookies={module.COOKIE:'a'*43}; req.headers={'X-CSRF-Token':'b'*43}
    db=MagicMock(); db.execute.return_value.fetchone.return_value={'stage':'authenticated','csrf_token_hash':module.token_hash('c'*43)}
    with pytest.raises(HTTPException) as e: module.session_row(db,req,('authenticated',))
    assert e.value.status_code==403

def test_rotate_revokes_old_session(module,monkeypatch):
    from fastapi import Response
    monkeypatch.setenv('ENV_MODE','cloud')
    response=Response(); db=MagicMock()
    result=module.rotate(db,{'token_hash':'old'},'password_verified','user',response)
    assert result['stage']=='password_verified'
    assert len(result['csrf_token'])==43
    assert 'Secure' in response.headers['set-cookie'] and 'HttpOnly' in response.headers['set-cookie']
    assert db.execute.call_count==2
    assert 'revoked_at' in db.execute.call_args_list[0].args[0]

def test_totp_valid_and_replay(module):
    pyotp=pytest.importorskip('pyotp')
    secret=pyotp.random_base32(); now=1700000000; step=now//30
    code=pyotp.TOTP(secret).at(step*30)
    assert module.accepted_step(secret,code,None,now)==step
    assert module.accepted_step(secret,code,step,now) is None
    assert module.accepted_step(secret,'abcdef',None,now) is None

def test_totp_wrong_or_expired(module):
    pyotp=pytest.importorskip('pyotp')
    secret=pyotp.random_base32(); now=1700000000; step=now//30
    totp=pyotp.TOTP(secret)
    valid={totp.at(i*30) for i in (step-1,step,step+1)}
    wrong=next(f'{i:06d}' for i in range(1000000) if f'{i:06d}' not in valid)
    assert module.accepted_step(secret,wrong,None,now) is None
    assert module.accepted_step(secret,totp.at((step-1)*30),None,now)==step-1

def test_anonymous_cannot_get_profile(module):
    app=FastAPI(); app.include_router(module.create_login_router(MagicMock()))
    with TestClient(app) as client:
        assert client.get('/auth/me').status_code==401
