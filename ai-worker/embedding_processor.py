import os
import math
import time
import random
import base64
import logging
from pathlib import Path

import google.auth
from google.auth.transport.requests import AuthorizedSession

logger = logging.getLogger(__name__)

TEXT_MODEL = "gemini-embedding-001"
MULTIMODAL_MODEL = "multimodalembedding@001"

TEXT_DIMENSIONS = 768
MULTIMODAL_DIMENSIONS = 1408

MAX_ATTEMPTS = 3
RETRYABLE_CODES = {429, 500, 502, 503, 504}


class EmbeddingAPIError(RuntimeError):
    def __init__(self, status_code):
        self.status_code = status_code
        super().__init__(
            f"Embedding API returned HTTP {status_code}"
        )


def create_session():
    credentials, _ = google.auth.default(
        scopes=[
            "https://www.googleapis.com/auth/cloud-platform"
        ]
    )

    return AuthorizedSession(credentials)


def predict(model, payload, session=None):
    project = os.environ["GCP_PROJECT_ID"]
    region = os.getenv("EMBEDDING_LOCATION", "us-central1")

    url = (
        f"https://{region}-aiplatform.googleapis.com/v1/"
        f"projects/{project}/locations/{region}/"
        f"publishers/google/models/{model}:predict"
    )

    owns_session = session is None

    if owns_session:
        session = create_session()

    try:
        for attempt in range(MAX_ATTEMPTS):
            response = session.post(
                url,
                json=payload,
                timeout=20
            )

            if response.status_code == 200:
                return response.json()["predictions"][0]

            if (
                response.status_code not in RETRYABLE_CODES
                or attempt == MAX_ATTEMPTS - 1
            ):
                logger.warning("Embedding request failed model=%s http_status=%s", model, response.status_code)
                raise EmbeddingAPIError(response.status_code)

            delay = min(2 ** attempt, 30) + random.random()

            logger.warning(
                "Embedding HTTP %s. Retrying in %.2f seconds",
                response.status_code,
                delay
            )

            time.sleep(delay)

    finally:
        if owns_session:
            session.close()


def validate_vector(values, dimensions):
    if not isinstance(values, list):
        raise ValueError("Embedding must be a list")

    if len(values) != dimensions:
        raise ValueError(
            f"Expected {dimensions} dimensions, "
            f"received {len(values)}"
        )

    if not all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        for value in values
    ):
        raise ValueError("Embedding contains invalid values")

    if not any(values):
        raise ValueError("Embedding cannot be a zero vector")

    return [float(value) for value in values]


def embed_text(text, query=False, session=None):
    text = text.strip()

    if not text:
        raise ValueError("Text cannot be empty")

    payload = {
        "instances": [
            {
                "content": text,
                "task_type": (
                    "RETRIEVAL_QUERY"
                    if query
                    else "RETRIEVAL_DOCUMENT"
                )
            }
        ],
        "parameters": {
            "outputDimensionality": TEXT_DIMENSIONS,
            "autoTruncate": True
        }
    }

    result = predict(TEXT_MODEL, payload, session)

    return validate_vector(
        result["embeddings"]["values"],
        TEXT_DIMENSIONS
    )


def embed_multimodal_text(text, session=None):
    text = text.strip()

    if not text:
        raise ValueError("Text cannot be empty")

    payload = {
        "instances": [
            {"text": text}
        ],
        "parameters": {
            "dimension": MULTIMODAL_DIMENSIONS
        }
    }

    result = predict(MULTIMODAL_MODEL, payload, session)

    return validate_vector(
        result["textEmbedding"],
        MULTIMODAL_DIMENSIONS
    )


def embed_image(file_path, media_type, session=None):
    if media_type not in {"image/jpeg", "image/png"}:
        raise ValueError("Unsupported image format")

    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError("Image file not found")

    encoded_image = base64.b64encode(
        path.read_bytes()
    ).decode("ascii")

    payload = {
        "instances": [
            {
                "image": {
                    "bytesBase64Encoded": encoded_image,
                    "mimeType": media_type
                }
            }
        ],
        "parameters": {
            "dimension": MULTIMODAL_DIMENSIONS
        }
    }

    result = predict(MULTIMODAL_MODEL, payload, session)

    return validate_vector(
        result["imageEmbedding"],
        MULTIMODAL_DIMENSIONS
    )


def embed_video(video_uri, session=None):
    """Mean-pool native video segment embeddings in the existing 1408-D space.

    The provider embeds at most the first 120 seconds starting at offset zero.
    The URI is supplied by the validated GCS event, not by a browser or AI output.
    """
    if not isinstance(video_uri, str) or not video_uri.startswith("gs://"):
        raise ValueError("A GCS video URI is required")

    result = predict(MULTIMODAL_MODEL, {
        "instances": [{"video": {
            "gcsUri": video_uri,
            "videoSegmentConfig": {"startOffsetSec": 0, "intervalSec": 16}
        }}]
    }, session)
    segments = result.get("videoEmbeddings")
    if not isinstance(segments, list) or not segments:
        raise ValueError("No video embedding segments returned")
    vectors = []
    for segment in segments:
        if not isinstance(segment, dict):
            raise ValueError("Invalid video embedding segment")
        vectors.append(validate_vector(segment.get("embedding"), MULTIMODAL_DIMENSIONS))
    pooled = [math.fsum(column) / len(vectors) for column in zip(*vectors)]
    return validate_vector(pooled, MULTIMODAL_DIMENSIONS)


def build_asset_text(metadata):
    parts = [
        metadata.get("summary", ""),
        metadata.get("description", ""),
        " ".join(metadata.get("tags", [])),
        " ".join(metadata.get("keywords", [])),
        metadata.get("transcription", "")
    ]

    return "\n".join(
        part.strip() for part in parts if part.strip()
    )


def generate_asset_embeddings(
    file_path, media_type, metadata, session=None, *, video_uri=None
):
    asset_text = build_asset_text(metadata)

    logger.info("AI stage=text_embedding")
    text_vector = embed_text(
        asset_text,
        session=session
    )

    logger.info("AI stage=multimodal_embedding media_type=%s", media_type)
    if media_type in {"image/jpeg", "image/png"}:
        multimodal_vector = embed_image(
            file_path,
            media_type,
            session=session
        )

    elif media_type == "video/mp4":
        multimodal_vector = embed_video(video_uri, session=session)

    else:
        short_description = (
            metadata.get("summary")
            or metadata.get("description")
            or asset_text
        )

        multimodal_vector = embed_multimodal_text(
            short_description,
            session=session
        )

    result = {
        "text_embedding": text_vector,
        "multimodal_embedding": multimodal_vector
    }
    if media_type == "video/mp4":
        result["multimodal_embedding_source"] = "native_video_segment_mean"
        result["multimodal_embedding_max_seconds"] = 120
    return result