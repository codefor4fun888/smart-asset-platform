import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="SmartVault AI")

BASE_DIR = Path(__file__).resolve().parent

app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "static"),
    name="static"
)

UPLOAD_DIR = Path(
    os.getenv("UPLOAD_DIR", "/app/storage/uploads")
)

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

MAX_FILE_SIZE = 20 * 1024 * 1024

ALLOWED_TYPES = {
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
    "application/pdf": {".pdf"},
    "audio/mpeg": {".mp3"},
    "audio/wav": {".wav"},
    "audio/x-wav": {".wav"},
}


def get_db():
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=5432,
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
        row_factory=dict_row,
    )


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(
        BASE_DIR / "templates" / "index.html"
    )


@app.get("/health")
def health():
    try:
        with get_db() as conn:
            conn.execute("SELECT 1")

        return {
            "status": "healthy",
            "database": "connected"
        }

    except psycopg.Error:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )


@app.post("/assets/upload", status_code=202)
def upload_asset(file: UploadFile = File(...)):

    extension = Path(
        file.filename or ""
    ).suffix.lower()

    if (
        file.content_type not in ALLOWED_TYPES
        or extension not in ALLOWED_TYPES[file.content_type]
    ):
        raise HTTPException(
            status_code=415,
            detail="Unsupported file type"
        )

    asset_id = uuid4()

    storage_path = UPLOAD_DIR / f"{asset_id}{extension}"

    size = 0

    try:
        with storage_path.open("wb") as output:

            while chunk := file.file.read(1024 * 1024):

                size += len(chunk)

                if size > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="File exceeds 20 MB limit"
                    )

                output.write(chunk)

        if size == 0:
            raise HTTPException(
                status_code=400,
                detail="Empty files are not allowed"
            )

        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO assets (
                    id,
                    original_name,
                    media_type,
                    storage_uri,
                    size_bytes,
                    status
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    asset_id,
                    file.filename,
                    file.content_type,
                    str(storage_path),
                    size,
                    "pending",
                ),
            )

    except HTTPException:
        storage_path.unlink(missing_ok=True)
        raise

    except (OSError, psycopg.Error):
        storage_path.unlink(missing_ok=True)

        raise HTTPException(
            status_code=500,
            detail="Unable to save asset"
        )

    return {
        "id": str(asset_id),
        "filename": file.filename,
        "status": "pending",
        "message": "Asset accepted for processing"
    }


@app.get("/assets")
def list_assets():

    with get_db() as conn:
        assets = conn.execute(
            """
            SELECT
                id,
                original_name,
                media_type,
                size_bytes,
                status,
                metadata,
                summary,
                error_message,
                created_at,
                updated_at
            FROM assets
            ORDER BY created_at DESC
            """
        ).fetchall()

    return assets