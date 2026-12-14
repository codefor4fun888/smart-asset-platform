
import os
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from fastapi import FastAPI, Response
from google.cloud import storage
from google.api_core.exceptions import NotFound, PreconditionFailed
from psycopg.types.json import Jsonb

logger = logging.getLogger(__name__)

app = FastAPI(title="SmartVault Cloud Worker")

ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".pdf", ".mp3", ".wav", ".mp4"
}


def parse_event(payload, expected_bucket):
    message = payload.get("message", {})
    attributes = message.get("attributes", {})

    if attributes.get("eventType") != "OBJECT_FINALIZE":
        return None

    bucket = attributes.get("bucketId")
    object_name = attributes.get("objectId")
    generation = attributes.get("objectGeneration")

    if bucket != expected_bucket:
        return None

    if not object_name or not generation:
        return None

    path = Path(object_name)

    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        return None

    try:
        asset_id = UUID(path.stem)

        if object_name != f"{asset_id}{path.suffix}":
            return None

        generation = int(generation)

        if generation <= 0:
            return None

    except (ValueError, TypeError):
        return None

    return {
        "asset_id": asset_id,
        "bucket": bucket,
        "object_name": object_name,
        "generation": generation,
        "storage_uri": f"gs://{bucket}/{object_name}"
    }



def download_and_process(asset, event):
    from main import process_asset
    from gemini_processor import analyze_asset
    from embedding_processor import generate_asset_embeddings

    client = storage.Client()
    bucket = client.bucket(event["bucket"])
    blob = bucket.blob(
        event["object_name"],
        generation=event["generation"]
    )

    with TemporaryDirectory() as directory:
        local_path = Path(directory) / event["object_name"]

        blob.download_to_filename(
            str(local_path),
            if_generation_match=event["generation"],
            timeout=60
        )

        local_asset = dict(asset)
        local_asset["storage_uri"] = str(local_path)

        metadata = process_asset(local_asset)

        logger.info("AI stage=gemini asset=%s", event["asset_id"])
        if asset["media_type"] == "video/mp4":
            analysis = analyze_asset(
                local_path, asset["media_type"], video_uri=event["storage_uri"]
            )
        else:
            analysis = analyze_asset(local_path, asset["media_type"])

        metadata.update(analysis)
        logger.info("AI stage=embeddings asset=%s", event["asset_id"])

        if asset["media_type"] == "video/mp4":
            vectors = generate_asset_embeddings(
                local_path, asset["media_type"], metadata,
                video_uri=event["storage_uri"]
            )
        else:
            vectors = generate_asset_embeddings(
                local_path, asset["media_type"], metadata
            )

        metadata.update(vectors)
        metadata["processing_mode"] = "cloud"
        metadata["gcs_uri"] = event["storage_uri"]
        metadata["generation"] = str(event["generation"])

        return metadata


def handle_event(event):
    from main import get_db

    asset_id = event["asset_id"]

    with get_db() as conn:

        conn.autocommit = True

        lock = conn.execute(
            """
            SELECT pg_try_advisory_lock(
                hashtextextended(%s, 0)
            ) AS acquired
            """,
            (str(asset_id),)
        ).fetchone()

        if not lock["acquired"]:
            logger.info("Asset already processing: %s", asset_id)
            return 503

        asset = conn.execute(
            """
            SELECT *
            FROM assets
            WHERE id = %s
              AND storage_uri = %s
            """,
            (asset_id, event["storage_uri"])
        ).fetchone()

        if asset is None:
            logger.warning("Unknown asset: %s", asset_id)
            return 204

        if asset["status"] in ("done", "failed"):
            logger.info("Duplicate event ignored: %s", asset_id)
            return 204

        conn.execute(
            """
            UPDATE assets
            SET status = 'processing',
                updated_at = now()
            WHERE id = %s
            """,
            (asset_id,)
        )

        try:
            metadata = download_and_process(asset, event)
            text_vector = metadata.pop("text_embedding")
            multimodal_vector = metadata.pop("multimodal_embedding")

            conn.execute(
                """
                UPDATE assets
                SET status = 'done',
                    metadata = %s, summary = %s,
                    text_embedding = %s::vector,
                    multimodal_embedding = %s::vector,
                    error_message = NULL,
                    updated_at = now()
                WHERE id = %s
                """,
                (Jsonb(metadata),
                    metadata.get("summary"),
                    str(text_vector),
                    str(multimodal_vector),
                    asset_id)
            )

            logger.info("Cloud asset completed: %s", asset_id)

            return 204

        except (NotFound, PreconditionFailed):

            conn.execute(
                """
                UPDATE assets
                SET status = 'failed',
                    error_message = 'Cloud object unavailable',
                    updated_at = now()
                WHERE id = %s
                """,
                (asset_id,)
            )

            return 204

        except Exception as error:
            from google.genai.errors import APIError
            from embedding_processor import EmbeddingAPIError

            permanent_ai_error = (
                (
                    isinstance(error, EmbeddingAPIError)
                    and error.status_code in (
                        400, 401, 403, 404, 413, 415, 422
                    )
                )
                or
                isinstance(error, ValueError)
                or (
                    isinstance(error, APIError)
                    and error.code in (400, 401, 403, 404, 413, 415, 422)
                )
            )

            if permanent_ai_error:
                logger.warning(
                    "Permanent AI processing failure for asset %s type=%s http_status=%s",
                    asset_id, type(error).__name__,
                    error.status_code if isinstance(error, EmbeddingAPIError)
                    else error.code if isinstance(error, APIError) else "n/a"
                )

                conn.execute(
                    """
                    UPDATE assets
                    SET status = 'failed',
                        error_message = %s,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    ("AI processing failed: invalid input or configuration", asset_id)
                )

                return 204
            logger.warning(
                "Cloud processing failed: %s type=%s http_status=%s", asset_id,
                type(error).__name__,
                error.status_code if isinstance(error, EmbeddingAPIError)
                else error.code if isinstance(error, APIError) else "n/a"
            )

            conn.execute(
                """
                UPDATE assets
                SET status = 'pending',
                    error_message = 'Processing will retry',
                    updated_at = now()
                WHERE id = %s
                """,
                (asset_id,)
            )

            return 503


@app.get("/health")
def health():
    return {"status": "healthy", "mode": "cloud"}


@app.post("/events")
def receive_event(payload: dict):

    event = parse_event(
        payload,
        os.environ["GCS_BUCKET"]
    )

    if event is None:
        logger.warning("Ignoring unsupported event")
        return Response(status_code=204)

    status = handle_event(event)

    return Response(status_code=status)
