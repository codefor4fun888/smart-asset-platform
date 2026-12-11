import os
import re
import shutil
from pathlib import Path


def get_storage_mode():
    mode = os.getenv("ENV_MODE", "local")

    if mode not in {"local", "cloud"}:
        raise ValueError("Invalid ENV_MODE")

    return mode


def get_storage_uri(object_name):

    if not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]*", object_name
    ):
        raise ValueError("Invalid object name")

    if get_storage_mode() == "local":

        upload_dir = Path(
            os.getenv(
                "UPLOAD_DIR",
                "/app/storage/uploads"
            )
        )

        return str(upload_dir / object_name)

    bucket_name = os.getenv("GCS_BUCKET")

    if not bucket_name:
        raise ValueError("GCS_BUCKET is required")

    return f"gs://{bucket_name}/{object_name}"


def save_file(
    source_path,
    object_name,
    content_type,
    client=None
):

    uri = get_storage_uri(object_name)

    if get_storage_mode() == "local":

        destination = Path(uri)

        destination.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        with Path(source_path).open("rb") as source:
            with destination.open("xb") as output:
                try:
                    shutil.copyfileobj(source, output)
                except Exception:
                    destination.unlink(missing_ok=True)
                    raise

        return uri

    if client is None:
        from google.cloud import storage

        client = storage.Client()

    bucket = client.bucket(
        os.environ["GCS_BUCKET"]
    )

    blob = bucket.blob(object_name)

    blob.upload_from_filename(
        str(source_path),
        content_type=content_type,
        if_generation_match=0,
        timeout=60
    )

    return uri