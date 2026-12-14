"""Registration, email verification and persistent pre-login sessions.

This is the first route stage; it deliberately does not grant authenticated
sessions or protect legacy media routes yet. Do not deploy this stage alone.
"""
import hmac
import logging
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from auth_core import hash_password, new_token, normalize_email, token_hash, verify_password

COOKIE = 'smartvault_session'
LOG = logging.getLogger(__name__)


class Registration(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)


class Verification(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=128)
    token: str = Field(min_length=43, max_length=43)


def utcnow():
    return datetime.now(timezone.utc)


def is_local():
    return os.getenv('ENV_MODE', 'local') == 'local'


def simulation_enabled():
    return is_local() and os.getenv('AUTH_MAIL_MODE', 'smtp') == 'simulation'


def mail_config():
    if simulation_enabled():
        return None
    if os.getenv('AUTH_MAIL_MODE', 'smtp') != 'smtp':
        raise RuntimeError('Email delivery is not configured')
    values = tuple(os.getenv(key) for key in ('SMTP_HOST', 'SMTP_USER', 'SMTP_PASSWORD', 'SMTP_FROM'))
    if not all(values):
        raise RuntimeError('Email delivery is not configured')
    return values


def send_verification(email, token, config):
    if config is None:
        return
    host, username, password, sender = config
    message = EmailMessage()
    message['From'] = sender
    message['To'] = email
    message['Subject'] = 'SmartVault email verification'
    message.set_content('Your one-time verification token is:\n\n' + token +
                        '\n\nIt expires in 30 minutes. Enter it in SmartVault together with your registration email and password. If you did not register, ignore this email.')
    with smtplib.SMTP(host, int(os.getenv('SMTP_PORT', '587')), timeout=10) as smtp:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        smtp.login(username, password)
        smtp.send_message(message)


def set_session_cookie(response, raw):
    response.set_cookie(COOKIE, raw, max_age=1800, httponly=True,
                        secure=not is_local(), samesite='lax', path='/')


def require_csrf(conn, request):
    raw = request.cookies.get(COOKIE, '')
    csrf = request.headers.get('X-CSRF-Token', '')
    if len(raw) != 43 or len(csrf) != 43:
        raise HTTPException(403, 'Invalid session or form token')
    row = conn.execute('''SELECT stage, csrf_token_hash FROM auth_sessions
                          WHERE token_hash=%s AND revoked_at IS NULL AND expires_at>now()''',
                       (token_hash(raw),)).fetchone()
    if not row or row['stage'] != 'anonymous' or not hmac.compare_digest(row['csrf_token_hash'], token_hash(csrf)):
        raise HTTPException(403, 'Invalid session or form token')


def rate_allowed(conn, scope, key, limit):
    """Commit this check even on rejected attempts; a fixed 15-minute window."""
    row = conn.execute('''INSERT INTO auth_rate_limits(scope,key_hash,window_started_at,attempts)
        VALUES (%s,%s,now(),1)
        ON CONFLICT(scope,key_hash) DO UPDATE SET
          attempts=CASE WHEN auth_rate_limits.window_started_at <= now()-interval '15 minutes'
                   THEN 1 ELSE auth_rate_limits.attempts+1 END,
          window_started_at=CASE WHEN auth_rate_limits.window_started_at <= now()-interval '15 minutes'
                   THEN now() ELSE auth_rate_limits.window_started_at END
        RETURNING attempts''', (scope, token_hash(key))).fetchone()
    return row['attempts'] <= limit


def check_rate(get_db, request, scope, email, limit):
    # Bound both email and total attempts. No reliance on untrusted proxy headers.
    with get_db() as conn:
        require_csrf(conn, request)
        allowed_email = rate_allowed(conn, scope, 'email:' + email, limit)
        allowed_total = rate_allowed(conn, scope, 'global', 120)
    if not (allowed_email and allowed_total):
        raise HTTPException(429, 'Too many attempts. Try again later.')


def create_registration_router(get_db):
    router = APIRouter(prefix='/auth', tags=['authentication'])

    @router.get('/session')
    def session(request: Request, response: Response):
        # Bootstrap or rotate CSRF for an anonymous session. Never downgrade an
        # existing password-verified or authenticated session.
        raw = request.cookies.get(COOKIE, '')
        csrf = new_token()
        with get_db() as conn:
            row = None
            if len(raw) == 43:
                row = conn.execute('''SELECT stage FROM auth_sessions WHERE token_hash=%s
                    AND revoked_at IS NULL AND expires_at>now() FOR UPDATE''', (token_hash(raw),)).fetchone()
            if row:
                if row['stage'] != 'anonymous':
                    raise HTTPException(409, 'Session already in use')
                conn.execute('UPDATE auth_sessions SET csrf_token_hash=%s WHERE token_hash=%s',
                             (token_hash(csrf), token_hash(raw)))
            else:
                raw = new_token()
                conn.execute('''INSERT INTO auth_sessions(token_hash,csrf_token_hash,expires_at)
                    VALUES (%s,%s,%s)''', (token_hash(raw), token_hash(csrf), utcnow()+timedelta(minutes=30)))
        if not row:
            set_session_cookie(response, raw)
        response.headers['Cache-Control'] = 'no-store'
        return {'stage':'anonymous','csrf_token':csrf}

    @router.post('/register', status_code=202)
    def register(payload: Registration, request: Request, response: Response):
        try:
            email = normalize_email(payload.email)
            first, last = payload.first_name.strip(), payload.last_name.strip()
            if not first or not last:
                raise ValueError('Name is required')
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        check_rate(get_db, request, 'register', email, 5)
        try:
            config = mail_config()
        except RuntimeError:
            raise HTTPException(503, 'Email delivery unavailable') from None
        encoded = hash_password(payload.password)
        token = new_token()
        with get_db() as conn:
            # Server chooses role; conflict leaves existing credentials unchanged.
            row = conn.execute('''INSERT INTO users(id,first_name,last_name,email,password_hash,role)
                VALUES (%s,%s,%s,%s,%s,'user') ON CONFLICT(email) DO NOTHING RETURNING id''',
                (uuid4(), first, last, email, encoded)).fetchone()
            if not row:
                # Allow the original password holder to retry email delivery, but
                # never overwrite a registered account or its password.
                existing = conn.execute('''SELECT id,password_hash,email_verified_at FROM users
                    WHERE email=%s FOR UPDATE''', (email,)).fetchone()
                if existing and existing['email_verified_at'] is None and verify_password(payload.password, existing['password_hash']):
                    row = existing
            if row:
                conn.execute('''UPDATE auth_tokens SET used_at=now() WHERE user_id=%s
                    AND purpose='email_verification' AND used_at IS NULL''', (row['id'],))
                conn.execute('''INSERT INTO auth_tokens(token_hash,user_id,purpose,expires_at)
                    VALUES (%s,%s,'email_verification',%s)''',
                    (token_hash(token),row['id'],utcnow()+timedelta(minutes=30)))
        response.headers['Cache-Control'] = 'no-store'
        result = {'message':'If eligible, check your email for a verification token.'}
        if row:
            try:
                send_verification(email, token, config)
            except Exception:
                LOG.warning('Verification email delivery failed')
                raise HTTPException(503,'Email delivery unavailable; retry registration') from None
            if simulation_enabled():
                result['local_verification_token'] = token
        return result

    @router.post('/verify-email')
    def verify(payload: Verification, request: Request, response: Response):
        try:
            email = normalize_email(payload.email)
        except ValueError:
            raise HTTPException(400,'Invalid verification details') from None
        check_rate(get_db, request, 'email_verification', email, 10)
        with get_db() as conn:
            # Acquire locks in the same order as registration (user then token).
            user = conn.execute('''SELECT id,password_hash,email_verified_at FROM users
                  WHERE email=%s FOR UPDATE''',(email,)).fetchone()
            if not user or user['email_verified_at'] is not None or not verify_password(payload.password,user['password_hash']):
                raise HTTPException(400,'Invalid or expired verification details')
            used = conn.execute('''UPDATE auth_tokens SET used_at=now()
                WHERE token_hash=%s AND user_id=%s AND purpose='email_verification'
                AND used_at IS NULL AND expires_at>now() RETURNING user_id''',
                (token_hash(payload.token),user['id'])).fetchone()
            if not used:
                raise HTTPException(400,'Invalid or expired verification details')
            conn.execute('UPDATE users SET email_verified_at=now(),updated_at=now() WHERE id=%s',(user['id'],))
        response.headers['Cache-Control'] = 'no-store'
        return {'email_verified':True,'message':'Email verified. Login and TOTP are required next.'}

    return router
