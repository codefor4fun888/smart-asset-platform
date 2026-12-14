"""Small, bounded signature check for conventional ISO-BMFF MP4 uploads.

This is not a full video decoder or a guarantee that every codec is playable.
"""
from pathlib import Path


def has_mp4_signature(path):
    path = Path(path)
    with path.open("rb") as stream:
        header = stream.read(16)
    if len(header) != 16 or header[4:8] != b"ftyp":
        return False
    box_size = int.from_bytes(header[:4], "big")
    return 16 <= box_size <= path.stat().st_size and box_size % 4 == 0
