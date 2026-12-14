import os
import logging
from typing import Literal
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import (
    APIRouter,
    HTTPException,
    File,
    UploadFile,
    Query,
    Depends
)

from pydantic import BaseModel, Field

from embedding_processor import (
    embed_text,
    embed_multimodal_text,
    embed_image,
    validate_vector,
    EmbeddingAPIError
)

logger = logging.getLogger(__name__)

MAX_SEARCH_IMAGE_SIZE = 5 * 1024 * 1024


# ==========================================
# SEARCH REQUEST MODEL
# ==========================================

class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    mode: Literal["text", "multimodal"] = "text"
    limit: int = Field(default=10, ge=1, le=50)


# ==========================================
# DATABASE VECTOR SEARCH
# ==========================================

def search_vectors(get_db, vector, mode, limit=10, *, owner_id):
    if owner_id is None:
        raise ValueError("Asset owner required")
    columns = {
        "text": ("text_embedding", 768),
        "multimodal": ("multimodal_embedding", 1408)
    }

    if mode not in columns:
        raise ValueError("Invalid search mode")

    column, dimensions = columns[mode]

    vector = validate_vector(vector, dimensions)

    if not 1 <= limit <= 50:
        raise ValueError("Invalid result limit")

    sql = f"""
        SELECT
            id,
            original_name,
            media_type,
            status,
            summary,
            metadata,
            created_at,
            {column} <=> %s::vector AS distance
        FROM assets
        WHERE owner_id = %s AND status = 'done'
        AND {column} IS NOT NULL
        ORDER BY distance ASC
        LIMIT %s
    """

    with get_db() as conn:
        rows = conn.execute(
            sql,
            (str(vector), owner_id, limit)
        ).fetchall()

    results = []

    for row in rows:
        result = dict(row)

        distance = float(result.pop("distance"))

        result["similarity"] = round(
            1 - distance, 6
        )

        results.append(result)

    return results


# ==========================================
# TEXT SEARCH API
# ==========================================

def create_search_router(get_db, media_user):
    router = APIRouter()

    @router.post("/assets/search")
    def semantic_search(request: SearchRequest, user=Depends(media_user)):

        if os.getenv("ENV_MODE", "local") != "cloud":
            raise HTTPException(
                status_code=503,
                detail="AI search requires cloud mode"
            )

        query = request.query.strip()

        if not query:
            raise HTTPException(
                status_code=400,
                detail="Search query cannot be empty"
            )

        try:
            if request.mode == "text":
                vector = embed_text(
                    query,
                    query=True
                )
            else:
                vector = embed_multimodal_text(query)

            results = search_vectors(
                get_db,
                vector,
                request.mode,
                request.limit, owner_id=user["id"]
            )

            return {
                "query": query,
                "mode": request.mode,
                "count": len(results),
                "results": results
            }

        except EmbeddingAPIError as error:
            logger.warning(
                "Search embedding failed: HTTP %s",
                error.status_code
            )

            raise HTTPException(
                status_code=503,
                detail="Search AI service unavailable"
            )

        except Exception:
            logger.exception("Semantic search failed")

            raise HTTPException(
                status_code=500,
                detail="Semantic search failed"
            )

    return router


# ==========================================
# CROSS-MODAL IMAGE SEARCH API
# ==========================================

def create_image_search_router(get_db, media_user):
    router = APIRouter()

    @router.post("/assets/search/image")
    def image_search(
        file: UploadFile = File(...),
        limit: int = Query(default=10, ge=1, le=50),
        user=Depends(media_user)
    ):

        if os.getenv("ENV_MODE", "local") != "cloud":
            raise HTTPException(
                status_code=503,
                detail="AI search requires cloud mode"
            )

        media_type = file.content_type

        extensions = {
            "image/jpeg": ".jpg",
            "image/png": ".png"
        }

        if media_type not in extensions:
            raise HTTPException(
                status_code=415,
                detail="Only JPEG and PNG images are supported"
            )

        data = file.file.read(
            MAX_SEARCH_IMAGE_SIZE + 1
        )

        if not data:
            raise HTTPException(
                status_code=400,
                detail="Image cannot be empty"
            )

        if len(data) > MAX_SEARCH_IMAGE_SIZE:
            raise HTTPException(
                status_code=413,
                detail="Search image exceeds 5 MB"
            )

        valid_signature = (
            (
                media_type == "image/png"
                and data.startswith(b"\x89PNG\r\n\x1a\n")
            )
            or (
                media_type == "image/jpeg"
                and data.startswith(b"\xff\xd8\xff")
            )
        )

        if not valid_signature:
            raise HTTPException(
                status_code=415,
                detail="Invalid image format"
            )

        try:
            with TemporaryDirectory() as directory:
                path = (
                    Path(directory)
                    / f"query{extensions[media_type]}"
                )

                path.write_bytes(data)

                vector = embed_image(
                    path,
                    media_type
                )

            results = search_vectors(
                get_db,
                vector,
                "multimodal",
                limit, owner_id=user["id"]
            )

            return {
                "query": file.filename,
                "mode": "image",
                "count": len(results),
                "results": results
            }

        except EmbeddingAPIError as error:
            logger.warning(
                "Image search failed: HTTP %s",
                error.status_code
            )

            if error.status_code in (
                400, 413, 415, 422
            ):
                raise HTTPException(
                    status_code=422,
                    detail="Image could not be processed"
                )

            raise HTTPException(
                status_code=503,
                detail="Image search service unavailable"
            )

        except Exception:
            logger.exception("Image search failed")

            raise HTTPException(
                status_code=500,
                detail="Image search failed"
            )

    return router