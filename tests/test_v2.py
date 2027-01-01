"""V2 packaging and offline-token tests for api-drift-check (standard library unittest)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apidrift import __version__  # noqa: E402
from apidrift import cli  # noqa: E402
from apidrift.tokens import (  # noqa: E402
    O200K_BASE_CACHE_KEY,
    O200K_BASE_SHA256,
    bundled_cache_dir,
    get_encoding,
)


class OfflineTokens(unittest.TestCase):
    def test_bundled_o200k_file_matches_tiktoken_hash(self) -> None:
        cache_file = bundled_cache_dir() / O200K_BASE_CACHE_KEY
        self.assertTrue(cache_file.is_file(), "bundled o200k_base cache file is missing")
        digest = hashlib.sha256(cache_file.read_bytes()).hexdigest()
        self.assertEqual(digest, O200K_BASE_SHA256)

    def test_get_encoding_prefers_bundled_cache(self) -> None:
        previous = os.environ.pop("TIKTOKEN_CACHE_DIR", None)
        try:
            enc = get_encoding("o200k_base")
            self.assertEqual(os.environ.get("TIKTOKEN_CACHE_DIR"), str(bundled_cache_dir()))
            self.assertGreater(len(enc.encode("你好，api-drift-check")), 0)
        finally:
            if previous is None:
                os.environ.pop("TIKTOKEN_CACHE_DIR", None)
            else:
                os.environ["TIKTOKEN_CACHE_DIR"] = previous


class V2CliHelpers(unittest.TestCase):
    def test_version_is_v2(self) -> None:
        self.assertEqual(__version__, "0.2.0")

    def test_frozen_default_output_is_next_to_exe(self) -> None:
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "executable", str(ROOT / "dist" / "api-drift-check.exe")
        ):
            self.assertEqual(cli.default_output_dir(), ROOT / "dist" / "reports")

    def test_source_default_output_stays_in_project(self) -> None:
        self.assertEqual(cli.default_output_dir(), ROOT / "reports")

    def test_interactive_menu_can_exit_and_reprompts(self) -> None:
        output = io.StringIO()
        with mock.patch("builtins.input", side_effect=["9", "0"]), contextlib.redirect_stdout(output):
            self.assertEqual(cli.interactive_menu(), 0)
        text = output.getvalue()
        self.assertIn("v0.2.0", text)
        self.assertIn("正常演示", text)
        self.assertIn("没有这个选项", text)


if __name__ == "__main__":
    unittest.main()
