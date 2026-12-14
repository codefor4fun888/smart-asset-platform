"""Password recovery: expiring tokens, session revocation, no MFA bypass."""
import logging
import os
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from auth_core import hash_password, new_token, normalize_email, token_hash
from auth_registration import check_rate, mail_config, require_csrf, simulation_enabled, utcnow

LOG = logging.getLogger(__name__)
MESSAGE = 'If an eligible account exists, check your email for a reset token.'


class ResetRequest(BaseModel):
    email: str = Field(max_length=254)


class ResetConfirm(ResetRequest):
    token: str = Field(min_length=43, max_length=43)
    password: str = Field(min_length=12, max_length=128)


def send_reset(email, token, config):
    if config is None:
        return
    host, username, password, sender = config
    message = EmailMessage()
    message['From'] = sender
    message['To'] = email
    message['Subject'] = 'SmartVault password reset'
    message.set_content('Your one-time password reset token is:\n\n' + token +
                        '\n\nIt expires in 15 minutes. Enter it in SmartVault. If you did not request a reset, ignore this email. Your authenticator remains required.')
    with smtplib.SMTP(host, int(os.getenv('SMTP_PORT', '587')), timeout=10) as smtp:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        smtp.login(username, password)
        smtp.send_message(message)


def reset_email(value):
    try:
        return normalize_email(value)
    except ValueError:
        raise HTTPException(400, 'Invalid email address') from None


def create_reset_router(get_db):
    router = APIRouter(prefix='/auth', tags=['authentication'])

    @router.post('/forgot-password', status_code=202)
    def request_reset(payload: ResetRequest, request: Request, response: Response):
        email = reset_email(payload.email)
        check_rate(get_db, request, 'password_reset', email, 10)
        try:
            config = mail_config()
        except RuntimeError:
            raise HTTPException(503, 'Email delivery unavailable') from None
        token = new_token()
        with get_db() as conn:
            require_csrf(conn, request)
            user = conn.execute('''SELECT id FROM users WHERE email=%s
                AND email_verified_at IS NOT NULL FOR UPDATE''', (email,)).fetchone()
            if user:
                # Multiple requests may coexist until one is used. A new request
                # must not invalidate a previously delivered legitimate token.
                conn.execute('''INSERT INTO auth_tokens(token_hash,user_id,purpose,expires_at)
                    VALUES (%s,%s,'password_reset',%s)''',
                    (token_hash(token), user['id'], utcnow()+timedelta(minutes=15)))
        response.headers['Cache-Control'] = 'no-store'
        result = {'message': MESSAGE}
        if user:
            try:
                send_reset(email, token, config)
            except Exception:
                # Same response for an unknown account or a delivery failure.
                LOG.warning('Password reset email delivery failed')
            if simulation_enabled():
                result['local_reset_token'] = token
        return result

    @router.post('/reset-password')
    def confirm_reset(payload: ResetConfirm, request: Request, response: Response):
        email = reset_email(payload.email)
        check_rate(get_db, request, 'password_reset', email, 10)
        with get_db() as conn:
            require_csrf(conn, request)
            # Same lock order as login/TOTP: user before token/session updates.
            user = conn.execute('''SELECT id FROM users WHERE email=%s
                AND email_verified_at IS NOT NULL FOR UPDATE''', (email,)).fetchone()
            if not user:
                raise HTTPException(400, 'Invalid or expired reset token')
            used = conn.execute('''UPDATE auth_tokens SET used_at=now()
                WHERE token_hash=%s AND user_id=%s AND purpose='password_reset'
                AND used_at IS NULL AND expires_at>now() RETURNING user_id''',
                (token_hash(payload.token),user['id'])).fetchone()
            if not used:
                raise HTTPException(400, 'Invalid or expired reset token')
            conn.execute('UPDATE users SET password_hash=%s,updated_at=now() WHERE id=%s',
                         (hash_password(payload.password),user['id']))
            conn.execute('''UPDATE auth_tokens SET used_at=now() WHERE user_id=%s
                AND purpose='password_reset' AND used_at IS NULL''', (user['id'],))
            conn.execute('''UPDATE auth_sessions SET revoked_at=now() WHERE user_id=%s
                AND revoked_at IS NULL''', (user['id'],))
        response.headers['Cache-Control']='no-store'
        return {'message':'Password reset. Sign in with your new password and authenticator.'}

    return router
