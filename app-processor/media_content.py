"""Private, owner-scoped media retrieval with bounded single byte ranges."""
import logging
import re
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from storage import get_storage_mode, get_storage_uri

MAX_SIZE = 20 * 1024 * 1024
TYPES = {"image/jpeg": (".jpg", ".jpeg"), "image/png": (".png",),
         "application/pdf": (".pdf",), "audio/mpeg": (".mp3",),
         "audio/wav": (".wav",), "audio/x-wav": (".wav",), "video/mp4": (".mp4",)}


def byte_range(value, size):
    if not value:
        return 0, size - 1, False
    match = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", value)
    if match:
        first, last = match.groups()
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
            if start <= end and start < size:
                return start, end, True
        elif last and int(last) > 0:
            return max(0, size - int(last)), size - 1, True
    raise HTTPException(416, "Unsupported or unsatisfiable byte range",
                        headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes", "Cache-Control": "no-store"})


def read_media(asset, start, end, head=False):
    """Resolve only the exact UUID-derived object in configured private storage."""
    uri = asset['storage_uri']
    asset_id = str(asset['id'])
    candidates = [(asset_id + ext, get_storage_uri(asset_id + ext))
                  for ext in TYPES[asset['media_type']]]
    name = next((name for name, expected in candidates if uri == expected), None)
    if name is None:
        raise ValueError('Unexpected storage URI')
    size = asset['size_bytes']
    if get_storage_mode() == 'local':
        path = Path(uri)
        if path.is_symlink() or path.resolve().parent != path.parent.resolve():
            raise ValueError('Unexpected storage path')
        with path.open('rb') as stream:
            import os
            if os.fstat(stream.fileno()).st_size != size:
                raise ValueError('Storage size mismatch')
            if head:
                return b''
            stream.seek(start)
            return stream.read(end - start + 1)
    from google.cloud import storage
    bucket = uri.split('/')[2]
    blob = storage.Client().bucket(bucket).blob(name)
    blob.reload(timeout=15, retry=None)
    if blob.size != size or blob.generation is None or blob.content_encoding not in (None, '', 'identity'):
        raise ValueError('Unexpected object metadata')
    if head:
        return b''
    return blob.download_as_bytes(start=start, end=end, raw_download=True,
                                  if_generation_match=blob.generation, timeout=30, retry=None)


def create_content_router(get_db, media_user):
    router = APIRouter()

    @router.api_route('/assets/{asset_id}/content', methods=['GET', 'HEAD'])
    def content(asset_id: UUID, request: Request, user=Depends(media_user)):
        with get_db() as conn:
            asset = conn.execute('''SELECT id, media_type, storage_uri, size_bytes
                FROM assets WHERE id = %s AND owner_id = %s AND status = 'done' ''',
                (asset_id, user['id'])).fetchone()
        if not asset:
            raise HTTPException(404, 'Asset not found')
        size = asset['size_bytes']
        media_type = asset['media_type']
        if media_type not in TYPES or not 0 < size <= MAX_SIZE:
            raise HTTPException(415, 'Unsupported media')
        # HEAD describes the full representation; ignore Range and If-Range.
        head = request.method == 'HEAD'
        value = None if head or request.headers.get('if-range') else request.headers.get('range')
        start, end, partial = byte_range(value, size)
        try:
            data = read_media(asset, start, end, head)
            if not head and len(data) != end - start + 1:
                raise ValueError('Unexpected content length')
        except Exception:
            logging.getLogger(__name__).warning('Unable to retrieve asset %s', asset_id)
            raise HTTPException(503, 'Media unavailable') from None
        headers = {'Accept-Ranges': 'bytes', 'Content-Length': str(end - start + 1),
                   'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
                   'Cross-Origin-Resource-Policy': 'same-origin', 'Referrer-Policy': 'no-referrer',
                   'Content-Security-Policy': "default-src 'none'; sandbox",
                   'Content-Disposition': 'inline'}
        if partial:
            headers['Content-Range'] = f'bytes {start}-{end}/{size}'
        return Response(data, status_code=206 if partial else 200, media_type=media_type, headers=headers)
    return router
