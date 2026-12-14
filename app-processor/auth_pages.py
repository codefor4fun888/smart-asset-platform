"""Browser page access and locally generated authenticator QR image."""
from pathlib import Path
from io import BytesIO
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from auth_login import lock_user_session, require_authenticated
from auth_core import decrypt_totp_secret


def dashboard_response(get_db, request, base_dir):
    try:
        with get_db() as conn:
            require_authenticated(conn, request)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        return RedirectResponse('/login', status_code=303, headers={'Cache-Control':'no-store'})
    return FileResponse(Path(base_dir)/'templates/index.html', headers={'Cache-Control':'no-store'})


def qr_png(uri):
    import qrcode
    buffer = BytesIO()
    qrcode.make(uri).save(buffer, format='PNG')
    return buffer.getvalue()


def create_pages_router(get_db, base_dir):
    router = APIRouter(include_in_schema=False)

    @router.get('/login')
    def login_page():
        return FileResponse(Path(base_dir)/'templates/login.html', headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})

    @router.post('/auth/totp/qr')
    def enrollment_qr(request: Request):
        import pyotp
        with get_db() as conn:
            user, _ = lock_user_session(conn, request, ('password_verified',))
            if user['totp_enabled'] or not user['totp_secret_ciphertext']:
                raise HTTPException(409,'Authenticator setup is not available')
            try:
                secret = decrypt_totp_secret(user['totp_secret_ciphertext'])
                uri = pyotp.TOTP(secret).provisioning_uri(name=user['email'], issuer_name='SmartVault AI')
                image = qr_png(uri)
            except Exception:
                raise HTTPException(503,'Authenticator configuration unavailable') from None
        return Response(image, media_type='image/png', headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
    return router
