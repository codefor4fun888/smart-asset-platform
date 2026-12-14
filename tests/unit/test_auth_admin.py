from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]/'app-processor'))
    import auth_admin
    return auth_admin

@pytest.mark.parametrize('role',['user','pending_admin'])
def test_regular_or_pending_denied(module,monkeypatch,role):
    monkeypatch.setattr(module,'require_authenticated',lambda *a: {'role':role})
    with pytest.raises(HTTPException) as err: module.require_admin(MagicMock(),MagicMock())
    assert err.value.status_code==403

def test_admin_allowed(module,monkeypatch):
    monkeypatch.setattr(module,'require_authenticated',lambda *a: {'role':'admin'})
    assert module.require_admin(MagicMock(),MagicMock())['role']=='admin'

def test_no_self_modification(module,monkeypatch):
    uid=uuid4()
    monkeypatch.setattr(module,'lock_user_session',lambda *a: ({'id':uid,'role':'admin','totp_enabled':True},{}))
    with pytest.raises(HTTPException) as err: module.change_role(MagicMock(),MagicMock(),uid,'revoke')
    assert err.value.status_code==400

@pytest.mark.parametrize('action,old,new',[('approve','pending_admin','admin'),('revoke','admin','user')])
def test_role_transition(module,monkeypatch,action,old,new):
    target=uuid4()
    monkeypatch.setattr(module,'lock_user_session',lambda *a: ({'id':uuid4(),'role':'admin','totp_enabled':True},{}))
    db=MagicMock(); db.execute.return_value.fetchone.return_value={'id':target,'role':new}
    assert module.change_role(db,MagicMock(),target,action)['role']==new
    assert db.execute.call_args.args[1]==(new,target,old)

def test_bootstrap_existing_admin_denied(module):
    db=MagicMock(); db.execute.return_value.fetchone.return_value={'exists':1}
    with pytest.raises(ValueError,match='already exists'): module.initialize_first_admin(db,'test@temple.edu')
    assert db.execute.call_count==2

def test_bootstrap_requires_verified_enrolled_account(module):
    db=MagicMock(); db.execute.return_value.fetchone.return_value=None
    with pytest.raises(ValueError,match='complete TOTP'): module.initialize_first_admin(db,'test@temple.edu')
    assert 'email_verified_at IS NOT NULL AND totp_enabled' in db.execute.call_args.args[0]

def test_bootstrap_success(module):
    db=MagicMock(); uid=uuid4(); db.execute.return_value.fetchone.side_effect=[None,{'id':uid}]
    assert module.initialize_first_admin(db,'test@temple.edu')==uid

def test_anonymous_admin_denied(module):
    app=FastAPI(); app.include_router(module.create_admin_router(MagicMock()))
    with TestClient(app) as client: assert client.get('/admin/users').status_code==401
