"""Pruebas sin red de la integración OpenSubtitles (hash, nombres, IMDb, veredicto de .srt externo)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cine import subtitles_client as sc  # noqa: E402
from cine.analyzer import Level, diagnose, parse_text  # noqa: E402
from cine.models import clean_release_name, find_imdb_id  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import V_4K_HDR10_HEVC, A_EAC3_ATMOS, _custom  # noqa: E402


def _ref_hash(path: str) -> str:
    """Implementación de referencia independiente (enteros de 8 bytes, little-endian)."""
    size = os.path.getsize(path)
    h = size
    with open(path, "rb") as f:
        head = f.read(65536)
        f.seek(size - 65536)
        tail = f.read(65536)
    for buf in (head, tail):
        for i in range(0, len(buf), 8):
            h += int.from_bytes(buf[i:i + 8], "little")
    return f"{h % 2**64:016x}"


class HashTests(unittest.TestCase):
    def test_hash_matches_reference(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "video.mkv")
            p.write_bytes(bytes((i * 37 + 11) % 256 for i in range(300_000)))
            h, size = sc.opensubtitles_hash(p)
            self.assertEqual(size, 300_000)
            self.assertEqual(h, _ref_hash(str(p)))
            self.assertEqual(len(h), 16)

    def test_hash_small_file_errors(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "tiny.mkv")
            p.write_bytes(b"x" * 1000)
            with self.assertRaises(sc.SubtitleError):
                sc.opensubtitles_hash(p)


class NameTests(unittest.TestCase):
    def test_clean_release_names(self):
        cases = {
            "Dune.Part.One.2021.2160p.UHD.BluRay.REMUX.DV.HDR.HEVC.TrueHD.Atmos-FGT.mkv": "Dune Part One 2021",
            "The.Last.of.Us.S01E03.2160p.WEB-DL.DDP5.1.Atmos.DV.H.265-FLUX.mkv": "The Last of Us S01E03",
            "Blade.Runner.2049.2017.1080p.BluRay.x264.mkv": "Blade Runner 2049 2017",
            "1917.2019.2160p.UHD.BluRay.mkv": "1917 2019",
        }
        for raw, want in cases.items():
            self.assertEqual(clean_release_name(raw), want, raw)

    def test_find_imdb(self):
        self.assertEqual(find_imdb_id("IMDB: https://www.imdb.com/title/tt1160419/"), "tt1160419")
        self.assertEqual(find_imdb_id("nada aquí", "tt15239678 extra"), "tt15239678")
        self.assertEqual(find_imdb_id("sin id"), "")

    def test_srt_destination(self):
        v = Path(r"D:\Pelis\Dune.Part.One.2021.mkv")
        self.assertEqual(sc.srt_destination(v, "ea"), v.with_name("Dune.Part.One.2021.srt"))
        self.assertTrue(sc.srt_destination(v, "ea", True).name.endswith(".es.srt"))


SAMPLE = {"data": [
    {"attributes": {"language": "ea", "download_count": 900, "fps": 23.976, "hearing_impaired": False,
                    "moviehash_match": False, "release": "Dune.Part.One.2021.1080p.WEB",
                    "files": [{"file_id": 11, "file_name": "dune.web.srt"}],
                    "feature_details": {"title": "Dune", "year": 2021}}},
    {"attributes": {"language": "ea", "download_count": 50, "fps": "23.976", "hearing_impaired": False,
                    "moviehash_match": True, "release": "Otra.Version",
                    "files": [{"file_id": 22, "file_name": "x.srt"}]}},
    {"attributes": {"language": "es", "download_count": 300, "fps": None,
                    "release": "Dune.Part.One.2021.2160p.UHD.BluRay.REMUX-FGT",
                    "files": [{"file_id": 33, "file_name": "remux.srt"}]}},
    {"attributes": {"language": "ea", "download_count": 9999, "files": []}},   # sin archivo → descartado
]}


class ClientParsingTests(unittest.TestCase):
    def test_search_sorting_and_parsing(self):
        client = sc.OpenSubtitlesClient(sc.OSConfig())
        seen = {}

        def fake(method, path, params=None, body=None, base=None):
            seen.update(params or {})
            return SAMPLE
        client._request = fake  # type: ignore[assignment]
        res = client.search("Dune Part One 2021", "tt1160419", "ea", False, "abc",
                            "Dune.Part.One.2021.2160p.UHD.BluRay.REMUX-FGT.mkv")
        self.assertEqual(seen["imdb_id"], "1160419")
        self.assertNotIn("query", seen)
        self.assertEqual(seen["hearing_impaired"], "exclude")
        self.assertEqual([r.file_id for r in res], [22, 33, 11])     # hash > release > descargas
        self.assertTrue(res[0].hash_match and res[0].synced)
        self.assertTrue(res[1].release_match)
        self.assertEqual(res[2].fps, 23.976)
        self.assertIsNone(res[1].fps)

    def test_split_query(self):
        self.assertEqual(sc._split_query("Dune Part One 2021"), {"query": "Dune Part One", "year": 2021})
        self.assertEqual(sc._split_query("The Last of Us S01E03"),
                         {"query": "The Last of Us", "season_number": 1, "episode_number": 3})
        self.assertEqual(sc._split_query("1917"), {"query": "1917"})

    def test_utf8_conversion(self):
        self.assertEqual(sc._to_utf8("Canción".encode("cp1252")), "Canción".encode("utf-8"))
        self.assertEqual(sc._to_utf8("ñ".encode("utf-8")), "ñ".encode("utf-8"))


class ExternalSubVerdictTests(unittest.TestCase):
    def _rep(self, subs):
        rep = parse_text(_custom(V_4K_HDR10_HEVC, A_EAC3_ATMOS))
        rep.name = "Pelicula.mkv"          # stem se deriva del nombre
        rep.external_subs = subs
        return rep

    def test_exact_srt_is_green(self):
        d = diagnose(self._rep([r"D:\x\Pelicula.srt"]), "s90c", "q930c")
        self.assertEqual(d.subs.level, Level.OPTIMAL)

    def test_suffix_on_samsung_is_mustard(self):
        d = diagnose(self._rep([r"D:\x\Pelicula.es.srt"]), "s90c", "q930c")
        self.assertEqual(d.subs.level, Level.FIXABLE)

    def test_suffix_elsewhere_is_green(self):
        d = diagnose(self._rep([r"D:\x\Pelicula.es.srt"]), "ccgtv", "q930c")
        self.assertEqual(d.subs.level, Level.OPTIMAL)


if __name__ == "__main__":
    unittest.main()
