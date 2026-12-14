"""Local isolated test only; never prints passwords, tokens or QR secrets."""
import secrets
import time
import requests
import pyotp

BASE='http://127.0.0.1:8001'
count=0
email='smartvault-reset-'+secrets.token_hex(6)+'@temple.edu'
old_password=secrets.token_urlsafe(24)
new_password=secrets.token_urlsafe(24)
a=requests.Session(); b=requests.Session()

def expect(response,status,label):
    global count
    if response.status_code!=status:
        raise RuntimeError(f'{label}: expected {status}, received {response.status_code}')
    count+=1; print(f'PASS: {label} ({status})'); return response.json()

def get(s,path,status,label):
    return expect(s.get(BASE+path,timeout=20),status,label)

def post(s,path,data,h,status,label):
    return expect(s.post(BASE+path,json=data,headers=h,timeout=20),status,label)

def head(r): return {'X-CSRF-Token':r['csrf_token']}

h=head(get(a,'/auth/session',200,'Anonymous session'))
r=post(a,'/auth/register',dict(first_name='Synthetic',last_name='Reset',email=email,password=old_password),h,202,'Registration')
post(a,'/auth/verify-email',dict(email=email,password=old_password,token=r['local_verification_token']),h,200,'Email verified')
h=head(post(a,'/auth/login',dict(email=email,password=old_password),h,200,'Original password accepted'))
r=post(a,'/auth/totp/setup',None,h,200,'Authenticator enrollment'); otp=pyotp.TOTP(r['secret'])
h=head(post(a,'/auth/totp/verify',dict(code=otp.now()),h,200,'Authenticated session'))
get(a,'/auth/me',200,'Original session active')
k=head(get(b,'/auth/session',200,'Recovery session'))
post(b,'/auth/forgot-password',dict(email=email),{},403,'Missing CSRF denied')
unknown=post(b,'/auth/forgot-password',dict(email='missing-'+secrets.token_hex(6)+'@temple.edu'),k,202,'Unknown account generic response')
assert 'local_reset_token' not in unknown
r=post(b,'/auth/forgot-password',dict(email=email),k,202,'Password reset requested'); token=r['local_reset_token']; assert r['message']==unknown['message']
post(b,'/auth/reset-password',dict(email=email,token=secrets.token_urlsafe(32),password=new_password),k,400,'Invalid reset token denied')
post(b,'/auth/reset-password',dict(email=email,token=token,password=new_password),k,200,'Password changed')
post(b,'/auth/reset-password',dict(email=email,token=token,password=new_password),k,400,'Reset token reuse denied')
get(a,'/auth/me',401,'Existing authenticated session revoked')
post(b,'/auth/login',dict(email=email,password=old_password),k,401,'Old password denied')
r=post(b,'/auth/login',dict(email=email,password=new_password),k,200,'New password accepted'); assert r['stage']=='password_verified' and not r['totp_setup_required']; k=head(r)
get(b,'/auth/me',401,'TOTP still required')
post(b,'/auth/totp/setup',None,k,409,'Existing authenticator preserved')
post(b,'/auth/logout',None,k,200,'Partial session logout')
print(f'{count} HTTP checks passed; synthetic local account only; no credentials printed.')
