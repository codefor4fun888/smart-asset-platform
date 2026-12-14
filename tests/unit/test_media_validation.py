import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("media_validation", Path(__file__).resolve().parents[2] / "app-processor" / "media_validation.py")
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


def test_real_mp4_fixture():
    assert validator.has_mp4_signature(Path(__file__).resolve().parents[1] / "fixtures" / "smartvault-video.mp4")


@pytest.mark.parametrize("data", [b"", b"not an mp4 file", b"\x00\x00\x00\x08ftypisom0000", b"\x00\x00\x01\x00ftypisom0000"])
def test_invalid_mp4(data, tmp_path):
    path = tmp_path / "bad.mp4"
    path.write_bytes(data)
    assert not validator.has_mp4_signature(path)
