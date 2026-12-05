"""Gestor de pistas de audio: comparador de calidad, plan sugerido, ahorro de espacio, argumentos de
ffmpeg multi-pista, idiomas preferidos y comprobación de versiones en GitHub."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cine import config  # noqa: E402
from cine.analyzer import (PLAN_ALL, PLAN_MAIN, PLAN_PREFERRED, PLAN_SMART, diagnose,  # noqa: E402
                           parse_text, suggest_audio_plan)
from cine.media_engine import (AudioPlan, build_plan_args, estimate_plan_bytes, plan_output_tag,  # noqa: E402
                               track_bytes)
from cine.models import ACTION_CONVERT, ACTION_COPY, ACTION_DROP, language_family, language_matches  # noqa: E402
from cine.profiles import AUDIO_BY_KEY, DISPLAY_BY_KEY  # noqa: E402
from cine.updater import info_from_release, info_from_tags, is_newer, parse_version  # noqa: E402
from tests.test_levels import GENERAL, audio, video  # noqa: E402

TRUEHD_EN = audio(1, "MLP FBA", "A_TRUEHD", 8, "English", default=True,
                  extra="Commercial name : Dolby TrueHD with Dolby Atmos\nBit rate : 4200 kb/s\n")
AC3_EN = audio(2, "AC-3", "A_AC3", 6, "English", extra="Bit rate : 640 kb/s\n")
AC3_EN_448 = audio(2, "AC-3", "A_AC3", 6, "English", extra="Bit rate : 448 kb/s\n")
EAC3_ATMOS_EN = audio(2, "E-AC-3 JOC", "A_EAC3", 6, "English",
                      extra="Commercial name : Dolby Digital Plus with Dolby Atmos\nBit rate : 768 kb/s\n")
AAC_EN = audio(2, "AAC LC", "A_AAC-2", 2, "English", extra="Bit rate : 192 kb/s\n")
FRE = audio(3, "AC-3", "A_AC3", 6, "French", extra="Bit rate : 640 kb/s\n")
POR = audio(4, "AC-3", "A_AC3", 6, "Portuguese", extra="Bit rate : 448 kb/s\n")
LAT = audio(5, "AC-3", "A_AC3", 6, "Spanish", title="Latino", extra="Bit rate : 448 kb/s\n")
PREF = ["en", "es-419", "es-ES"]


def rep_of(*tracks: str, duration: float = 7200.0, size: int = 60 * 1024 ** 3):
    rep = parse_text(GENERAL + video(3840, 2160) + "".join(tracks))
    rep.source, rep.path = "file", r"C:\Peliculas\Pelicula.2010.2160p.REMUX.mkv"
    rep.duration_s, rep.size_bytes = duration, size
    return rep


def compare(rep, disp="s90c", bar="q930c"):
    return diagnose(rep, disp, bar).audio_compare


class ComparatorTests(unittest.TestCase):
    def test_truehd_vs_ac3_on_eac3_system_improves(self):
        c = compare(rep_of(TRUEHD_EN, AC3_EN))[0]
        self.assertTrue(c.improves)
        self.assertIn("mejora la calidad", c.message)
        self.assertIn("Audio #2 (AC-3 5.1)", c.message)

    def test_truehd_vs_stereo_improves(self):
        self.assertTrue(compare(rep_of(TRUEHD_EN, AAC_EN))[0].improves)

    def test_eac3_atmos_alternative_does_not_improve(self):
        c = compare(rep_of(TRUEHD_EN, EAC3_ATMOS_EN))[0]
        self.assertFalse(c.improves)
        self.assertIn("sin Atmos", c.message)
        self.assertIn("Conserva Audio #2", c.message)

    def test_sony_ac3_640_is_already_the_maximum(self):
        c = compare(rep_of(TRUEHD_EN, AC3_EN), "s90c", "hts20r")[0]
        self.assertFalse(c.improves)
        self.assertIn("formato máximo de tu equipo (AC-3 5.1)", c.message)

    def test_sony_ac3_448_improves_to_640(self):
        self.assertTrue(compare(rep_of(TRUEHD_EN, AC3_EN_448), "s90c", "hts20r")[0].improves)

    def test_no_alternative_means_conversion_is_needed(self):
        c = compare(rep_of(TRUEHD_EN, FRE))[0]
        self.assertTrue(c.needed and c.recommended)
        self.assertIn("necesario", c.message)

    def test_manage_button_rules(self):
        self.assertTrue(diagnose(rep_of(TRUEHD_EN, AC3_EN), "s90c", "q930c").can_manage_audio)   # bloqueada
        self.assertTrue(diagnose(rep_of(AC3_EN.replace("Audio #2", "Audio #1"), FRE), "s90c", "q930c")
                        .can_manage_audio)                                                       # 2+ pistas
        single = rep_of(AC3_EN.replace("Audio #2", "Audio #1"))
        self.assertFalse(diagnose(single, "s90c", "q930c").can_manage_audio)
        single.source = "text"
        self.assertFalse(diagnose(rep_of(TRUEHD_EN, AC3_EN), "s90c", "q930c").report.source != "file")


class SuggestedPlanTests(unittest.TestCase):
    D, B = DISPLAY_BY_KEY["s90c"], AUDIO_BY_KEY["q930c"]

    def test_improves_converts_and_drops_redundant_and_extra_languages(self):
        actions, default = suggest_audio_plan(rep_of(TRUEHD_EN, AC3_EN, FRE, POR, LAT), self.D, self.B, PREF)
        self.assertEqual(actions, {1: ACTION_CONVERT, 2: ACTION_DROP, 3: ACTION_DROP, 4: ACTION_DROP,
                                   5: ACTION_COPY})
        self.assertEqual(default, 1)

    def test_no_improvement_drops_blocked_and_keeps_alternative_as_default(self):
        actions, default = suggest_audio_plan(rep_of(TRUEHD_EN, EAC3_ATMOS_EN, FRE), self.D, self.B, PREF)
        self.assertEqual((actions[1], actions[2], actions[3]), (ACTION_DROP, ACTION_COPY, ACTION_DROP))
        self.assertEqual(default, 2)

    def test_original_language_is_kept_even_if_not_preferred(self):
        jpn = audio(1, "AC-3", "A_AC3", 6, "Japanese", default=True, extra="Bit rate : 640 kb/s\n")
        actions, default = suggest_audio_plan(rep_of(jpn, LAT.replace("Audio #5", "Audio #2"), FRE), self.D,
                                              self.B, PREF)
        self.assertEqual((actions[1], actions[2], actions[3]), (ACTION_COPY, ACTION_COPY, ACTION_DROP))
        self.assertEqual(default, 1)
        strict, _ = suggest_audio_plan(rep_of(jpn, LAT.replace("Audio #5", "Audio #2")), self.D, self.B, PREF,
                                       PLAN_PREFERRED)
        self.assertEqual(strict[1], ACTION_DROP)

    def test_main_only_and_keep_all(self):
        rep = rep_of(TRUEHD_EN, AC3_EN, FRE, LAT)
        main, _ = suggest_audio_plan(rep, self.D, self.B, PREF, PLAN_MAIN)
        self.assertEqual([i for i, a in main.items() if a != ACTION_DROP], [1])
        keep, default = suggest_audio_plan(rep, self.D, self.B, PREF, PLAN_ALL)
        self.assertEqual(set(keep.values()), {ACTION_COPY})
        self.assertEqual(default, 1)
        self.assertEqual(suggest_audio_plan(rep, self.D, self.B, PREF, PLAN_SMART)[1], 1)


class SizeTests(unittest.TestCase):
    def test_track_size_prefers_number_of_bytes(self):
        rep = rep_of(TRUEHD_EN, AC3_EN)
        rep.audios[0].size_bytes = 3_000_000_000
        self.assertEqual(track_bytes(rep.audios[0], 7200), (3_000_000_000, True))
        self.assertEqual(track_bytes(rep.audios[1], 7200), (640_000 * 7200 // 8, True))

    def test_truehd_without_bitrate_uses_typical_estimate(self):
        rep = rep_of(TRUEHD_EN.replace("Bit rate : 4200 kb/s\n", ""))
        size, exact = track_bytes(rep.audios[0], 3600)
        self.assertFalse(exact)
        self.assertGreater(size, 1_500_000_000)

    def test_plan_savings(self):
        rep = rep_of(TRUEHD_EN, AC3_EN, FRE)
        plan = AudioPlan({1: ACTION_CONVERT, 2: ACTION_DROP, 3: ACTION_DROP}, 1, "eac3", "768k")
        cur, new = estimate_plan_bytes(rep, plan)
        removed = (4200 + 640 + 640) * 1000 * 7200 / 8
        added = 768 * 1000 * 7200 / 8
        self.assertEqual(cur, rep.size_bytes)
        self.assertAlmostEqual(cur - new, removed - added, delta=2)
        self.assertEqual(estimate_plan_bytes(rep, AudioPlan({1: ACTION_COPY, 2: ACTION_COPY, 3: ACTION_COPY}))[1],
                         cur)


class PlanArgsTests(unittest.TestCase):
    def test_convert_copy_drop_and_default(self):
        rep = rep_of(TRUEHD_EN, AC3_EN, FRE, POR, LAT)
        plan = AudioPlan({1: ACTION_CONVERT, 2: ACTION_DROP, 3: ACTION_DROP, 4: ACTION_DROP, 5: ACTION_COPY},
                         1, "eac3", "1024k")
        args = build_plan_args(rep, plan, Path("out.mkv"))
        joined = " ".join(args)
        self.assertIn("-map 0:V:0? -map 0:a:0 -map 0:a:4 -map 0:s?", joined)
        self.assertIn("-c:v copy", joined)
        self.assertIn("-c:s copy", joined)
        self.assertIn("-c:a:0 eac3 -b:a:0 1024k -ac:a:0 6", joined)
        self.assertIn("-c:a:1 copy", joined)
        self.assertIn("-disposition:a 0 -disposition:a:0 default", joined)
        self.assertNotIn("0:a:1", joined)
        self.assertEqual(args[-1], "out.mkv")

    def test_default_points_to_output_index(self):
        rep = rep_of(TRUEHD_EN, AC3_EN, FRE)
        plan = AudioPlan({1: ACTION_DROP, 2: ACTION_COPY, 3: ACTION_COPY}, 3)
        joined = " ".join(build_plan_args(rep, plan, Path("o.mkv")))
        self.assertIn("-disposition:a:1 default", joined)
        self.assertEqual(plan_output_tag(plan), "Audio optimizado")

    def test_ac3_and_stereo_bitrates(self):
        stereo = audio(1, "DTS", "A_DTS", 2, "English", default=True)
        rep = rep_of(stereo)
        joined = " ".join(build_plan_args(rep, AudioPlan({1: ACTION_CONVERT}, 1, "ac3", "640k"), Path("o.mkv")))
        self.assertIn("-c:a:0 ac3 -b:a:0 192k -ac:a:0 2", joined)

    def test_all_dropped_is_rejected(self):
        rep = rep_of(TRUEHD_EN, AC3_EN)
        with self.assertRaises(ValueError):
            build_plan_args(rep, AudioPlan({1: ACTION_DROP, 2: ACTION_DROP}), Path("o.mkv"))


class LanguagePrefsTests(unittest.TestCase):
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

    def test_families_and_matching(self):
        self.assertEqual({language_family(c) for c in ("fre", "fra", "fr", "french")}, {"fr"})
        self.assertTrue(language_matches("es", ["es-419"]))
        self.assertTrue(language_matches("por", ["pt"]))
        self.assertFalse(language_matches("fre", ["en", "es-419"]))

    def test_languages_bitrates_and_updates_persist(self):
        p = config.load_prefs()
        self.assertEqual(p.audio_languages, ["en", "es-419", "es-ES"])
        self.assertTrue(p.check_updates)
        p.audio_languages, p.convert_bitrate, p.check_updates = ["ja", "es-419"], "1536k", False
        config.save_prefs(p)
        again = config.load_prefs()
        self.assertEqual((again.audio_languages, again.convert_bitrate, again.check_updates),
                         (["ja", "es-419"], "1536k", False))

    def test_invalid_languages_fall_back(self):
        config.write_all({"app": {"audio_languages": ["klingon"], "check_updates": "sí"}})
        p = config.load_prefs()
        self.assertEqual((p.audio_languages, p.check_updates), (["en", "es-419", "es-ES"], True))

    def test_high_eac3_bitrates_and_ac3_cap(self):
        self.assertEqual(config.effective_bitrate("eac3", "768k", "1536k"), "1536k")
        self.assertEqual(config.effective_bitrate("ac3", "640k", "1024k"), "640k")


class UpdaterTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(parse_version("v3.1.0"), (3, 1, 0))
        self.assertEqual(parse_version("Analizador 4"), (4, 0, 0))
        self.assertTrue(is_newer("v3.10.0", "3.9.2"))
        self.assertFalse(is_newer("3.1.0", "3.1.0"))
        self.assertFalse(is_newer("sin versión", "3.1.0"))

    def test_release_and_tag_parsing(self):
        info = info_from_release({"tag_name": "v3.2.0", "html_url": "https://x/rel", "body": "Novedades",
                                  "assets": [{"name": "AnalizadorCine-codecs-completos.zip",
                                              "browser_download_url": "https://x/codecs.zip"},
                                             {"name": "AnalizadorCine-v3.2.0.zip",
                                              "browser_download_url": "https://x/app.zip"}]})
        self.assertEqual((info.version, info.url, info.download_url), ("3.2.0", "https://x/rel", "https://x/app.zip"))
        self.assertIsNone(info_from_release({"tag_name": "v9.0.0", "prerelease": True}))
        self.assertEqual(info_from_tags([{"name": "v3.0.0"}, {"name": "v3.10.1"}, {"name": "beta"}]).version,
                         "3.10.1")


if __name__ == "__main__":
    unittest.main()


class ConvertKeepOriginalTests(unittest.TestCase):
    def test_same_stream_mapped_twice_converted_first_and_default(self):
        from cine.models import ACTION_CONVERT_KEEP
        rep = rep_of(TRUEHD_EN, AC3_EN, FRE)
        plan = AudioPlan({1: ACTION_CONVERT_KEEP, 2: ACTION_DROP, 3: ACTION_COPY}, 1, "eac3", "768k")
        args = build_plan_args(rep, plan, Path("o.mkv"))
        joined = " ".join(args)
        self.assertIn("-map 0:a:0 -map 0:a:0 -map 0:a:2 -map 0:s?", joined)
        self.assertIn("-c:a:0 eac3 -b:a:0 768k -ac:a:0 6", joined)
        self.assertIn("-c:a:1 copy", joined)                 # TrueHD original intacta
        self.assertIn("-c:a:2 copy", joined)
        self.assertIn("-disposition:a 0 -disposition:a:0 default", joined)
        self.assertNotIn("-disposition:a:1 default", joined)
        self.assertEqual(plan.output_count(rep), 3)

    def test_default_on_a_later_track_shifts_by_the_extra_output(self):
        from cine.models import ACTION_CONVERT_KEEP
        rep = rep_of(TRUEHD_EN, AC3_EN, FRE)
        plan = AudioPlan({1: ACTION_CONVERT_KEEP, 2: ACTION_COPY, 3: ACTION_DROP}, 2, "ac3", "640k")
        joined = " ".join(build_plan_args(rep, plan, Path("o.mkv")))
        self.assertIn("-c:a:0 ac3 -b:a:0 640k", joined)
        self.assertIn("-disposition:a:2 default", joined)

    def test_size_adds_converted_track_and_keeps_original(self):
        from cine.models import ACTION_CONVERT_KEEP
        rep = rep_of(TRUEHD_EN, AC3_EN)
        plan = AudioPlan({1: ACTION_CONVERT_KEEP, 2: ACTION_COPY}, 1, "eac3", "1024k")
        cur, new = estimate_plan_bytes(rep, plan)
        self.assertEqual(new - cur, 1024 * 1000 * 7200 // 8)


class PresetAndContrastTests(unittest.TestCase):
    def test_eleven_presets_four_featured_default_first(self):
        from cine.theme import DEFAULT_PRESET, FEATURED_PRESETS, LEVEL_PRESETS, is_hex
        self.assertEqual(len(LEVEL_PRESETS), 11)
        self.assertEqual(FEATURED_PRESETS, ("cinematografico", "editorial", "separacion", "cyberpunk"))
        self.assertEqual(DEFAULT_PRESET, "cinematografico")
        self.assertEqual(LEVEL_PRESETS["okabe"][1][0], "#005282")
        for name, cols in LEVEL_PRESETS.values():
            self.assertEqual(len(cols), 7, name)
            self.assertTrue(all(is_hex(c) for c in cols), name)
        self.assertEqual(list(LEVEL_PRESETS["cinematografico"][1]), config.DEFAULT_LEVEL_COLORS)

    def test_readable_on_keeps_hue_and_changes_lightness_minimally(self):
        import colorsys
        from cine.theme import LIGHT, contrast_ratio, readable_on

        def hls(c):
            return colorsys.rgb_to_hls(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        for c in ("#72EFDD", "#F4D35E", "#F15BB5", "#84A98C"):
            r = readable_on(c, LIGHT.bg, 4.5)
            self.assertGreaterEqual(contrast_ratio(r, LIGHT.bg), 4.5)
            self.assertLess(contrast_ratio(r, LIGHT.bg), 4.75, (c, r))          # lo justo, no de más
            self.assertAlmostEqual(hls(r)[0], hls(c)[0], delta=0.02)            # mismo tono

    def test_named_preset_adopts_current_colors_custom_is_kept(self):
        from cine.ui import _sync_preset_colors
        p = config.AppPrefs(level_preset="cinematografico", level_colors=["#D9A420"] * 7)
        _sync_preset_colors(p)
        self.assertEqual(p.level_colors[0], "#3A5A40")
        c = config.AppPrefs(level_preset="custom", level_colors=["#111111"] * 7)
        _sync_preset_colors(c)
        self.assertEqual(c.level_colors, ["#111111"] * 7)
        gone = config.AppPrefs(level_preset="ya-no-existe", level_colors=["#222222"] * 7)
        _sync_preset_colors(gone)
        self.assertEqual((gone.level_preset, gone.level_colors[0]), ("custom", "#222222"))
