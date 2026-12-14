"""Manual smoke test, deliberately limited to an isolated local port."""
import secrets
import requests

BASE='http://127.0.0.1:8001'
s=requests.Session()
email='smartvault-test-'+secrets.token_hex(6)+'@temple.edu'
payload={'first_name':'Synthetic','last_name':'Tester','email':email,'password':secrets.token_urlsafe(24),'role':'admin'}
def expect(response,status,label):
    if response.status_code != status:
        raise RuntimeError(f'{label}: expected {status}, received {response.status_code}')
    print(f'PASS: {label} ({status})')

r=s.get(BASE+'/auth/session',timeout=15); expect(r,200,'Database-backed anonymous session')
csrf=r.json()['csrf_token']; headers={'X-CSRF-Token':csrf}
expect(s.post(BASE+'/auth/register',json=payload,timeout=15),403,'Missing CSRF denied')
expect(s.post(BASE+'/auth/register',json={**payload,'email':'synthetic@example.com'},headers=headers,timeout=15),400,'Non-Temple domain denied')
r=s.post(BASE+'/auth/register',json=payload,headers=headers,timeout=20); expect(r,202,'Temple registration accepted')
token=r.json().get('local_verification_token'); assert token, 'Local simulation must be explicitly enabled'
verify={'email':email,'password':payload['password'],'token':token}
expect(s.post(BASE+'/auth/verify-email',json={**verify,'token':'x'*43},headers=headers,timeout=20),400,'Incorrect token rejected')
expect(s.post(BASE+'/auth/verify-email',json=verify,headers=headers,timeout=20),200,'Email verified')
expect(s.post(BASE+'/auth/verify-email',json=verify,headers=headers,timeout=20),400,'Token reuse rejected')
print('7 HTTP checks passed; no credentials printed. Local email delivery is simulated.')
