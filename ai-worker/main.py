
import os
import time
import hashlib
import logging
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

POLL_INTERVAL = 2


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


def claim_asset():
    with get_db() as conn:
        return conn.execute(
            """
            WITH next_asset AS (
                SELECT id
                FROM assets
                WHERE status = 'pending'
                ORDER BY created_at
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            UPDATE assets
            SET status = 'processing',
                updated_at = now()
            FROM next_asset
            WHERE assets.id = next_asset.id
            RETURNING assets.*
            """
        ).fetchone()


def process_asset(asset):
    path = Path(asset["storage_uri"])

    if not path.is_file():
        raise FileNotFoundError("Asset file not found")

    checksum = hashlib.sha256()

    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            checksum.update(chunk)

    metadata = {
        "filename": asset["original_name"],
        "media_type": asset["media_type"],
        "size_bytes": path.stat().st_size,
        "sha256": checksum.hexdigest(),
        "processing_mode": "local"
    }

    return metadata


def mark_done(asset_id, metadata):
    with get_db() as conn:
        conn.execute(
            """
            UPDATE assets
            SET status = 'done',
                metadata = %s,
                error_message = NULL,
                updated_at = now()
            WHERE id = %s
            """,
            (Jsonb(metadata), asset_id)
        )


def mark_failed(asset_id, error):
    with get_db() as conn:
        conn.execute(
            """
            UPDATE assets
            SET status = 'failed',
                error_message = %s,
                updated_at = now()
            WHERE id = %s
            """,
            (error, asset_id)
        )


def run_worker():

    if os.getenv("ENV_MODE", "local") != "local":
        raise RuntimeError(
            "Only local processing is implemented"
        )

    logging.info("SmartVault AI worker started")
    logging.info("Waiting for pending assets")

    while True:
        try:
            asset = claim_asset()

            if asset is None:
                time.sleep(POLL_INTERVAL)
                continue

            asset_id = asset["id"]

            logging.info("Processing asset %s", asset_id)

            try:
                metadata = process_asset(asset)

                mark_done(asset_id, metadata)

                logging.info("Completed asset %s", asset_id)

            except Exception:
                logging.exception(
                    "Failed processing asset %s", asset_id
                )

                mark_failed(
                    asset_id,
                    "Local asset processing failed"
                )

        except psycopg.Error:
            logging.exception("Database connection error")
            time.sleep(5)


if __name__ == "__main__":

    mode = os.getenv("ENV_MODE", "local")

    if mode == "local":
        run_worker()

    elif mode == "cloud":
        import uvicorn

        uvicorn.run(
            "cloud_worker:app",
            host="0.0.0.0",
            port=int(os.getenv("PORT", "8080"))
        )

    else:
        raise ValueError(
            f"Unsupported ENV_MODE: {mode}"
        )