import os
import base64

import pytest


@pytest.fixture(scope="session")
def base_url():
    return os.getenv(
        "TEST_BASE_URL",
        "http://localhost:8000"
    ).rstrip("/")


@pytest.fixture
def sample_image():
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCA"
        "AAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII="
    )

@pytest.fixture(scope="session")
def auth_client(base_url):
    import secrets
    import requests
    import pyotp
    from urllib.parse import urlparse
    url=urlparse(base_url)
    assert url.scheme=='http' and url.hostname in ('localhost','127.0.0.1'), 'Use isolated local tests only'
    with requests.Session() as client:
        email='smartvault-ci-'+secrets.token_hex(8)+'@temple.edu'
        password=secrets.token_urlsafe(24)
        def post(path,data=None,expected=200):
            r=client.post(base_url+path,json=data,timeout=20)
            assert r.status_code==expected, f'{path}: HTTP {r.status_code}'
            return r.json()
        r=client.get(base_url+'/auth/session',timeout=10)
        assert r.status_code==200
        client.headers['X-CSRF-Token']=r.json()['csrf_token']
        data=post('/auth/register',{'first_name':'Synthetic','last_name':'Regression','email':email,'password':password},202)
        token=data.get('local_verification_token')
        assert token, 'Local simulation required'
        post('/auth/verify-email',{'email':email,'password':password,'token':token})
        data=post('/auth/login',{'email':email,'password':password})
        client.headers['X-CSRF-Token']=data['csrf_token']
        secret=post('/auth/totp/setup')['secret']
        data=post('/auth/totp/verify',{'code':pyotp.TOTP(secret).now()})
        client.headers['X-CSRF-Token']=data['csrf_token']
        yield client
        client.post(base_url+'/auth/logout',timeout=10)
