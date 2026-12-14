"""RBAC: all decisions use the current database role, never a browser role."""
from uuid import UUID
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from auth_login import lock_user_session, require_authenticated

# Serialize role changes, including first-admin initialization.
ROLE_LOCK = 624031006

class Target(BaseModel):
    user_id: UUID


def require_admin(conn, request):
    user = require_authenticated(conn, request)
    if user['role'] != 'admin':
        raise HTTPException(403, 'Administrator access required')
    return user


def change_role(conn, request, target, action):
    conn.execute('SELECT pg_advisory_xact_lock(%s)', (ROLE_LOCK,))
    actor, _ = lock_user_session(conn, request, ('authenticated',))
    if actor['role'] != 'admin' or not actor['totp_enabled']:
        raise HTTPException(403, 'Administrator access required')
    if target == actor['id']:
        raise HTTPException(400, 'Self-modification is not allowed')
    old, new = {'approve': ('pending_admin', 'admin'), 'revoke': ('admin', 'user')}[action]
    row = conn.execute('''UPDATE users SET role=%s, updated_at=now()
        WHERE id=%s AND role=%s AND email_verified_at IS NOT NULL AND totp_enabled
        RETURNING id,role''', (new, target, old)).fetchone()
    if not row:
        raise HTTPException(409, 'No eligible account was changed')
    return {'user_id': str(row['id']), 'role': row['role']}


def initialize_first_admin(conn, email):
    conn.execute('SELECT pg_advisory_xact_lock(%s)', (ROLE_LOCK,))
    if conn.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
        raise ValueError('An administrator already exists; use the approval workflow')
    row = conn.execute('''UPDATE users SET role='admin',updated_at=now()
        WHERE email=%s AND role IN ('user','pending_admin')
        AND email_verified_at IS NOT NULL AND totp_enabled RETURNING id''', (email,)).fetchone()
    if not row:
        raise ValueError('Account must exist, verify email and complete TOTP first')
    return row['id']


def create_admin_router(get_db):
    router = APIRouter(prefix='/admin', tags=['administration'])

    @router.post('/apply')
    def apply(request: Request, response: Response):
        with get_db() as conn:
            conn.execute('SELECT pg_advisory_xact_lock(%s)', (ROLE_LOCK,))
            user, _ = lock_user_session(conn, request, ('authenticated',))
            if not user['totp_enabled'] or user['role'] != 'user':
                raise HTTPException(409, 'Only regular users can apply')
            conn.execute("UPDATE users SET role='pending_admin',updated_at=now() WHERE id=%s", (user['id'],))
        response.headers['Cache-Control'] = 'no-store'
        return {'role': 'pending_admin'}

    @router.get('/users')
    def users(request: Request, response: Response):
        with get_db() as conn:
            require_admin(conn, request)
            rows = conn.execute('''SELECT id,first_name,last_name,email,role,
                email_verified_at IS NOT NULL AS email_verified,totp_enabled,
                created_at,last_login_at,last_logout_at FROM users ORDER BY created_at DESC''').fetchall()
        response.headers['Cache-Control'] = 'no-store'
        return {'users': rows}

    @router.post('/approve')
    def approve(payload: Target, request: Request, response: Response):
        with get_db() as conn:
            result = change_role(conn, request, payload.user_id, 'approve')
        response.headers['Cache-Control'] = 'no-store'
        return result

    @router.post('/revoke')
    def revoke(payload: Target, request: Request, response: Response):
        with get_db() as conn:
            result = change_role(conn, request, payload.user_id, 'revoke')
        response.headers['Cache-Control'] = 'no-store'
        return result

    return router
