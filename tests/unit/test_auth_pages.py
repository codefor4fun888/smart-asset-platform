from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

@pytest.fixture
def module(monkeypatch):
    path=Path(__file__).resolve().parents[2]/'app-processor'
    monkeypatch.syspath_prepend(str(path))
    import auth_pages
    return auth_pages,path

def test_unauthenticated_root_redirects(module,monkeypatch):
    m,path=module
    def denied(*args,**kwargs): raise HTTPException(401)
    monkeypatch.setattr(m,'require_authenticated',denied)
    app=FastAPI()
    @app.get('/')
    def root(request:Request): return m.dashboard_response(MagicMock(),request,path)
    r=TestClient(app).get('/',follow_redirects=False)
    assert r.status_code==303 and r.headers['location']=='/login'
    assert r.headers['cache-control']=='no-store'

def test_authenticated_root_serves_dashboard(module,monkeypatch):
    m,path=module
    monkeypatch.setattr(m,'require_authenticated',lambda *a,**k:{'role':'user'})
    app=FastAPI()
    @app.get('/')
    def root(request:Request): return m.dashboard_response(MagicMock(),request,path)
    r=TestClient(app).get('/')
    assert r.status_code==200 and 'asset-table' in r.text and r.headers['cache-control']=='no-store'

def test_login_page(module):
    m,path=module;app=FastAPI();app.include_router(m.create_pages_router(MagicMock(),path))
    r=TestClient(app).get('/login')
    assert r.status_code==200 and 'totp-code' in r.text and r.headers['cache-control']=='no-store'

def test_qr_png(module):
    m,_=module
    assert m.qr_png('synthetic test only').startswith(b'\x89PNG\r\n\x1a\n')
