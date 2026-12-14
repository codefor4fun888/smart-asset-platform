
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASSET_ID = UUID("12345678-1234-1234-1234-123456789abc")
BUCKET = "smartvault-test-bucket"
OBJECT_NAME = f"{ASSET_ID}.png"


@pytest.fixture
def worker():
    spec = importlib.util.spec_from_file_location(
        "cloud_worker",
        ROOT / "ai-worker" / "cloud_worker.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def payload():
    return {
        "message": {
            "attributes": {
                "eventType": "OBJECT_FINALIZE",
                "bucketId": BUCKET,
                "objectId": OBJECT_NAME,
                "objectGeneration": "123456"
            }
        }
    }


@pytest.fixture
def event(worker, payload):
    return worker.parse_event(payload, BUCKET)


@pytest.fixture
def database(monkeypatch):
    connection = MagicMock()
    get_db = MagicMock()
    get_db.return_value.__enter__.return_value = connection

    monkeypatch.setitem(
        sys.modules,
        "main",
        SimpleNamespace(get_db=get_db)
    )
    return connection


def prepare_database(connection, asset):
    lock_result = MagicMock()
    lock_result.fetchone.return_value = {"acquired": True}

    asset_result = MagicMock()
    asset_result.fetchone.return_value = asset

    connection.execute.side_effect = [
        lock_result,
        asset_result,
        MagicMock(),
        MagicMock()
    ]


def test_valid_event(worker, payload):
    result = worker.parse_event(payload, BUCKET)

    assert result["asset_id"] == ASSET_ID
    assert result["bucket"] == BUCKET
    assert result["object_name"] == OBJECT_NAME
    assert result["generation"] == 123456
    assert result["storage_uri"] == f"gs://{BUCKET}/{OBJECT_NAME}"


@pytest.mark.parametrize("field,value", [
    ("eventType", "OBJECT_DELETE"),
    ("bucketId", "wrong-bucket"),
    ("objectId", "invalid-file.png"),
    ("objectId", f"{ASSET_ID}.exe"),
    ("objectGeneration", "0")
])
def test_invalid_event(worker, payload, field, value):
    payload["message"]["attributes"][field] = value
    assert worker.parse_event(payload, BUCKET) is None



@pytest.mark.parametrize("media_type", ["image/png", "video/mp4"])
def test_download_and_process(worker, event, monkeypatch, media_type):
    if media_type == "video/mp4":
        event = dict(event, object_name=f"{ASSET_ID}.mp4", storage_uri=f"gs://{BUCKET}/{ASSET_ID}.mp4")
    client = MagicMock()
    blob = client.bucket.return_value.blob.return_value

    def download(filename, **kwargs):
        Path(filename).write_bytes(b"test media")

    blob.download_to_filename.side_effect = download

    monkeypatch.setattr(
        worker.storage, "Client", lambda: client
    )

    processor = MagicMock(
        return_value={"size_bytes": 10}
    )

    analyzer = MagicMock(return_value={
        "summary": "An example image",
        "description": "Test image description",
        "tags": ["test"],
        "keywords": ["image"],
        "transcription": "",
        "model": "mock-gemini",
        "processing_engine": "vertex_ai_gemini"
    })

    monkeypatch.setitem(
        sys.modules,
        "main",
        SimpleNamespace(process_asset=processor)
    )

    monkeypatch.setitem(
        sys.modules,
        "gemini_processor",
        SimpleNamespace(analyze_asset=analyzer)
    )

    embedder = MagicMock(return_value={
        "text_embedding": [0.1] * 768,
        "multimodal_embedding": [0.2] * 1408
    })

    monkeypatch.setitem(
        sys.modules,
        "embedding_processor",
        SimpleNamespace(generate_asset_embeddings=embedder)
    )

    metadata = worker.download_and_process(
        {
            "original_name": "test.mp4" if media_type == "video/mp4" else "test.png",
            "media_type": media_type
        },
        event
    )

    assert metadata["processing_mode"] == "cloud"
    assert metadata["gcs_uri"] == event["storage_uri"]
    assert metadata["generation"] == "123456"
    assert metadata["summary"] == "An example image"
    assert metadata["tags"] == ["test"]
    assert metadata["processing_engine"] == "vertex_ai_gemini"

    processor.assert_called_once()
    analyzer.assert_called_once()
    embedder.assert_called_once()
    if media_type == "video/mp4":
        assert embedder.call_args.kwargs["video_uri"] == event["storage_uri"]
        assert analyzer.call_args.kwargs["video_uri"] == event["storage_uri"]
    else:
        assert not embedder.call_args.kwargs
        assert not analyzer.call_args.kwargs
    assert len(metadata["text_embedding"]) == 768
    assert len(metadata["multimodal_embedding"]) == 1408
    blob.download_to_filename.assert_called_once()


@pytest.mark.parametrize("asset", [
    None,
    {"status": "done"},
    {"status": "failed"}
])
def test_ignore_unknown_or_finished_asset(
    worker, event, database, monkeypatch, asset
):
    prepare_database(database, asset)

    processor = MagicMock()

    monkeypatch.setattr(
        worker, "download_and_process", processor
    )

    assert worker.handle_event(event) == 204
    processor.assert_not_called()


def test_duplicate_event_busy(
    worker, event, database, monkeypatch
):
    database.execute.return_value.fetchone.return_value = {
        "acquired": False
    }

    processor = MagicMock()

    monkeypatch.setattr(
        worker, "download_and_process", processor
    )

    assert worker.handle_event(event) == 503
    processor.assert_not_called()


def test_successful_processing(
    worker, event, database, monkeypatch
):
    prepare_database(database, {"status": "pending"})

    processor = MagicMock(
        return_value={
        "processing_mode": "cloud",
        "summary": "Test summary",
        "text_embedding": [0.1] * 768,
        "multimodal_embedding": [0.2] * 1408
    }
    )

    monkeypatch.setattr(
        worker, "download_and_process", processor
    )

    assert worker.handle_event(event) == 204
    processor.assert_called_once()

    assert "status = 'done'" in database.execute.call_args.args[0]


def test_retry_on_processing_error(
    worker, event, database, monkeypatch
):
    prepare_database(database, {"status": "pending"})

    monkeypatch.setattr(
        worker,
        "download_and_process",
        MagicMock(side_effect=RuntimeError("Temporary error"))
    )

    assert worker.handle_event(event) == 503

    assert "status = 'pending'" in database.execute.call_args.args[0]


def test_missing_cloud_object(
    worker, event, database, monkeypatch
):
    prepare_database(database, {"status": "pending"})

    monkeypatch.setattr(
        worker,
        "download_and_process",
        MagicMock(side_effect=worker.NotFound("Object missing"))
    )

    assert worker.handle_event(event) == 204

    assert "status = 'failed'" in database.execute.call_args.args[0]

@pytest.mark.parametrize("status_code", [400, 403, 404])
def test_permanent_ai_error(
    worker, event, database, monkeypatch, status_code
):
    from google.genai.errors import APIError

    prepare_database(database, {"status": "pending"})

    monkeypatch.setattr(
        worker,
        "download_and_process",
        MagicMock(side_effect=APIError(
            status_code,
            {"message": "Permanent AI error"}
        ))
    )

    assert worker.handle_event(event) == 204
    assert "status = 'failed'" in database.execute.call_args.args[0]


def test_invalid_ai_response(
    worker, event, database, monkeypatch
):
    prepare_database(database, {"status": "pending"})

    monkeypatch.setattr(
        worker,
        "download_and_process",
        MagicMock(side_effect=ValueError(
            "Invalid AI response"
        ))
    )

    assert worker.handle_event(event) == 204
    assert "status = 'failed'" in database.execute.call_args.args[0]


def test_ai_rate_limit_retry(
    worker, event, database, monkeypatch
):
    from google.genai.errors import APIError

    prepare_database(database, {"status": "pending"})

    monkeypatch.setattr(
        worker,
        "download_and_process",
        MagicMock(side_effect=APIError(
            429,
            {"message": "Rate limit exceeded"}
        ))
    )

    assert worker.handle_event(event) == 503
    assert "status = 'pending'" in database.execute.call_args.args[0]


@pytest.fixture(autouse=True)
def embedding_module_path(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "ai-worker"))
def test_vector_database_parameters(
    worker, event, database, monkeypatch
):
    import json

    prepare_database(database, {"status": "pending"})

    monkeypatch.setattr(
        worker,
        "download_and_process",
        MagicMock(return_value={
            "summary": "Financial report",
            "text_embedding": [0.1] * 768,
            "multimodal_embedding": [0.2] * 1408
        })
    )

    assert worker.handle_event(event) == 204

    sql, parameters = database.execute.call_args.args

    assert "text_embedding = %s::vector" in sql
    assert "multimodal_embedding = %s::vector" in sql

    assert len(parameters) == 5
    assert parameters[1] == "Financial report"
    assert len(json.loads(parameters[2])) == 768
    assert len(json.loads(parameters[3])) == 1408

    assert "text_embedding" not in parameters[0].obj
    assert "multimodal_embedding" not in parameters[0].obj


@pytest.mark.parametrize("status_code,expected", [
    (403, 204),
    (429, 503)
])
def test_embedding_api_error(
    worker, event, database, monkeypatch,
    status_code, expected
):
    from embedding_processor import EmbeddingAPIError

    prepare_database(database, {"status": "pending"})

    monkeypatch.setattr(
        worker,
        "download_and_process",
        MagicMock(
            side_effect=EmbeddingAPIError(status_code)
        )
    )

    assert worker.handle_event(event) == expected

    sql = database.execute.call_args.args[0]

    if status_code == 403:
        assert "status = 'failed'" in sql
    else:
        assert "status = 'pending'" in sql

def test_valid_video_event(worker, payload):
    payload["message"]["attributes"]["objectId"] = f"{ASSET_ID}.mp4"
    assert worker.parse_event(payload, BUCKET)["asset_id"] == ASSET_ID


def test_permanent_error_logs_safe_details(worker, event, database, monkeypatch, caplog):
    from embedding_processor import EmbeddingAPIError
    prepare_database(database, {"status": "pending"})
    error = EmbeddingAPIError(403)
    error.args = ("PRIVATE_CONTENT_SENTINEL",)
    monkeypatch.setattr(worker, "download_and_process", MagicMock(side_effect=error))
    assert worker.handle_event(event) == 204
    assert "type=EmbeddingAPIError http_status=403" in caplog.text
    assert "PRIVATE_CONTENT_SENTINEL" not in caplog.text
