import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[2]

spec = importlib.util.spec_from_file_location(
    "asset_storage",
    ROOT / "app-processor" / "storage.py"
)

storage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(storage)


def test_local_storage(tmp_path, monkeypatch):

    monkeypatch.setenv("ENV_MODE", "local")

    monkeypatch.setenv(
        "UPLOAD_DIR",
        str(tmp_path / "uploads")
    )

    source = tmp_path / "sample.png"
    source.write_bytes(b"sample image content")

    uri = storage.save_file(
        source,
        "asset-123.png",
        "image/png"
    )

    assert Path(uri).exists()

    assert Path(uri).read_bytes() == (
        b"sample image content"
    )


def test_cloud_storage(tmp_path, monkeypatch):

    monkeypatch.setenv("ENV_MODE", "cloud")

    monkeypatch.setenv(
        "GCS_BUCKET",
        "smartvault-test-bucket"
    )

    source = tmp_path / "sample.png"
    source.write_bytes(b"sample image content")

    client = Mock()

    bucket = client.bucket.return_value
    blob = bucket.blob.return_value

    uri = storage.save_file(
        source,
        "asset-123.png",
        "image/png",
        client=client
    )

    client.bucket.assert_called_once_with(
        "smartvault-test-bucket"
    )

    bucket.blob.assert_called_once_with(
        "asset-123.png"
    )

    blob.upload_from_filename.assert_called_once_with(
        str(source),
        content_type="image/png",
        if_generation_match=0,
        timeout=60
    )

    assert uri == (
        "gs://smartvault-test-bucket/asset-123.png"
    )


def test_invalid_environment(monkeypatch):

    monkeypatch.setenv("ENV_MODE", "invalid")

    with pytest.raises(ValueError):
        storage.get_storage_mode()


def test_missing_bucket(monkeypatch):

    monkeypatch.setenv("ENV_MODE", "cloud")
    monkeypatch.delenv("GCS_BUCKET", raising=False)

    with pytest.raises(ValueError):
        storage.get_storage_uri("sample.png")


def test_invalid_object_name(monkeypatch):

    monkeypatch.setenv("ENV_MODE", "local")

    with pytest.raises(ValueError):
        storage.get_storage_uri("../sample.png")