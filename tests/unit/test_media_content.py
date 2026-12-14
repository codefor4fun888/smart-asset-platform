from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / 'app-processor'))
    import media_content as m
    monkeypatch.setenv('ENV_MODE','local')
    monkeypatch.setenv('UPLOAD_DIR',str(tmp_path))
    aid, owner = uuid4(), uuid4()
    path = tmp_path / f'{aid}.mp4'
    path.write_bytes(b'0123456789')
    row = dict(id=aid, media_type='video/mp4', storage_uri=str(path), size_bytes=10)
    db = MagicMock()
    execute = db.return_value.__enter__.return_value.execute
    execute.return_value.fetchone.return_value = row
    app = FastAPI()
    app.include_router(m.create_content_router(db, lambda: {'id':owner}))
    return m, TestClient(app), f'/assets/{aid}/content', row, execute, owner

@pytest.mark.parametrize('value,status,body,content_range',[(None,200,b'0123456789',None),('bytes=2-4',206,b'234','bytes 2-4/10'),('bytes=8-',206,b'89','bytes 8-9/10'),('bytes=-3',206,b'789','bytes 7-9/10'),('bytes=8-100',206,b'89','bytes 8-9/10'),('bytes=-100',206,b'0123456789','bytes 0-9/10')])
def test_content(setup,value,status,body,content_range):
    _, client, url, row, execute, owner = setup
    r=client.get(url,headers={'Range':value} if value else {})
    assert r.status_code==status and r.content==body
    assert r.headers.get('content-range')==content_range
    assert r.headers['content-length']==str(len(body))
    assert r.headers['content-type']=='video/mp4'
    assert r.headers['cache-control']=='private, no-store'
    assert r.headers['x-content-type-options']=='nosniff'
    assert execute.call_args.args[1]==(row['id'],owner)
    assert 'owner_id = %s' in execute.call_args.args[0]

@pytest.mark.parametrize('value',['bytes=10-','bytes=5-2','bytes=-0','bytes=0-1,3-4','bad','bytes=-'])
def test_invalid_range(setup,value):
    _,client,url,*_=setup
    r=client.get(url,headers={'Range':value})
    assert r.status_code==416 and r.headers['content-range']=='bytes */10'

def test_head(setup):
    _,client,url,*_=setup
    r=client.head(url,headers={'Range':'bytes=2-4'})
    assert r.status_code==200 and r.content==b'' and r.headers['content-length']=='10'

def test_foreign_or_missing(setup, monkeypatch):
    m,client,url,row,execute,owner=setup
    execute.return_value.fetchone.return_value=None
    reader=MagicMock()
    monkeypatch.setattr(m,'read_media',reader)
    assert client.get(url).status_code==404
    reader.assert_not_called()

def test_anonymous(setup):
    m,_,url,*_=setup
    db=MagicMock()
    def deny(): raise HTTPException(401)
    app=FastAPI(); app.include_router(m.create_content_router(db,deny))
    assert TestClient(app).get(url).status_code==401
    db.assert_not_called()

def test_wrong_path(setup):
    _,client,url,row,*_=setup
    row['storage_uri'] += '.other'
    assert client.get(url).status_code==503

def test_wrong_size(setup):
    _,client,url,row,*_=setup
    row['size_bytes']=11
    assert client.get(url).status_code==503

def test_unsupported_type(setup):
    _,client,url,row,*_=setup
    row['media_type']='text/html'
    assert client.get(url).status_code==415

def test_cloud_range(setup, monkeypatch):
    m,_,_,row,*_=setup
    import google.cloud
    from types import SimpleNamespace
    monkeypatch.setenv('ENV_MODE','cloud'); monkeypatch.setenv('GCS_BUCKET','private-test')
    row['storage_uri']=f"gs://private-test/{row['id']}.mp4"
    client=MagicMock(); monkeypatch.setattr(google.cloud,'storage',SimpleNamespace(Client=lambda:client),raising=False)
    blob=client.bucket.return_value.blob.return_value
    blob.size=10; blob.generation=42; blob.content_encoding=None
    blob.download_as_bytes.return_value=b'234'
    assert m.read_media(row,2,4)==b'234'
    blob.download_as_bytes.assert_called_once_with(start=2,end=4,raw_download=True,if_generation_match=42,timeout=30,retry=None)
