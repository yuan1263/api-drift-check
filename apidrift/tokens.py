"""Offline-friendly tiktoken loading for api-drift-check.

The o200k_base BPE file is shipped inside the package so the default token
estimate works in the one-file Windows build without a network download.
Other encoding names still use tiktoken's normal download/cache path.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

O200K_BASE_URL = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
O200K_BASE_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
# tiktoken names its cache file after sha1(blobpath).
O200K_BASE_CACHE_KEY = "fb374d419588a4632f3f557e76b4b70aebbca790"
BUNDLED_ENCODINGS = ("o200k_base",)


def bundled_cache_dir() -> Path:
    """Directory holding the bundled tiktoken cache files."""
    return Path(__file__).resolve().parent / "vendor" / "tiktoken_cache"


def prepare_tiktoken_cache(encoding: str) -> Path | None:
    """Point tiktoken at the bundled cache for encodings we ship."""
    if encoding not in BUNDLED_ENCODINGS:
        return None
    cache_dir = bundled_cache_dir()
    if (cache_dir / O200K_BASE_CACHE_KEY).is_file():
        os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(cache_dir))
        return cache_dir
    return None


def get_encoding(encoding: str = "o200k_base") -> Any:
    """Load a tiktoken encoding, using the bundled cache when available."""
    prepare_tiktoken_cache(encoding)
    import tiktoken  # type: ignore

    return tiktoken.get_encoding(encoding)
