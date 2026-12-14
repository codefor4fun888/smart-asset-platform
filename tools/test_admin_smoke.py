"""One-time synthetic integration test. Requires an isolated project with no administrator."""
import argparse
import re
import secrets
import subprocess
import requests
import pyotp

BASE='http://127.0.0.1:8001'
count=0

def expect(r,status,label):
    global count
    if r.status_code!=status:
        raise RuntimeError(f'{label}: expected {status}, received {r.status_code}')
    count+=1; print(f'PASS: {label} ({status})',flush=True); return r.json()

def post(s,path,data=None,h=None):
    return s.post(BASE+path,json=data,headers=h,timeout=20)

def head(r): return {'X-CSRF-Token':r['csrf_token']}

def create_account(label):
    s=requests.Session(); email='smartvault-rbac-'+secrets.token_hex(6)+'@temple.edu'; password=secrets.token_urlsafe(24)
    h=head(expect(s.get(BASE+'/auth/session',timeout=15),200,label+' anonymous session'))
    r=expect(post(s,'/auth/register',{'first_name':'Synthetic','last_name':label,'email':email,'password':password,'role':'admin'},h),202,label+' registration')
    token=r.get('local_verification_token'); assert token,'Local simulation required'
    expect(post(s,'/auth/verify-email',{'email':email,'password':password,'token':token},h),200,label+' email verification')
    h=head(expect(post(s,'/auth/login',{'email':email,'password':password},h),200,label+' password'))
    secret=expect(post(s,'/auth/totp/setup',h=h),200,label+' enrollment')['secret']
    r=expect(post(s,'/auth/totp/verify',{'code':pyotp.TOTP(secret).now()},h),200,label+' TOTP')
    assert r['role']=='user','Registration must not assign admin'
    return s,email,head(r)

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--project',required=True); args=parser.parse_args()
    if not re.fullmatch(r'smartvault-auth-test-\d{14}',args.project): raise SystemExit('Refusing non-test project')
    compose=['docker','compose','-p',args.project,'-f','docker-compose.yml','-f','tools/auth-registration-test.compose.yml','-f','tools/auth-login-test.compose.yml']
    def run(*args,check=True): return subprocess.run(compose+list(args),check=check,capture_output=True,text=True)
    assert run('exec','-T','app-processor','printenv','ENV_MODE').stdout.strip()=='local'
    assert run('exec','-T','app-processor','printenv','AUTH_MAIL_MODE').stdout.strip()=='simulation'
    assert '127.0.0.1:8001' in run('port','app-processor','8000').stdout
    assert run('exec','-T','postgres-db','psql','-U','asset_app','-d','smartvault','-Atqc',"SELECT count(*) FROM users WHERE role='admin'").stdout.strip()=='0','Test requires zero admins; do not reset real roles'
    expect(requests.get(BASE+'/admin/users',timeout=15),401,'Anonymous admin access denied')
    admin,email,ah=create_account('Operator')
    user,ue,uh=create_account('Applicant')
    expect(admin.get(BASE+'/admin/users',timeout=15),403,'Regular user cannot list accounts')
    result=run('exec','-T','app-processor','python','bootstrap_admin.py','--email',email,'--confirm-first-admin',check=False)
    if result.returncode: raise RuntimeError('First-admin operator command failed')
    print('PASS: Trusted first-admin initialization',flush=True)
    second=run('exec','-T','app-processor','python','bootstrap_admin.py','--email',ue,'--confirm-first-admin',check=False)
    assert second.returncode!=0,'Second bootstrap must fail'; print('PASS: Second first-admin initialization denied',flush=True)
    rows=expect(admin.get(BASE+'/admin/users',timeout=15),200,'First admin can list accounts')['users']
    uid=next(r['id'] for r in rows if r['email']==ue); aid=next(r['id'] for r in rows if r['email']==email)
    assert all(not {'password_hash','totp_secret_ciphertext','token_hash'} & r.keys() for r in rows)
    expect(post(user,'/admin/apply'),403,'Admin application requires CSRF')
    expect(post(user,'/admin/apply',h=uh),200,'Admin application submitted')
    expect(user.get(BASE+'/admin/users',timeout=15),403,'Pending applicant denied')
    expect(post(user,'/admin/approve',{'user_id':uid},uh),403,'Applicant cannot self-approve')
    expect(post(admin,'/admin/approve',{'user_id':uid}),403,'Admin approval requires CSRF')
    assert expect(post(admin,'/admin/approve',{'user_id':uid},ah),200,'Admin approves applicant')['role']=='admin'
    expect(user.get(BASE+'/admin/users',timeout=15),200,'Approved account gains admin access')
    expect(post(admin,'/admin/revoke',{'user_id':aid},ah),400,'Self-revocation denied')
    assert expect(post(admin,'/admin/revoke',{'user_id':uid},ah),200,'Admin revokes applicant')['role']=='user'
    expect(user.get(BASE+'/admin/users',timeout=15),403,'Revoked account immediately denied')
    assert expect(user.get(BASE+'/auth/me',timeout=15),200,'Revoked account remains regular user')['role']=='user'
    expect(post(user,'/auth/logout',h=uh),200,'Applicant logout')
    expect(post(admin,'/auth/logout',h=ah),200,'Operator logout')
    print(f'{count} HTTP checks passed plus 2 operator checks; synthetic local accounts only; no credentials printed.')

if __name__=='__main__': main()
