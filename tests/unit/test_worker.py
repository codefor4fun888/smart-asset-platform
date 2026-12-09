import hashlib
import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]

spec = importlib.util.spec_from_file_location(
    "worker",
    ROOT / "ai-worker" / "main.py"
)

worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


def test_process_asset(tmp_path):

    file = tmp_path / "sample.png"
    content = b"sample test content"

    file.write_bytes(content)

    asset = {
        "storage_uri": str(file),
        "original_name": "sample.png",
        "media_type": "image/png"
    }

    result = worker.process_asset(asset)

    assert result["filename"] == "sample.png"
    assert result["media_type"] == "image/png"
    assert result["size_bytes"] == len(content)
    assert result["processing_mode"] == "local"
    assert result["sha256"] == hashlib.sha256(
        content
    ).hexdigest()


def test_missing_file(tmp_path):

    asset = {
        "storage_uri": str(tmp_path / "missing.png"),
        "original_name": "missing.png",
        "media_type": "image/png"
    }

    with pytest.raises(FileNotFoundError):
        worker.process_asset(asset)