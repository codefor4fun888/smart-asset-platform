import os
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from storage import (
    get_storage_mode,
    get_storage_uri,
    save_file
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="SmartVault AI")

BASE_DIR = Path(__file__).resolve().parent

app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "static"),
    name="static"
)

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
    mode = os.getenv("ENV_MODE", "local")

    if mode == "cloud":
        instance = os.environ["INSTANCE_CONNECTION_NAME"]
        host = f"/cloudsql/{instance}"
    elif mode == "local":
        host = os.environ["DB_HOST"]
    else:
        raise ValueError(f"Unsupported ENV_MODE: {mode}")

    return psycopg.connect(
        host=host,
        port=5432,
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        connect_timeout=5,
        row_factory=dict_row,
    )


def insert_asset(
    asset_id,
    filename,
    media_type,
    storage_uri,
    size
):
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
            VALUES (%s, %s, %s, %s, %s, 'pending')
            """,
            (
                asset_id,
                filename,
                media_type,
                storage_uri,
                size
            )
        )


def mark_upload_failed(asset_id):
    with get_db() as conn:
        conn.execute(
            """
            UPDATE assets
            SET status = 'failed',
                error_message = 'Cloud upload failed',
                updated_at = now()
            WHERE id = %s
              AND status = 'pending'
            """,
            (asset_id,)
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
    object_name = f"{asset_id}{extension}"

    try:
        mode = get_storage_mode()
        storage_uri = get_storage_uri(object_name)

    except ValueError:
        logger.exception("Invalid storage configuration")

        raise HTTPException(
            status_code=503,
            detail="Storage unavailable"
        )

    size = 0

    try:
        with TemporaryDirectory() as temporary_dir:

            temporary_path = (
                Path(temporary_dir) / object_name
            )

            with temporary_path.open("wb") as output:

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

            if mode == "cloud":

                # Register the asset before GCS emits an event.
                insert_asset(
                    asset_id,
                    file.filename,
                    file.content_type,
                    storage_uri,
                    size
                )

                try:
                    save_file(
                        temporary_path,
                        object_name,
                        file.content_type
                    )

                except Exception:
                    try:
                        mark_upload_failed(asset_id)
                    except psycopg.Error:
                        logger.exception(
                            "Unable to update failed asset"
                        )

                    raise

            else:

                # Save locally before the polling worker sees it.
                save_file(
                    temporary_path,
                    object_name,
                    file.content_type
                )

                insert_asset(
                    asset_id,
                    file.filename,
                    file.content_type,
                    storage_uri,
                    size
                )

    except HTTPException:
        raise

    except Exception:
        logger.exception(
            "Unable to save asset %s",
            asset_id
        )

        raise HTTPException(
            status_code=503,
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

from search_api import create_search_router

app.include_router(create_search_router(get_db))

from search_api import create_image_search_router

app.include_router(create_image_search_router(get_db))