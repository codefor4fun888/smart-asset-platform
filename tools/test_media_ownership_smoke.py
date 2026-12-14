"""Run against an isolated local test port, with worker running."""
import base64
import time
import secrets
import requests
import os
from urllib.parse import urlparse
import test_admin_smoke as admin_smoke
from test_admin_smoke import create_account, expect, post

BASE = os.getenv('TEST_BASE_URL', 'http://127.0.0.1:8001').rstrip('/')
parsed = urlparse(BASE)
if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost') or parsed.port not in (8001,8004) or parsed.path or parsed.query or parsed.fragment or parsed.username:
    raise SystemExit('Use isolated local port 8001 or 8004 only')
admin_smoke.BASE = BASE

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII=')

def main():
    files=lambda: {'file':('ownership-'+secrets.token_hex(4)+'.png',PNG,'image/png')}
    expect(requests.get(BASE+'/assets',timeout=15),401,'Anonymous list denied')
    expect(requests.post(BASE+'/assets/upload',files=files(),timeout=15),401,'Anonymous upload denied')
    expect(requests.post(BASE+'/assets/search',json={'query':'test'},timeout=15),401,'Anonymous text search denied')
    expect(requests.post(BASE+'/assets/search/image',files=files(),timeout=15),401,'Anonymous image search denied')
    a,_,ah=create_account('OwnerA'); b,_,bh=create_account('OwnerB')
    expect(a.post(BASE+'/assets/upload',files=files(),timeout=15),403,'Upload without CSRF denied')
    expect(post(a,'/assets/search',{'query':'test'}),403,'Search without CSRF denied')
    expect(a.post(BASE+'/assets/search/image',files=files(),timeout=15),403,'Image search without CSRF denied')
    expect(post(a,'/assets/search',{'query':'test'},ah),503,'Authorized local search reaches cloud-mode guard')
    expect(a.post(BASE+'/assets/search/image',files=files(),headers=ah,timeout=15),503,'Authorized local image search reaches cloud-mode guard')
    aid=expect(a.post(BASE+'/assets/upload',files=files(),headers=ah,timeout=20),202,'Owner A upload')['id']
    bid=expect(b.post(BASE+'/assets/upload',files=files(),headers=bh,timeout=20),202,'Owner B upload')['id']
    for client,own,other in ((a,aid,bid),(b,bid,aid)):
        until=time.monotonic()+40
        while True:
            r=client.get(BASE+'/assets',timeout=10); assert r.status_code==200
            rows=r.json(); assert {x['id'] for x in rows}=={own},'Asset ownership isolation failed'
            if rows[0]['status']=='done': break
            assert rows[0]['status']!='failed' and time.monotonic()<until,'Worker processing failed or timed out'
            time.sleep(1)
        print('PASS: Owner sees only own completed asset; other owner excluded',flush=True)
        own_url=BASE+'/assets/'+own+'/content'
        other_url=BASE+'/assets/'+other+'/content'
        r=client.get(own_url,timeout=15); assert r.status_code==200 and r.content==PNG
        assert client.head(own_url,timeout=15).status_code==200
        assert client.get(other_url,timeout=15).status_code==404
        assert client.head(other_url,timeout=15).status_code==404
        assert requests.get(own_url,timeout=15).status_code==401
        print('PASS: Content GET/HEAD owner isolation and anonymous denial',flush=True)
    expect(post(a,'/auth/logout',h=ah),200,'Owner A logout')
    expect(a.get(BASE+'/assets',timeout=15),401,'Logged-out list denied')
    expect(post(b,'/auth/logout',h=bh),200,'Owner B logout')
    print('PASS: All media ownership smoke checks passed; no credentials printed.')
if __name__=='__main__': main()
