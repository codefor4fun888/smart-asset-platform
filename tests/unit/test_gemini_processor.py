import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def processor():
    import sys

    worker_path = str(ROOT / "ai-worker")

    if worker_path not in sys.path:
        sys.path.insert(0, worker_path)

    spec = importlib.util.spec_from_file_location(
        "gemini_processor",
        ROOT / "ai-worker" / "gemini_processor.py"
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


@pytest.fixture
def valid_response():
    return {
        "summary": "Sample asset summary",
        "description": "Sample asset description",
        "tags": ["sample", "test"],
        "keywords": ["asset"],
        "transcription": ""
    }


@pytest.fixture
def client(valid_response):
    mock_client = MagicMock()

    mock_client.models.generate_content.return_value = (
        SimpleNamespace(text=json.dumps(valid_response))
    )

    return mock_client


@pytest.mark.parametrize("media_type,extension", [
    ("image/jpeg", ".jpg"),
    ("image/png", ".png"),
    ("application/pdf", ".pdf"),
    ("audio/mpeg", ".mp3"),
    ("audio/wav", ".wav"),
    ("audio/x-wav", ".wav"),
    ("video/mp4", ".mp4")
])
def test_supported_media(
    processor, client, tmp_path, media_type, extension
):
    path = tmp_path / f"sample{extension}"
    path.write_bytes(b"mock media content")

    result = processor.analyze_asset(
        path, media_type, client=client
    )

    assert result["summary"] == "Sample asset summary"
    assert result["model"] == processor.MODEL_NAME
    assert result["processing_engine"] == "vertex_ai_gemini"

    client.models.generate_content.assert_called_once()

    arguments = (
        client.models.generate_content.call_args.kwargs
    )

    assert arguments["model"] == processor.MODEL_NAME
    expected_mime = "audio/wav" if media_type == "audio/x-wav" else media_type
    assert arguments["contents"][1].inline_data.mime_type == expected_mime
    assert arguments["config"].response_mime_type == (
        "application/json"
    )


def test_unsupported_media(processor, client, tmp_path):
    path = tmp_path / "sample.exe"
    path.write_bytes(b"unsupported")

    with pytest.raises(ValueError, match="Unsupported"):
        processor.analyze_asset(
            path,
            "application/octet-stream",
            client=client
        )

    client.models.generate_content.assert_not_called()


def test_missing_file(processor, client, tmp_path):
    with pytest.raises(FileNotFoundError):
        processor.analyze_asset(
            tmp_path / "missing.png",
            "image/png",
            client=client
        )


@pytest.mark.parametrize("field,value", [
    ("summary", 123),
    ("description", None),
    ("transcription", False),
    ("tags", "invalid"),
    ("keywords", [123])
])
def test_invalid_response(
    processor, valid_response, field, value
):
    valid_response[field] = value

    with pytest.raises(ValueError):
        processor.validate_response(valid_response)


def test_empty_response(processor, client, tmp_path):
    path = tmp_path / "sample.png"
    path.write_bytes(b"mock image")

    client.models.generate_content.return_value = (
        SimpleNamespace(text="")
    )

    with pytest.raises(ValueError, match="empty response"):
        processor.analyze_asset(
            path, "image/png", client=client
        )


def test_malformed_json(processor, client, tmp_path):
    path = tmp_path / "sample.png"
    path.write_bytes(b"mock image")

    client.models.generate_content.return_value = (
        SimpleNamespace(text="invalid json")
    )

    with pytest.raises(json.JSONDecodeError):
        processor.analyze_asset(
            path, "image/png", client=client
        )


def test_retry_after_rate_limit(
    processor, client, monkeypatch
):
    sleep = MagicMock()

    monkeypatch.setattr(processor.time, "sleep", sleep)
    monkeypatch.setattr(
        processor.random, "random", lambda: 0
    )

    successful_response = SimpleNamespace(text="success")

    client.models.generate_content.side_effect = [
        processor.errors.APIError(
            429, {"message": "Rate limit"}
        ),
        processor.errors.APIError(
            429, {"message": "Rate limit"}
        ),
        successful_response
    ]

    result = processor.generate_with_retry(
        client, [], None
    )

    assert result == successful_response
    assert client.models.generate_content.call_count == 3

    assert sleep.call_args_list == [
        call(1),
        call(2)
    ]


def test_retry_limit_exhausted(
    processor, client, monkeypatch
):
    sleep = MagicMock()
    monkeypatch.setattr(processor.time, "sleep", sleep)

    client.models.generate_content.side_effect = (
        processor.errors.APIError(
            429, {"message": "Rate limit"}
        )
    )

    with pytest.raises(processor.errors.APIError):
        processor.generate_with_retry(client, [], None)

    assert client.models.generate_content.call_count == 3
    assert sleep.call_count == 2


def test_non_retryable_error(
    processor, client, monkeypatch
):
    sleep = MagicMock()
    monkeypatch.setattr(processor.time, "sleep", sleep)

    client.models.generate_content.side_effect = (
        processor.errors.APIError(
            403, {"message": "Permission denied"}
        )
    )

    with pytest.raises(processor.errors.APIError):
        processor.generate_with_retry(client, [], None)

    assert client.models.generate_content.call_count == 1
    sleep.assert_not_called()

def test_cloud_video_uri(processor, client, tmp_path):
    path = tmp_path / "sample.mp4"
    path.write_bytes(b"mock video")
    uri = "gs://test-bucket/sample.mp4"
    result = processor.analyze_asset(path, "video/mp4", client=client, video_uri=uri)
    part = client.models.generate_content.call_args.kwargs["contents"][1]
    assert part.file_data.file_uri == uri
    assert part.file_data.mime_type == "video/mp4"
    assert part.inline_data is None
    assert result["summary"] == "Sample asset summary"


@pytest.mark.parametrize("media_type,uri", [("video/mp4", "https://example.com/video.mp4"), ("image/png", "gs://test-bucket/image.png")])
def test_invalid_cloud_video_uri(processor, client, tmp_path, media_type, uri):
    path = tmp_path / "sample"
    path.write_bytes(b"mock")
    with pytest.raises(ValueError, match="Invalid cloud video input"):
        processor.analyze_asset(path, media_type, client=client, video_uri=uri)
    client.models.generate_content.assert_not_called()

def test_receipt_extraction(processor, client, tmp_path):
    import json

    path = tmp_path / "receipt.png"
    path.write_bytes(b"mock receipt")

    client.models.generate_content.return_value.text = json.dumps({
        "summary": "Office supply receipt",
        "description": "Receipt for office supplies",
        "tags": ["receipt"],
        "keywords": ["office supplies"],
        "transcription": "",
        "receipt": {
            "is_receipt": True,
            "merchant": "Demo Office Supplies",
            "transaction_date": "2026-12-14",
            "subtotal": "45.00",
            "tax": "3.60",
            "total": "48.60",
            "currency": "USD",
            "category": "Office Supplies",
        }
    })

    result = processor.analyze_asset(
        path, "image/png", client=client
    )

    assert result["receipt"]["total"] == "48.60"
    assert result["receipt"]["merchant"] == "Demo Office Supplies"
    assert result["receipt"]["needs_review"] is False
    assert result["summary"] == "Office supply receipt"
    assert client.models.generate_content.call_count == 1
    assert "receipt" not in processor.RESPONSE_SCHEMA["properties"]


def test_non_receipt_media_preserved(processor, client, tmp_path):
    import json

    path = tmp_path / "landscape.png"
    path.write_bytes(b"mock image")

    client.models.generate_content.return_value.text = json.dumps({
        "summary": "Mountain landscape",
        "description": "Mountains and trees",
        "tags": ["nature"],
        "keywords": ["mountains"],
        "transcription": "",
        "receipt": {"is_receipt": False}
    })

    result = processor.analyze_asset(
        path, "image/png", client=client
    )

    assert result["summary"] == "Mountain landscape"
    assert "receipt" not in result


def test_invalid_receipt_total_flagged(processor, client, tmp_path):
    import json

    path = tmp_path / "receipt.png"
    path.write_bytes(b"mock receipt")

    client.models.generate_content.return_value.text = json.dumps({
        "summary": "Receipt",
        "description": "Financial document",
        "tags": ["receipt"],
        "keywords": [],
        "transcription": "",
        "receipt": {
            "is_receipt": True,
            "merchant": "Demo Store",
            "transaction_date": "2026-12-14",
            "subtotal": "10.00",
            "tax": "1.00",
            "total": "50.00",
            "currency": "USD",
            "category": "Other"
        }
    })

    result = processor.analyze_asset(
        path, "image/png", client=client
    )

    assert result["receipt"]["needs_review"] is True
    assert result["receipt"]["validation_warnings"]
