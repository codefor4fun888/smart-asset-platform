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