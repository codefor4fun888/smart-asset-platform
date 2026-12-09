import os
import base64

import pytest


@pytest.fixture
def base_url():
    return os.getenv(
        "TEST_BASE_URL",
        "http://localhost:8000"
    ).rstrip("/")


@pytest.fixture
def sample_image():
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCA"
        "AAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII="
    )