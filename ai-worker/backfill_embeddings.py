import os
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from google.cloud import storage
from psycopg.types.json import Jsonb

from main import get_db
from gemini_processor import analyze_asset
from embedding_processor import generate_asset_embeddings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_ASSETS = 10


def backfill():
    if os.getenv("ENV_MODE") != "cloud":
        raise RuntimeError("Backfill requires cloud mode")

    bucket_name = os.environ["GCS_BUCKET"]
    client = storage.Client()

    with get_db() as conn:
        assets = conn.execute(
            """
            SELECT *
            FROM assets
            WHERE status = 'done'
            AND (
                text_embedding IS NULL
                OR multimodal_embedding IS NULL
            )
            ORDER BY created_at
            LIMIT %s
            """,
            (MAX_ASSETS,)
        ).fetchall()

    logger.info("Assets requiring backfill: %s", len(assets))

    completed = 0
    failed = 0

    for asset in assets:
        try:
            metadata = dict(asset["metadata"] or {})
            media_type = asset["media_type"]

            prefix = f"gs://{bucket_name}/"
            uri = asset["storage_uri"]

            if not uri.startswith(prefix):
                raise ValueError("Unexpected storage location")

            object_name = uri[len(prefix):]

            with TemporaryDirectory() as directory:
                path = Path(directory) / Path(object_name).name

                generation = metadata.get("generation")

                blob = client.bucket(bucket_name).blob(
                    object_name,
                    generation=int(generation) if generation else None
                )

                blob.download_to_filename(
                    str(path),
                    timeout=60
                )

                if not metadata.get("summary"):
                    metadata.update(
                        analyze_asset(path, media_type)
                    )

                vectors = generate_asset_embeddings(
                    path,
                    media_type,
                    metadata
                )

            with get_db() as conn:
                conn.execute(
                    """
                    UPDATE assets
                    SET text_embedding = %s::vector,
                        multimodal_embedding = %s::vector,
                        metadata = %s,
                        summary = %s,
                        updated_at = now()
                    WHERE id = %s
                    AND status = 'done'
                    AND (
                        text_embedding IS NULL
                        OR multimodal_embedding IS NULL
                    )
                    """,
                    (
                        str(vectors["text_embedding"]),
                        str(vectors["multimodal_embedding"]),
                        Jsonb(metadata),
                        metadata.get("summary"),
                        asset["id"]
                    )
                )

            completed += 1
            logger.info("Backfilled asset: %s", asset["id"])

        except Exception:
            failed += 1
            logger.exception(
                "Backfill failed for asset %s",
                asset["id"]
            )

    logger.info(
        "Backfill complete. Successful: %s, Failed: %s",
        completed,
        failed
    )

    if failed:
        raise RuntimeError("Some assets could not be backfilled")


if __name__ == "__main__":
    backfill()