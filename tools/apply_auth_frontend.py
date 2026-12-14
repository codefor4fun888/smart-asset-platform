"""Integrate authentication pages into existing dashboard without replacing media UI."""
from pathlib import Path
from tempfile import NamedTemporaryFile

root=Path('app-processor')
main=root/'main.py'
html=root/'templates/index.html'
appjs=root/'static/app.js'
searchjs=root/'static/search.js'
changes={}
def change(path, pairs):
    text=path.read_text(encoding='utf-8-sig')
    for old,new,expected in pairs:
        if text.count(old)!=expected:
            raise SystemExit(f'Unexpected content in {path}: {old[:60]!r}. No files changed.')
        text=text.replace(old,new)
    changes[path]=text.rstrip()+'\n'

if 'create_pages_router(get_db, BASE_DIR)' in main.read_text(encoding='utf-8-sig'):
    raise SystemExit('Frontend patch already present; no changes made.')
change(main, [
    ('from fastapi import FastAPI, File, UploadFile, HTTPException, Depends', 'from fastapi import FastAPI, File, UploadFile, HTTPException, Depends, Request\nfrom auth_pages import create_pages_router, dashboard_response', 1),
    ('def dashboard():\n    return FileResponse(\n        BASE_DIR / "templates" / "index.html"\n    )', 'def dashboard(request: Request):\n    return dashboard_response(get_db, request, BASE_DIR)',1),
    ('app.include_router(create_admin_router(get_db))', 'app.include_router(create_admin_router(get_db))\napp.include_router(create_pages_router(get_db, BASE_DIR))',1),
])
panel='''        <section id="account-panel" class="sv-account-panel p-3 mb-4" hidden aria-label="Account controls">
            <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
                <span id="account-email" class="fw-semibold"></span>
                <span id="account-role" class="badge text-bg-secondary"></span>
                <button id="apply-admin" type="button" class="btn btn-sm btn-outline-primary ms-auto" hidden>Request administrator access</button>
                <button id="sign-out" type="button" class="btn btn-sm btn-outline-secondary">Sign out</button>
            </div>
            <p id="account-status" role="status" class="mb-0"></p>
            <div id="admin-panel" class="mt-3" hidden>
                <div class="d-flex flex-wrap align-items-center gap-2 mb-2"><h2 class="h5 mb-0">Administrator dashboard</h2><button id="refresh-admin" class="btn btn-sm btn-outline-primary" type="button">Refresh accounts</button></div>
                <div class="table-responsive"><table class="table table-sm align-middle"><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Email status</th><th>Authenticator</th><th>Last login</th><th>Last logout</th><th>Action</th></tr></thead><tbody id="admin-rows"></tbody></table></div>
            </div>
        </section>'''
# Keep the account error/controls outside the initially hidden media main.
change(html,[('<script src="/static/app.js" defer></script>', '<link rel="stylesheet" href="/static/auth.css">\n    <script src="/static/account.js" defer></script>\n    <script src="/static/app.js" defer></script>',1),('<main class="container-xxl py-4">','<div class="container-xxl pt-4">\n'+panel+'\n    </div>\n    <main class="container-xxl pb-4" hidden>',1)])
change(appjs,[('await fetch(', 'await window.svFetch(',2)])
change(searchjs,[('await fetch(', 'await window.svFetch(',2)])
compile(changes[main],str(main),'exec')
for path,text in changes.items():
    path.write_text(text,encoding='utf-8')
print('Authentication frontend integrated; existing media dashboard preserved.')
