"""Synthetic local-only HTTP smoke test. Never print credentials or enrollment secrets."""
import secrets
import requests
import pyotp
BASE='http://127.0.0.1:8001'
s=requests.Session()
email='smartvault-login-'+secrets.token_hex(6)+'@temple.edu'
password=secrets.token_urlsafe(24)
count=0

def expect(r,status,label):
    global count
    if r.status_code!=status:
        raise RuntimeError(f'{label}: expected {status}, received {r.status_code}')
    count+=1; print(f'PASS: {label} ({status})'); return r.json()

def post(path,data=None,headers=None):
    return s.post(BASE+path,json=data,headers=headers,timeout=20)

def head(result): return {'X-CSRF-Token':result['csrf_token']}

h=head(expect(s.get(BASE+'/auth/session',timeout=15),200,'Anonymous session'))
r=expect(post('/auth/register',{'first_name':'Synthetic','last_name':'Login','email':email,'password':password},h),202,'Registration')
token=r.get('local_verification_token'); assert token,'Local simulation required'
expect(post('/auth/login',{'email':email,'password':password},h),403,'Unverified email denied')
expect(post('/auth/verify-email',{'email':email,'password':password,'token':token},h),200,'Email verified')
expect(post('/auth/login',{'email':email,'password':'wrong-synthetic-password'},h),401,'Incorrect password denied')
old=s.cookies.get('smartvault_session')
r=expect(post('/auth/login',{'email':email,'password':password},h),200,'Password accepted'); assert r['stage']=='password_verified' and r['totp_setup_required']; assert s.cookies.get('smartvault_session')!=old
h=head(r)
expect(s.get(BASE+'/auth/me',timeout=15),401,'Password-only session denied profile')
expect(post('/auth/totp/setup'),403,'TOTP setup without CSRF denied')
r=expect(post('/auth/totp/setup',headers=h),200,'Authenticator enrollment'); secret=r['secret']; assert r['provisioning_uri'].startswith('otpauth://totp/')
assert expect(post('/auth/totp/setup',headers=h),200,'Enrollment secret stable')['secret']==secret
otp=pyotp.TOTP(secret)
valid={otp.at((int(__import__('time').time())//30+i)*30) for i in (-1,0,1)}
wrong=next(f'{i:06d}' for i in range(1000000) if f'{i:06d}' not in valid)
expect(post('/auth/totp/verify',{'code':wrong},h),401,'Incorrect TOTP denied')
code=otp.now(); old=s.cookies.get('smartvault_session')
r=expect(post('/auth/totp/verify',{'code':code},h),200,'TOTP accepted'); assert r['stage']=='authenticated' and r['role']=='user'; assert s.cookies.get('smartvault_session')!=old
h=head(r); assert expect(s.get(BASE+'/auth/me',timeout=15),200,'Authenticated profile')['role']=='user'
expect(post('/auth/logout',headers=h),200,'Logout')
expect(s.get(BASE+'/auth/me',timeout=15),401,'Logged-out profile denied')
h=head(expect(s.get(BASE+'/auth/session',timeout=15),200,'New anonymous session'))
r=expect(post('/auth/login',{'email':email,'password':password},h),200,'Returning user password accepted'); assert not r['totp_setup_required']; h=head(r)
expect(post('/auth/totp/setup',headers=h),409,'Already enrolled secret not disclosed')
expect(post('/auth/totp/verify',{'code':code},h),401,'Previously accepted TOTP rejected')
expect(post('/auth/logout',headers=h),200,'Partial session logout')
print(f'{count} HTTP checks passed; no credentials printed. Synthetic local account only.')
