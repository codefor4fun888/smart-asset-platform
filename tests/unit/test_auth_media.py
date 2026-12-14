from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi import FastAPI, Depends, HTTPException
from fastapi.testclient import TestClient

@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]/'app-processor'))
    import auth_media
    return auth_media

@pytest.mark.parametrize('method,csrf',[('GET',False),('POST',True)])
def test_guard_checks_session_and_csrf(module,monkeypatch,method,csrf):
    db=MagicMock(); guard=MagicMock(return_value={'id':'owner'})
    monkeypatch.setattr(module,'require_authenticated',guard)
    app=FastAPI(); dep=module.create_media_dependency(db)
    @app.api_route('/media',methods=['GET','POST'])
    def route(user=Depends(dep)): return user
    assert TestClient(app).request(method,'/media').json()=={'id':'owner'}
    assert guard.call_args.kwargs=={'csrf':csrf}

def test_anonymous_denied(module):
    app=FastAPI(); dep=module.create_media_dependency(MagicMock())
    @app.get('/media')
    def route(user=Depends(dep)): return user
    assert TestClient(app).get('/media').status_code==401
