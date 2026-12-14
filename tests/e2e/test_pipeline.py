import time
import hashlib
from uuid import uuid4

import requests


def test_complete_pipeline(base_url, sample_image, auth_client):

    filename = f"test-{uuid4()}.png"

    response = auth_client.post(
        f"{base_url}/assets/upload",
        files={
            "file": (
                filename,
                sample_image,
                "image/png"
            )
        },
        timeout=10
    )

    assert response.status_code == 202

    result = response.json()

    assert result["status"] == "pending"

    asset_id = result["id"]

    deadline = time.monotonic() + 30

    while time.monotonic() < deadline:

        response = auth_client.get(
            f"{base_url}/assets",
            timeout=5
        )

        assert response.status_code == 200

        assets = response.json()

        asset = next(
            (
                item for item in assets
                if item["id"] == asset_id
            ),
            None
        )

        if asset:

            assert asset["status"] != "failed"

            if asset["status"] == "done":

                assert asset["original_name"] == filename

                assert asset["metadata"]["sha256"] == (
                    hashlib.sha256(
                        sample_image
                    ).hexdigest()
                )

                return

        time.sleep(1)

    raise AssertionError(
        "Asset did not complete within 30 seconds"
    )

def test_video_pipeline(base_url, auth_client):
    from pathlib import Path
    clip = (Path(__file__).resolve().parents[1] / "fixtures" / "smartvault-video.mp4").read_bytes()
    filename = f"test-{uuid4()}.mp4"
    response = auth_client.post(f"{base_url}/assets/upload", files={"file": (filename, clip, "video/mp4")}, timeout=15)
    assert response.status_code == 202
    assert response.json()["status"] == "pending"
    asset_id = response.json()["id"]
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        response = auth_client.get(f"{base_url}/assets", timeout=5)
        assert response.status_code == 200
        asset = next((item for item in response.json() if item["id"] == asset_id), None)
        if asset:
            assert asset["status"] != "failed"
            if asset["status"] == "done":
                assert asset["media_type"] == "video/mp4"
                assert asset["original_name"] == filename
                assert asset["metadata"]["sha256"] == hashlib.sha256(clip).hexdigest()
                url = f"{base_url}/assets/{asset_id}/content"
                head = auth_client.head(url, timeout=10)
                assert head.status_code == 200 and int(head.headers['Content-Length']) == len(clip)
                full = auth_client.get(url, timeout=10)
                assert full.status_code == 200 and full.content == clip
                partial = auth_client.get(url, headers={'Range':'bytes=0-15'}, timeout=10)
                assert partial.status_code == 206 and partial.content == clip[:16]
                assert partial.headers['Content-Range'] == f'bytes 0-15/{len(clip)}'
                assert requests.get(url, timeout=10).status_code == 401
                return
        time.sleep(1)
    raise AssertionError("MP4 asset did not complete within 30 seconds")
