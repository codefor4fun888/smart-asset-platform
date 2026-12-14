"""Password login, TOTP and database-backed session transitions.
Media authorization is integrated in a later stage; do not deploy alone.
"""
import hmac
import os
import re
import time
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from auth_core import (decrypt_totp_secret, encrypt_totp_secret, new_token,
                       normalize_email, token_hash, verify_password)
from auth_registration import COOKIE, check_rate, is_local, rate_allowed, utcnow


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)


class Code(BaseModel):
    code: str = Field(min_length=6, max_length=6)


def session_row(conn, request, stages, *, csrf=True, lock=False):
    raw = request.cookies.get(COOKIE, '')
    supplied = request.headers.get('X-CSRF-Token', '')
    if len(raw) != 43:
        raise HTTPException(401, 'Authentication required')
    row = conn.execute('''SELECT token_hash,user_id,stage,csrf_token_hash FROM auth_sessions
        WHERE token_hash=%s AND revoked_at IS NULL AND expires_at>now()'''
        + (' FOR UPDATE' if lock else ''), (token_hash(raw),)).fetchone()
    if not row or row['stage'] not in stages:
        raise HTTPException(401, 'Authentication required')
    if csrf and (len(supplied) != 43 or not hmac.compare_digest(row['csrf_token_hash'], token_hash(supplied))):
        raise HTTPException(403, 'Invalid form token')
    return row


def rotate(conn, row, stage, user_id, response):
    raw, csrf = new_token(), new_token()
    duration = 600 if stage == 'password_verified' else 28800
    conn.execute('UPDATE auth_sessions SET revoked_at=now() WHERE token_hash=%s', (row['token_hash'],))
    conn.execute('''INSERT INTO auth_sessions(token_hash,user_id,stage,csrf_token_hash,expires_at)
        VALUES (%s,%s,%s,%s,%s)''', (token_hash(raw),user_id,stage,token_hash(csrf),utcnow()+timedelta(seconds=duration)))
    response.set_cookie(COOKIE, raw, max_age=duration, httponly=True, secure=not is_local(), samesite='lax', path='/')
    response.headers['Cache-Control'] = 'no-store'
    return {'stage':stage, 'csrf_token':csrf}


def lock_user_session(conn, request, stages):
    # Lock order user -> session, also used by password login and reset later.
    preliminary = session_row(conn, request, stages)
    user = conn.execute('''SELECT id,email,role,email_verified_at,totp_enabled,
        totp_secret_ciphertext,last_totp_step FROM users WHERE id=%s FOR UPDATE''',
        (preliminary['user_id'],)).fetchone()
    row = session_row(conn, request, stages, lock=True)
    if not user or user['email_verified_at'] is None or row['user_id'] != user['id']:
        raise HTTPException(401, 'Authentication required')
    return user, row


def accepted_step(secret, code, previous, now=None):
    import pyotp
    if not re.fullmatch(r'[0-9]{6}', code):
        return None
    current = int(time.time() if now is None else now) // 30
    totp = pyotp.TOTP(secret)
    # Accept at most one interval of clock drift; reject already accepted steps.
    for step in (current, current-1, current+1):
        if step >= 0 and (previous is None or step > previous) and hmac.compare_digest(totp.at(step*30), code):
            return step
    return None


def require_authenticated(conn, request, *, csrf=False):
    """Reusable guard for the later media/RBAC integration."""
    row = session_row(conn, request, ('authenticated',), csrf=csrf)
    user = conn.execute('''SELECT id,email,role FROM users WHERE id=%s
        AND email_verified_at IS NOT NULL AND totp_enabled''', (row['user_id'],)).fetchone()
    if not user:
        raise HTTPException(401, 'Authentication required')
    return user


def create_login_router(get_db):
    router = APIRouter(prefix='/auth', tags=['authentication'])

    @router.post('/login')
    def login(payload: Login, request: Request, response: Response):
        try:
            email = normalize_email(payload.email)
        except ValueError:
            raise HTTPException(401,'Invalid email or password') from None
        check_rate(get_db, request, 'login', email, 10)
        with get_db() as conn:
            user = conn.execute('''SELECT id,password_hash,email_verified_at,totp_enabled
                FROM users WHERE email=%s FOR UPDATE''',(email,)).fetchone()
            if not user or not verify_password(payload.password,user['password_hash']):
                raise HTTPException(401,'Invalid email or password')
            if not user['email_verified_at']:
                raise HTTPException(403,'Verify your email first')
            row = session_row(conn,request,('anonymous',),lock=True)
            result = rotate(conn,row,'password_verified',user['id'],response)
            result['totp_setup_required'] = not user['totp_enabled']
        return result

    @router.get('/state')
    def state(request: Request, response: Response):
        # Recover current stage and a fresh CSRF token after a browser reload.
        csrf = new_token()
        with get_db() as conn:
            row = session_row(conn,request,('anonymous','password_verified','authenticated'),csrf=False,lock=True)
            conn.execute('UPDATE auth_sessions SET csrf_token_hash=%s WHERE token_hash=%s', (token_hash(csrf),row['token_hash']))
            result = {'stage':row['stage'],'csrf_token':csrf}
            if row['user_id']:
                user = conn.execute('SELECT email,role,totp_enabled FROM users WHERE id=%s',(row['user_id'],)).fetchone()
                if not user:
                    raise HTTPException(401,'Authentication required')
                result['totp_setup_required'] = not user['totp_enabled']
                if row['stage']=='authenticated':
                    result.update(email=user['email'],role=user['role'])
        response.headers['Cache-Control']='no-store'
        return result

    @router.post('/totp/setup')
    def setup(request: Request, response: Response):
        import pyotp
        with get_db() as conn:
            user,_ = lock_user_session(conn,request,('password_verified',))
            if user['totp_enabled']:
                raise HTTPException(409,'Authenticator already configured')
            try:
                if user['totp_secret_ciphertext']:
                    secret = decrypt_totp_secret(user['totp_secret_ciphertext'])
                else:
                    secret = pyotp.random_base32()
                    encrypted = encrypt_totp_secret(secret)
                    conn.execute('UPDATE users SET totp_secret_ciphertext=%s,updated_at=now() WHERE id=%s',(encrypted,user['id']))
            except Exception:
                raise HTTPException(503,'Authenticator configuration unavailable') from None
            uri = pyotp.TOTP(secret).provisioning_uri(name=user['email'],issuer_name='SmartVault AI')
        response.headers['Cache-Control']='no-store'
        return {'secret':secret,'provisioning_uri':uri}

    @router.post('/totp/verify')
    def verify(payload: Code, request: Request, response: Response):
        # Persist attempt counters in a separate transaction, even for invalid codes.
        with get_db() as conn:
            row = session_row(conn,request,('password_verified',))
            allowed_user = rate_allowed(conn,'totp','user:'+str(row['user_id']),10)
            allowed_total = rate_allowed(conn,'totp','global',120)
        if not (allowed_user and allowed_total):
            raise HTTPException(429,'Too many attempts. Try again later.')
        with get_db() as conn:
            user,row = lock_user_session(conn,request,('password_verified',))
            if not user['totp_secret_ciphertext']:
                raise HTTPException(409,'Set up your authenticator first')
            try:
                secret = decrypt_totp_secret(user['totp_secret_ciphertext'])
                step = accepted_step(secret,payload.code,user['last_totp_step'])
            except Exception:
                raise HTTPException(503,'Authenticator configuration unavailable') from None
            if step is None:
                raise HTTPException(401,'Invalid or previously used authentication code')
            conn.execute('''UPDATE users SET totp_enabled=true,last_totp_step=%s,
                last_login_at=now(),updated_at=now() WHERE id=%s''',(step,user['id']))
            result = rotate(conn,row,'authenticated',user['id'],response)
            result.update(email=user['email'],role=user['role'])
        return result

    @router.get('/me')
    def me(request: Request, response: Response):
        with get_db() as conn:
            user = require_authenticated(conn,request)
        response.headers['Cache-Control']='no-store'
        return {'email':user['email'],'role':user['role'],'stage':'authenticated'}

    @router.post('/logout')
    def logout(request: Request, response: Response):
        with get_db() as conn:
            preliminary = session_row(conn,request,('anonymous','password_verified','authenticated'))
            if preliminary['user_id']:
                conn.execute('SELECT id FROM users WHERE id=%s FOR UPDATE',(preliminary['user_id'],))
            row = session_row(conn,request,('anonymous','password_verified','authenticated'),lock=True)
            conn.execute('UPDATE auth_sessions SET revoked_at=now() WHERE token_hash=%s',(row['token_hash'],))
            if row['stage']=='authenticated':
                conn.execute('UPDATE users SET last_logout_at=now() WHERE id=%s',(row['user_id'],))
        response.delete_cookie(COOKIE,path='/',httponly=True,secure=not is_local(),samesite='lax')
        response.headers['Cache-Control']='no-store'
        return {'message':'Signed out'}

    return router
