import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]

OWNER = "00000000-0000-4000-8000-000000000001"

def fake_identity():
    return {"id": OWNER}

PNG_DATA = b"\x89PNG\r\n\x1a\n" + b"mock image"


@pytest.fixture
def search(monkeypatch):
    monkeypatch.syspath_prepend(
        str(ROOT / "app-processor")
    )

    monkeypatch.setenv("ENV_MODE", "cloud")

    spec = importlib.util.spec_from_file_location(
        "search_api",
        ROOT / "app-processor" / "search_api.py"
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


@pytest.fixture
def database():
    get_db = MagicMock()
    conn = get_db.return_value.__enter__.return_value

    conn.execute.return_value.fetchall.return_value = [
        {
            "original_name": "report.pdf",
            "distance": 0.1
        },
        {
            "original_name": "audio.wav",
            "distance": 0.4
        }
    ]

    return get_db, conn


@pytest.fixture
def client(search, database):
    get_db, _ = database

    app = FastAPI()
    app.include_router(
        search.create_search_router(get_db, fake_identity)
    )

    return TestClient(app)


@pytest.fixture
def image_client(search, database):
    get_db, _ = database

    app = FastAPI()
    app.include_router(
        search.create_image_search_router(get_db, fake_identity)
    )

    return TestClient(app)


# ==========================================
# TEXT AND MULTIMODAL VECTOR SEARCH TESTS
# ==========================================

def test_text_vector_search(search, database):
    get_db, conn = database

    results = search.search_vectors(
        get_db,
        [0.1] * 768,
        "text",
        10, owner_id=OWNER
    )

    assert len(results) == 2
    assert results[0]["similarity"] == 0.9
    assert results[1]["similarity"] == 0.6

    sql = conn.execute.call_args.args[0]

    assert "text_embedding <=>" in sql
    assert "ORDER BY distance ASC" in sql
    assert "WHERE owner_id = %s" in sql
    assert conn.execute.call_args.args[1][1] == OWNER


def test_multimodal_vector_search(search, database):
    get_db, conn = database

    results = search.search_vectors(
        get_db,
        [0.1] * 1408,
        "multimodal",
        10, owner_id=OWNER
    )

    assert len(results) == 2

    sql = conn.execute.call_args.args[0]

    assert "multimodal_embedding <=>" in sql
    assert "WHERE owner_id = %s" in sql
    assert conn.execute.call_args.args[1][1] == OWNER


def test_invalid_dimensions(search, database):
    get_db, _ = database

    with pytest.raises(ValueError):
        search.search_vectors(
            get_db,
            [0.1] * 100,
            "text", owner_id=OWNER
        )


def test_invalid_mode(search, database):
    get_db, _ = database

    with pytest.raises(ValueError):
        search.search_vectors(
            get_db,
            [0.1] * 768,
            "invalid", owner_id=OWNER
        )


@pytest.mark.parametrize("limit", [0, 51])
def test_invalid_limit(search, database, limit):
    get_db, _ = database

    with pytest.raises(ValueError):
        search.search_vectors(
            get_db,
            [0.1] * 768,
            "text",
            limit, owner_id=OWNER
        )


def test_empty_results(search, database):
    get_db, conn = database

    conn.execute.return_value.fetchall.return_value = []

    results = search.search_vectors(
        get_db,
        [0.1] * 768,
        "text", owner_id=OWNER
    )

    assert results == []


# ==========================================
# TEXT SEARCH API TESTS
# ==========================================

def test_text_search_endpoint(
    search, client, monkeypatch
):
    embedder = MagicMock(
        return_value=[0.1] * 768
    )

    monkeypatch.setattr(
        search, "embed_text", embedder
    )

    response = client.post(
        "/assets/search",
        json={
            "query": "financial reports",
            "mode": "text",
            "limit": 5
        }
    )

    assert response.status_code == 200
    assert response.json()["count"] == 2

    embedder.assert_called_once_with(
        "financial reports",
        query=True
    )


def test_multimodal_search_endpoint(
    search, client, monkeypatch
):
    embedder = MagicMock(
        return_value=[0.1] * 1408
    )

    monkeypatch.setattr(
        search,
        "embed_multimodal_text",
        embedder
    )

    response = client.post(
        "/assets/search",
        json={
            "query": "colored shapes",
            "mode": "multimodal"
        }
    )

    assert response.status_code == 200
    assert response.json()["count"] == 2

    embedder.assert_called_once_with(
        "colored shapes"
    )


def test_blank_query(client):
    response = client.post(
        "/assets/search",
        json={"query": "   "}
    )

    assert response.status_code == 400


def test_invalid_request(client):
    response = client.post(
        "/assets/search",
        json={
            "query": "test",
            "mode": "invalid"
        }
    )

    assert response.status_code == 422


def test_local_mode(client, monkeypatch):
    monkeypatch.setenv("ENV_MODE", "local")

    response = client.post(
        "/assets/search",
        json={"query": "business"}
    )

    assert response.status_code == 503


def test_embedding_failure(
    search, client, monkeypatch
):
    monkeypatch.setattr(
        search,
        "embed_text",
        MagicMock(
            side_effect=search.EmbeddingAPIError(429)
        )
    )

    response = client.post(
        "/assets/search",
        json={"query": "financial documents"}
    )

    assert response.status_code == 503


# ==========================================
# CROSS-MODAL IMAGE SEARCH TESTS
# ==========================================

def test_image_search(
    search, image_client, monkeypatch
):
    embedder = MagicMock(
        return_value=[0.1] * 1408
    )

    monkeypatch.setattr(
        search, "embed_image", embedder
    )

    response = image_client.post(
        "/assets/search/image",
        files={
            "file": (
                "shapes.png",
                PNG_DATA,
                "image/png"
            )
        }
    )

    assert response.status_code == 200
    assert response.json()["mode"] == "image"
    assert response.json()["count"] == 2

    embedder.assert_called_once()


def test_unsupported_search_image(image_client):
    response = image_client.post(
        "/assets/search/image",
        files={
            "file": (
                "report.pdf",
                b"PDF data",
                "application/pdf"
            )
        }
    )

    assert response.status_code == 415


def test_empty_search_image(image_client):
    response = image_client.post(
        "/assets/search/image",
        files={
            "file": (
                "empty.png",
                b"",
                "image/png"
            )
        }
    )

    assert response.status_code == 400


def test_invalid_image_signature(image_client):
    response = image_client.post(
        "/assets/search/image",
        files={
            "file": (
                "fake.png",
                b"not an image",
                "image/png"
            )
        }
    )

    assert response.status_code == 415


def test_oversized_search_image(image_client):
    response = image_client.post(
        "/assets/search/image",
        files={
            "file": (
                "large.png",
                b"x" * (5 * 1024 * 1024 + 1),
                "image/png"
            )
        }
    )

    assert response.status_code == 413


def test_image_search_invalid_limit(image_client):
    response = image_client.post(
        "/assets/search/image?limit=51",
        files={
            "file": (
                "test.png",
                PNG_DATA,
                "image/png"
            )
        }
    )

    assert response.status_code == 422


def test_image_search_local_mode(
    image_client, monkeypatch
):
    monkeypatch.setenv("ENV_MODE", "local")

    response = image_client.post(
        "/assets/search/image",
        files={
            "file": (
                "test.png",
                PNG_DATA,
                "image/png"
            )
        }
    )

    assert response.status_code == 503


@pytest.mark.parametrize("code,expected", [
    (400, 422),
    (429, 503)
])
def test_image_search_api_error(
    search, image_client, monkeypatch,
    code, expected
):
    monkeypatch.setattr(
        search,
        "embed_image",
        MagicMock(
            side_effect=search.EmbeddingAPIError(code)
        )
    )

    response = image_client.post(
        "/assets/search/image",
        files={
            "file": (
                "test.png",
                PNG_DATA,
                "image/png"
            )
        }
    )

    assert response.status_code == expected

def test_missing_owner_rejected(search, database):
    get_db, conn = database
    with pytest.raises(ValueError, match="owner required"):
        search.search_vectors(get_db,[0.1]*768,"text",owner_id=None)
    conn.execute.assert_not_called()
