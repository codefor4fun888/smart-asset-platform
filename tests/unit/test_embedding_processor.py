import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, call

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def processor(monkeypatch):
    monkeypatch.setenv(
        "GCP_PROJECT_ID", "test-project"
    )

    spec = importlib.util.spec_from_file_location(
        "embedding_processor",
        ROOT / "ai-worker" / "embedding_processor.py"
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


@pytest.fixture
def session():
    return MagicMock()


def mock_response(status_code, prediction=None):
    response = MagicMock()
    response.status_code = status_code

    response.json.return_value = {
        "predictions": [prediction or {}]
    }

    return response


@pytest.mark.parametrize("dimensions", [768, 1408])
def test_valid_vector(processor, dimensions):
    vector = processor.validate_vector(
        [0.1] * dimensions,
        dimensions
    )

    assert len(vector) == dimensions


@pytest.mark.parametrize("values", [
    [0.1] * 10,
    [float("nan")] * 768,
    [float("inf")] * 768,
    ["invalid"] * 768,
    [0.0] * 768,
    [True] * 768
])
def test_invalid_vector(processor, values):
    with pytest.raises(ValueError):
        processor.validate_vector(values, 768)


def test_text_embedding(processor, session):
    session.post.return_value = mock_response(
        200,
        {"embeddings": {"values": [0.1] * 768}}
    )

    vector = processor.embed_text(
        "Business report",
        session=session
    )

    assert len(vector) == 768

    payload = session.post.call_args.kwargs["json"]

    assert payload["parameters"][
        "outputDimensionality"
    ] == 768

    assert payload["instances"][0][
        "task_type"
    ] == "RETRIEVAL_DOCUMENT"


def test_query_embedding(processor, session):
    session.post.return_value = mock_response(
        200,
        {"embeddings": {"values": [0.1] * 768}}
    )

    vector = processor.embed_text(
        "Find financial reports",
        query=True,
        session=session
    )

    assert len(vector) == 768

    payload = session.post.call_args.kwargs["json"]

    assert payload["instances"][0][
        "task_type"
    ] == "RETRIEVAL_QUERY"


def test_multimodal_text(processor, session):
    session.post.return_value = mock_response(
        200,
        {"textEmbedding": [0.2] * 1408}
    )

    vector = processor.embed_multimodal_text(
        "Red square and blue circle",
        session=session
    )

    assert len(vector) == 1408


def test_image_embedding(
    processor, session, tmp_path
):
    image = tmp_path / "test.png"
    image.write_bytes(b"mock image data")

    session.post.return_value = mock_response(
        200,
        {"imageEmbedding": [0.3] * 1408}
    )

    vector = processor.embed_image(
        image,
        "image/png",
        session=session
    )

    assert len(vector) == 1408

    payload = session.post.call_args.kwargs["json"]

    assert payload["parameters"]["dimension"] == 1408

    assert payload["instances"][0]["image"][
        "mimeType"
    ] == "image/png"


def test_empty_text(processor, session):
    with pytest.raises(ValueError):
        processor.embed_text("", session=session)

    session.post.assert_not_called()


def test_missing_image(processor, session, tmp_path):
    with pytest.raises(FileNotFoundError):
        processor.embed_image(
            tmp_path / "missing.png",
            "image/png",
            session=session
        )


def test_unsupported_image(processor, session):
    with pytest.raises(ValueError):
        processor.embed_image(
            "document.pdf",
            "application/pdf",
            session=session
        )


def test_build_asset_text(processor):
    metadata = {
        "summary": "Financial report",
        "description": "Quarterly business results",
        "tags": ["finance", "business"],
        "keywords": ["revenue", "profit"],
        "transcription": ""
    }

    text = processor.build_asset_text(metadata)

    assert "Financial report" in text
    assert "revenue" in text
    assert "finance" in text


def test_generate_image_embeddings(
    processor, monkeypatch, tmp_path
):
    text = MagicMock(return_value=[0.1] * 768)
    image = MagicMock(return_value=[0.2] * 1408)

    monkeypatch.setattr(processor, "embed_text", text)
    monkeypatch.setattr(processor, "embed_image", image)

    result = processor.generate_asset_embeddings(
        tmp_path / "test.png",
        "image/png",
        {"summary": "Colored shapes"}
    )

    assert len(result["text_embedding"]) == 768
    assert len(result["multimodal_embedding"]) == 1408

    text.assert_called_once()
    image.assert_called_once()


@pytest.mark.parametrize("media_type", [
    "application/pdf",
    "audio/wav"
])
def test_generate_document_embeddings(
    processor, monkeypatch, media_type
):
    text = MagicMock(return_value=[0.1] * 768)
    multimodal = MagicMock(
        return_value=[0.2] * 1408
    )

    monkeypatch.setattr(processor, "embed_text", text)

    monkeypatch.setattr(
        processor,
        "embed_multimodal_text",
        multimodal
    )

    result = processor.generate_asset_embeddings(
        "sample",
        media_type,
        {"summary": "Business information"}
    )

    assert len(result["text_embedding"]) == 768
    assert len(result["multimodal_embedding"]) == 1408

    multimodal.assert_called_once_with(
        "Business information",
        session=None
    )


def test_retry_after_rate_limit(
    processor, session, monkeypatch
):
    sleep = MagicMock()

    monkeypatch.setattr(processor.time, "sleep", sleep)
    monkeypatch.setattr(
        processor.random, "random", lambda: 0
    )

    session.post.side_effect = [
        mock_response(429),
        mock_response(429),
        mock_response(
            200,
            {"embeddings": {"values": [0.1] * 768}}
        )
    ]

    result = processor.embed_text(
        "Test",
        session=session
    )

    assert len(result) == 768
    assert session.post.call_count == 3
    assert sleep.call_args_list == [call(1), call(2)]


def test_retry_limit_exhausted(
    processor, session, monkeypatch
):
    sleep = MagicMock()
    monkeypatch.setattr(processor.time, "sleep", sleep)

    session.post.return_value = mock_response(429)

    with pytest.raises(processor.EmbeddingAPIError):
        processor.embed_text("Test", session=session)

    assert session.post.call_count == 3
    assert sleep.call_count == 2


def test_permanent_api_error(processor, session):
    session.post.return_value = mock_response(403)

    with pytest.raises(processor.EmbeddingAPIError):
        processor.embed_text("Test", session=session)

    assert session.post.call_count == 1

def test_native_video_embedding(processor, session):
    session.post.return_value = mock_response(200, {"videoEmbeddings": [
        {"embedding": [0.1] * 1408}, {"embedding": [0.3] * 1408}
    ]})
    result = processor.embed_video("gs://test-bucket/clip.mp4", session=session)
    assert result == pytest.approx([0.2] * 1408)
    payload = session.post.call_args.kwargs["json"]
    assert payload["instances"][0]["video"]["gcsUri"] == "gs://test-bucket/clip.mp4"
    assert payload["instances"][0]["video"]["videoSegmentConfig"]["startOffsetSec"] == 0
    assert "multimodalembedding@001:predict" in session.post.call_args.args[0]


@pytest.mark.parametrize("segments", [[], [{"embedding": [0.1] * 5}], [{"embedding": [0.0] * 1408}]])
def test_bad_video_embedding(processor, session, segments):
    session.post.return_value = mock_response(200, {"videoEmbeddings": segments})
    with pytest.raises(ValueError):
        processor.embed_video("gs://test-bucket/clip.mp4", session=session)


def test_generate_video_embeddings(processor, monkeypatch):
    monkeypatch.setattr(processor, "embed_text", MagicMock(return_value=[0.1] * 768))
    video = MagicMock(return_value=[0.2] * 1408)
    monkeypatch.setattr(processor, "embed_video", video)
    result = processor.generate_asset_embeddings("clip.mp4", "video/mp4", {"summary": "Shapes"}, video_uri="gs://test-bucket/clip.mp4")
    video.assert_called_once_with("gs://test-bucket/clip.mp4", session=None)
    assert len(result["text_embedding"]) == 768
    assert len(result["multimodal_embedding"]) == 1408
    assert result["multimodal_embedding_source"] == "native_video_segment_mean"
