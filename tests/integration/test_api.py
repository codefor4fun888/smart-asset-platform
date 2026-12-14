import requests


def test_health(base_url):
    response = requests.get(
        f"{base_url}/health",
        timeout=10
    )

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    assert response.json()["database"] == "connected"


def test_list_assets(base_url, auth_client):
    response = auth_client.get(
        f"{base_url}/assets",
        timeout=10
    )

    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_dashboard(base_url):
    response = requests.get(
        base_url,
        timeout=10
    )

    assert response.status_code == 200
    assert "SmartVault AI" in response.text


def test_unsupported_file(base_url, auth_client):
    response = auth_client.post(
        f"{base_url}/assets/upload",
        files={
            "file": (
                "test.txt",
                b"unsupported content",
                "text/plain"
            )
        },
        timeout=10
    )

    assert response.status_code == 415


def test_empty_file(base_url, auth_client):
    response = auth_client.post(
        f"{base_url}/assets/upload",
        files={
            "file": (
                "empty.png",
                b"",
                "image/png"
            )
        },
        timeout=10
    )

    assert response.status_code == 400


def test_oversized_file(base_url, auth_client):
    content = b"x" * (20 * 1024 * 1024 + 1)

    response = auth_client.post(
        f"{base_url}/assets/upload",
        files={
            "file": (
                "large.png",
                content,
                "image/png"
            )
        },
        timeout=30
    )

    assert response.status_code == 413

def test_anonymous_media_denied(base_url,sample_image):
    assert requests.get(base_url+'/assets',timeout=10).status_code==401
    assert requests.post(base_url+'/assets/upload',files={'file':('sample.png',sample_image,'image/png')},timeout=10).status_code==401
    assert requests.post(base_url+'/assets/search',json={'query':'test'},timeout=10).status_code==401
    assert requests.post(base_url+'/assets/search/image',files={'file':('sample.png',sample_image,'image/png')},timeout=10).status_code==401


def test_invalid_mp4(base_url, auth_client):
    response = auth_client.post(f"{base_url}/assets/upload", files={"file": ("fake.mp4", b"not a video", "video/mp4")}, timeout=10)
    assert response.status_code == 415
    assert response.json()["detail"] == "Invalid MP4 container"


def test_mp4_mime_mismatch(base_url, auth_client):
    response = auth_client.post(f"{base_url}/assets/upload", files={"file": ("fake.png", b"not a video", "video/mp4")}, timeout=10)
    assert response.status_code == 415
