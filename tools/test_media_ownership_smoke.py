"""Run against the isolated local port 8001, with worker running."""
import base64
import time
import secrets
import requests
from test_admin_smoke import create_account, BASE, expect, post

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
    expect(post(a,'/auth/logout',h=ah),200,'Owner A logout')
    expect(a.get(BASE+'/assets',timeout=15),401,'Logged-out list denied')
    expect(post(b,'/auth/logout',h=bh),200,'Owner B logout')
    print('PASS: All media ownership smoke checks passed; no credentials printed.')
if __name__=='__main__': main()
