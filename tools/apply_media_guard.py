"""Apply the ownership patch without replacing installed auth routers."""
from pathlib import Path

p=Path('app-processor/main.py')
s=p.read_text(encoding='utf-8-sig')
changes=[('from fastapi import FastAPI, File, UploadFile, HTTPException', 'from fastapi import FastAPI, File, UploadFile, HTTPException, Depends\nfrom auth_media import create_media_dependency'), ('def insert_asset(\n', 'media_user = create_media_dependency(get_db)\n\n\ndef insert_asset(\n'), ('    size\n):', '    size,\n    owner_id\n):'), ("                status\n            )\n            VALUES (%s, %s, %s, %s, %s, 'pending')", "                status,\n                owner_id\n            )\n            VALUES (%s, %s, %s, %s, %s, 'pending', %s)"), ('                size\n            )', '                size,\n                owner_id\n            )'), ('def upload_asset(file: UploadFile = File(...)):', 'def upload_asset(file: UploadFile = File(...), user=Depends(media_user)):'), ('                    storage_uri,\n                    size\n                )', '                    storage_uri,\n                    size,\n                    user["id"]\n                )'), ('def list_assets():', 'def list_assets(user=Depends(media_user)):'), ('            FROM assets\n            ORDER BY created_at DESC\n            """', '            FROM assets\n            WHERE owner_id = %s\n            ORDER BY created_at DESC\n            """,\n            (user["id"],)'), ('create_search_router(get_db))', 'create_search_router(get_db, media_user))'), ('create_image_search_router(get_db))', 'create_image_search_router(get_db, media_user))')]
if 'media_user = create_media_dependency(get_db)' in s:
    print('Media patch already applied; no changes made.')
else:
    for a,b in changes:
        n=2 if a.startswith('                    storage_uri,') else 1
        if s.count(a)!=n:
            raise SystemExit('Unexpected main.py source; no changes written. Inspect git diff.')
        s=s.replace(a,b)
    compile(s,str(p),'exec')
    p.write_text(s,encoding='utf-8')
    print('Media authorization and owner filtering installed in main.py.')
