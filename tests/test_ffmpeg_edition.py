"""FFmpeg lite + «Paquete de códecs completo»: orden de búsqueda y aviso cuando falta un códec."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cine import media_engine as me  # noqa: E402


class EditionTests(unittest.TestCase):
    def test_codec_pack_has_priority(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d)
            (app / "codecs").mkdir()
            (app / "bin").mkdir()
            for folder in ("codecs", "bin"):
                (app / folder / "ffmpeg.exe").write_bytes(b"")
            with mock.patch.object(me, "_app_dir", return_value=app), \
                    mock.patch.object(me.os, "name", "nt"):
                self.assertEqual(Path(me.find_tool("ffmpeg")), app / "codecs" / "ffmpeg.exe")
                self.assertTrue(me.codec_pack_installed())
                (app / "codecs" / "ffmpeg.exe").unlink()
                self.assertEqual(Path(me.find_tool("ffmpeg")), app / "bin" / "ffmpeg.exe")
                self.assertFalse(me.codec_pack_installed())

    def test_hint_only_for_missing_codec_on_lite(self):
        err = "Decoder (codec wmapro) not found for input stream #0:1"
        with mock.patch.object(me, "ffmpeg_edition", return_value="lite"):
            self.assertIn("Paquete de códecs completo", me.with_pack_hint(err))
            self.assertEqual(me.with_pack_hint("No space left on device"), "No space left on device")
        with mock.patch.object(me, "ffmpeg_edition", return_value="completo"):
            self.assertEqual(me.with_pack_hint(err), err)


if __name__ == "__main__":
    unittest.main()
