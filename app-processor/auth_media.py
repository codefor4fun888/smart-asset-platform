"""Session-based authorization for all media APIs."""
from fastapi import Request
from auth_login import require_authenticated

def create_media_dependency(get_db):
    def media_user(request: Request):
        with get_db() as conn:
            return require_authenticated(conn,request,csrf=request.method not in {'GET','HEAD','OPTIONS'})
    return media_user
