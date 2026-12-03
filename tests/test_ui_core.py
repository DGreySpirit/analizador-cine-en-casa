"""Pruebas de la parte no visual del rediseño: config.json compartido, bitrate y etiquetas recomendadas."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cine import config  # noqa: E402
from cine import subtitles_client as sc  # noqa: E402
from cine.analyzer import Level  # noqa: E402
from cine.guide import grouped, recommended_tags  # noqa: E402


class SharedConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = self.tmp.name

    def tearDown(self):
        if self._old is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = self._old
        self.tmp.cleanup()

    def test_prefs_and_opensubtitles_do_not_overwrite_each_other(self):
        cfg = sc.load_config()
        cfg.language, cfg.lang_suffix = "en", True
        sc.save_config(cfg)
        p = config.load_prefs()
        p.theme, p.display, p.convert_bitrate = "dark", "tvbox3", "768k"
        config.save_prefs(p)
        cfg2 = sc.load_config()
        cfg2.username = "alguien"
        sc.save_config(cfg2)                       # vuelve a escribir la raíz…
        again = config.load_prefs()                # …sin borrar la sección "app"
        self.assertEqual((again.theme, again.display, again.convert_bitrate), ("dark", "tvbox3", "768k"))
        final = sc.load_config()
        self.assertEqual((final.language, final.lang_suffix, final.username), ("en", True, "alguien"))
        raw = json.loads(config.config_path().read_text(encoding="utf-8"))
        self.assertIn("app", raw)

    def test_invalid_values_fall_back_to_defaults(self):
        config.write_all({"app": {"theme": "neón", "convert_bitrate": "9000k", "sidebar_view": 3}})
        p = config.load_prefs()
        self.assertEqual((p.theme, p.convert_bitrate, p.sidebar_view), ("light", "auto", "diagnosis"))

    def test_corrupt_file_is_ignored(self):
        config.config_path().parent.mkdir(parents=True, exist_ok=True)
        config.config_path().write_text("{no es json", encoding="utf-8")
        self.assertEqual(config.load_prefs(), config.AppPrefs())


class BitrateTests(unittest.TestCase):
    def test_auto_keeps_suggestion(self):
        self.assertEqual(config.effective_bitrate("eac3", "640k", "auto"), "640k")

    def test_eac3_accepts_768(self):
        self.assertEqual(config.effective_bitrate("eac3", "640k", "768k"), "768k")

    def test_ac3_is_capped_at_640(self):
        self.assertEqual(config.effective_bitrate("ac3", "640k", "768k"), "640k")


class GuideTests(unittest.TestCase):
    def test_every_combo_has_tags_in_all_parts(self):
        from cine.profiles import AUDIO_SYSTEMS, DISPLAYS
        for d in DISPLAYS:
            for a in AUDIO_SYSTEMS:
                tags = recommended_tags(d.key, a.key)
                self.assertEqual({t.part for t in tags}, {"video", "audio", "subs"}, (d.key, a.key))

    def test_samsung_tv_avoids_dolby_vision_profile_5_and_prefers_srt(self):
        g = grouped("s90c", "q930c")
        avoid = " ".join(t.tag for t in g[Level.BLOCKED])
        best = " ".join(t.tag for t in g[Level.OPTIMAL])
        self.assertIn("P5", avoid)
        self.assertIn("SRT", best)


if __name__ == "__main__":
    unittest.main()


class SevenLevelTests(unittest.TestCase):
    def test_weakest_link_and_excellence_exception(self):
        from cine.analyzer import overall_level
        L = Level
        self.assertEqual(overall_level(L.MAX, L.OPTIMAL, L.OPTIMAL), L.MAX)        # excepción de excelencia
        self.assertEqual(overall_level(L.OPTIMAL, L.OPTIMAL, L.OPTIMAL), L.OPTIMAL)
        self.assertEqual(overall_level(L.MAX, L.ACCEPTABLE, L.OPTIMAL), L.ACCEPTABLE)
        self.assertEqual(overall_level(L.MAX, L.BLOCKED, L.FIXABLE), L.BLOCKED)
        self.assertEqual(overall_level(L.MAX, L.OPTIMAL, L.MISSING), L.MISSING)
        self.assertEqual(overall_level(L.GREY, L.OPTIMAL, L.GREY), L.OPTIMAL)       # sin datos no empeora

    def test_blocked_overall_reads_no_recomendado(self):
        from cine.analyzer import EXECUTIVE_TEXT
        self.assertEqual(EXECUTIVE_TEXT[Level.BLOCKED], "No recomendado")

    def test_no_mejorable_label_left(self):
        from cine.analyzer import LEVEL_TEXT
        self.assertNotIn("Mejorable", LEVEL_TEXT.values())
        self.assertEqual([int(lv) for lv in Level if lv], list(range(1, 8)))


class ContrastTests(unittest.TestCase):
    def test_contrasting_text_picks_best_ink(self):
        from cine.theme import get_contrasting_text_color as ink
        self.assertEqual(ink("#D9A420"), "#141413")      # dorado claro → texto oscuro
        self.assertEqual(ink("#3A5A40"), "#FFFFFF")      # verde bosque → texto blanco
        self.assertEqual(ink("#B53D32"), "#FFFFFF")

    def test_every_preset_pill_meets_contrast(self):
        from cine.theme import LEVEL_PRESETS, contrast_ratio, get_contrasting_text_color
        for _name, cols in LEVEL_PRESETS.values():
            self.assertEqual(len(cols), 7)
            for c in cols:
                self.assertGreaterEqual(contrast_ratio(c, get_contrasting_text_color(c)), 3.0, c)

    def test_readable_on_reaches_ratio_on_both_themes(self):
        from cine.theme import DARK, LIGHT, LEVEL_PRESETS, contrast_ratio, readable_on
        for _name, cols in LEVEL_PRESETS.values():
            for c in cols:
                for bg in (LIGHT.bg, DARK.bg, LIGHT.surface, DARK.surface):
                    self.assertGreaterEqual(contrast_ratio(readable_on(c, bg, 4.5), bg), 4.5, (c, bg))


class LevelColorPrefsTests(SharedConfigTests):
    def test_default_is_cinematografico_and_custom_persists(self):
        p = config.load_prefs()
        self.assertEqual(p.level_preset, "cinematografico")
        self.assertEqual(p.level_colors[0], "#D9A420")
        p.level_preset, p.level_colors = "custom", ["#111111"] * 7
        config.save_prefs(p)
        again = config.load_prefs()
        self.assertEqual((again.level_preset, again.level_colors), ("custom", ["#111111"] * 7))

    def test_bad_colors_are_ignored(self):
        config.write_all({"app": {"level_colors": ["rojo"] * 7}})
        self.assertEqual(config.load_prefs().level_colors, config.DEFAULT_LEVEL_COLORS)


class BatchProbeTests(unittest.TestCase):
    def test_broken_file_does_not_stop_the_batch(self):
        import threading
        from cine import media_engine as me
        calls = []
        orig = me.probe_file

        def fake(p):
            if "roto" in str(p):
                raise RuntimeError("archivo dañado")
            return f"rep:{Path(p).name}"
        me.probe_file = fake
        try:
            fin = threading.Event()
            job = me.BatchProbeJob([Path("a.mkv"), Path("roto.mkv"), Path("b.mkv"), Path("c.mkv")],
                                   lambda p, r: calls.append(("ok", Path(p).name)),
                                   lambda p, m: calls.append(("err", Path(p).name)), fin.set, workers=4).start()
            self.assertTrue(fin.wait(5))
        finally:
            me.probe_file = orig
        self.assertEqual(sorted(calls), [("err", "roto.mkv"), ("ok", "a.mkv"), ("ok", "b.mkv"), ("ok", "c.mkv")])
        self.assertFalse(job.stopped)
