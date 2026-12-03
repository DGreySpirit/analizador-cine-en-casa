"""Pruebas de los niveles del veredicto (Máxima Calidad · Aceptable · Mejorable · Bloqueado / Mapeo
Incorrecto · Óptimo / Solucionable), del easter egg y de los equipos QN70F / HW-Q600F.
Ejecutar:  python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cine.analyzer import Level, diagnose, is_commentary, parse_text, worst  # noqa: E402
from cine.models import AudioTrack  # noqa: E402
from cine.profiles import AUDIO_BY_KEY, DISPLAY_BY_KEY  # noqa: E402

GENERAL = "General\nComplete name : Pelicula.2010.1080p.BluRay.mkv\n\n"


def video(w=1920, h=1080, codec="HEVC", hdr_nits=None):
    s = f"Video\nFormat : {codec}\nWidth : {w} pixels\nHeight : {h} pixels\n"
    if hdr_nits:
        s += ("Bit depth : 10 bits\nTransfer characteristics : PQ\nColor primaries : BT.2020\n"
              f"Mastering display luminance : min: 0.0050 cd/m2, max: {hdr_nits} cd/m2\n")
    else:
        s += "Bit depth : 8 bits\nColor primaries : BT.709\nTransfer characteristics : BT.709\n"
    return s + "\n"


def audio(n, fmt, codec_id, ch, lang, default=False, title="", extra=""):
    s = (f"Audio #{n}\nFormat : {fmt}\nCodec ID : {codec_id}\nChannel(s) : {ch} channels\n"
         f"Language : {lang}\nDefault : {'Yes' if default else 'No'}\n{extra}")
    if title:
        s += f"Title : {title}\n"
    return s + "\n"


def srt(lang="English"):
    return f"Text\nFormat : UTF-8\nCodec ID : S_TEXT/UTF8\nLanguage : {lang}\nForced : No\n\n"


A_DTS_EN = audio(1, "DTS", "A_DTS", 6, "English", default=True)
A_AC3_ZH = audio(2, "AC-3", "A_AC3", 2, "Chinese")
A_AAC_COMMENT = audio(3, "AAC LC", "A_AAC-2", 2, "English", title="Commentary")
A_ATMOS = audio(1, "E-AC-3 JOC", "A_EAC3", 6, "English", default=True,
                extra="Commercial name : Dolby Digital Plus with Dolby Atmos\n")
A_AC3_51 = audio(1, "AC-3", "A_AC3", 6, "English", default=True)

# El caso del usuario: DTS 5.1 inglés (por defecto) · AC-3 2.0 chino · AAC 2.0 inglés «Commentary»
USER_CASE = GENERAL + video() + A_DTS_EN + A_AC3_ZH + A_AAC_COMMENT


def dx(text, display="s90c", bar="q930c"):
    return diagnose(parse_text(text), display, bar)


class UserDtsCaseTests(unittest.TestCase):
    def test_commentary_detection(self):
        self.assertTrue(is_commentary(AudioTrack(title="Commentary")))
        self.assertTrue(is_commentary(AudioTrack(title="Comentario del director")))
        self.assertFalse(is_commentary(AudioTrack(title="English 5.1")))

    def test_dts_case_is_mejorable_and_offers_51_conversion(self):
        for display, bar, codec in (("s90c", "q930c", "eac3"), ("s90c", "none", "eac3"),
                                    ("qn70f", "q600f", "eac3"), ("tu8000", "hts20r", "ac3")):
            d = dx(USER_CASE, display, bar)
            self.assertEqual(d.audio.level, Level.FIXABLE, (display, bar))
            self.assertEqual(d.audio.label, "Solucionable")
            self.assertIn("comentario", d.audio.headline)
            self.assertTrue(d.can_convert, (display, bar))
            self.assertEqual(d.convert_track.index, 1)                  # el DTS, no el comentario
            self.assertEqual(d.convert_codec, codec)
            self.assertIn("5.1", d.convert_reason)

    def test_commentary_track_is_not_the_main_language_pick(self):
        d = dx(USER_CASE)
        self.assertEqual(d.main_language, "en")
        self.assertNotIn("Cambiar a Audio #3", d.audio.headline)
        tags = {t.label: t.level_label for t in d.audio_tracks}
        self.assertEqual(tags["Audio #1"], "Bloqueado")
        self.assertEqual(tags["Audio #3"], "Aceptable")

    def test_stereo_main_track_loses_against_blocked_dts(self):
        # sin comentario: la pista 2.0 inglesa suena, pero hay un DTS 5.1 inglés bloqueado → Mejorable
        text = GENERAL + video() + A_DTS_EN + audio(2, "AAC LC", "A_AAC-2", 2, "English")
        d = dx(text)
        self.assertEqual(d.audio.level, Level.FIXABLE)
        self.assertTrue(d.can_convert)
        self.assertEqual(d.convert_track.index, 1)

    def test_dts_plays_on_dts_player(self):
        d = dx(USER_CASE, "mibox1", "q930c")
        self.assertEqual(d.audio.level, Level.OPTIMAL)
        self.assertFalse(d.can_convert)


class AudioLevelTests(unittest.TestCase):
    def test_gold_atmos_on_atmos_bar(self):
        d = dx(GENERAL + video() + A_ATMOS)
        self.assertEqual((d.audio.level, d.audio.label), (Level.MAX, "Máxima Calidad"))
        self.assertEqual(d.audio_tracks[0].level_label, "Máxima Calidad")

    def test_sage_51_without_atmos(self):
        d = dx(GENERAL + video() + A_AC3_51)
        self.assertEqual((d.audio.level, d.audio.label), (Level.OPTIMAL, "Óptimo"))

    def test_blocked(self):
        d = dx(GENERAL + video() + A_DTS_EN)
        self.assertEqual((d.audio.level, d.audio.label), (Level.BLOCKED, "Bloqueado"))

    def test_mapping_is_red_with_own_label(self):
        d = dx(GENERAL + video() + audio(1, "AAC LC", "A_AAC-2", 6, "English", default=True))
        self.assertEqual(d.audio.level, Level.SUBOPTIMAL)
        self.assertEqual(d.audio.label, "Mapeo Incorrecto")
        self.assertEqual(d.audio_tracks[0].level_label, "Mapeo Incorrecto")
        self.assertTrue(d.can_convert)

    def test_gold_atmos_on_tv_speakers_with_height(self):
        self.assertEqual(dx(GENERAL + video() + A_ATMOS, "s90c", "none").audio.level, Level.MAX)


class VideoLevelTests(unittest.TestCase):
    def test_gold_4k_hdr_on_hdr_tv(self):
        d = dx(GENERAL + video(3840, 2160, hdr_nits=1000) + A_AC3_51)
        self.assertEqual((d.tv.level, d.tv.label), (Level.MAX, "Máxima Calidad"))

    def test_1080p_acceptable_and_4k_sdr_optimal(self):
        self.assertEqual(dx(GENERAL + video() + A_AC3_51).tv.level, Level.ACCEPTABLE)      # 1080p en panel 4K
        self.assertEqual(dx(GENERAL + video(3840, 2160) + A_AC3_51).tv.level, Level.OPTIMAL)
        self.assertEqual(dx(GENERAL + video(3840, 2160) + A_AC3_51).tv.label, "Óptimo")

    def test_below_1080p(self):
        d = dx(GENERAL + video(1280, 720) + A_AC3_51, "s90c", "none")
        self.assertEqual((d.tv.level, d.tv.label), (Level.SUBOPTIMAL, "Subóptimo"))      # 720p en TV 4K
        d = dx(GENERAL + video(1280, 720) + A_AC3_51, "miray32", "none")
        self.assertEqual(d.tv.level, Level.ACCEPTABLE)                                   # panel HD de 32"

    def test_red_when_device_cannot_show_it(self):
        d = dx(GENERAL + video(3840, 2160, codec="AV1", hdr_nits=1000) + A_AC3_51, "tu8000", "q930c")
        self.assertEqual((d.tv.level, d.tv.label), (Level.BLOCKED, "Bloqueado"))

    def test_hd_panel_full_hd_sdr_is_gold(self):
        self.assertEqual(dx(GENERAL + video() + A_AC3_51, "miray32", "none").tv.level, Level.MAX)


class SubtitleLevelTests(unittest.TestCase):
    def test_optimo_with_english_srt(self):
        d = dx(GENERAL + video() + A_AC3_51 + srt("English"))
        self.assertEqual((d.subs.level, d.subs.label), (Level.OPTIMAL, "Óptimo"))
        self.assertEqual(d.text_tracks[0].level_label, "Óptimo")

    def test_missing_without_subs(self):
        d = dx(GENERAL + video() + A_AC3_51)
        self.assertEqual((d.subs.level, d.subs.label), (Level.MISSING, "Faltante"))
        self.assertIn("OpenSubtitles", " ".join(d.subs.details))

    def test_spanish_audio_needs_no_subs(self):
        es = A_AC3_51.replace("English", "Spanish")
        self.assertEqual(dx(GENERAL + video() + es).subs.label, "Óptimo")
        self.assertEqual(dx(GENERAL + video() + es + srt("Chinese")).subs.label, "Óptimo")
        lat = A_AC3_51.replace("English", "Spanish (Latin America)")
        self.assertEqual(dx(GENERAL + video() + lat).subs.level, Level.OPTIMAL)


class EasterEggTests(unittest.TestCase):
    def test_1080p_on_4k_panel_is_weakest_link(self):
        d = dx(GENERAL + video() + A_AC3_51 + srt())              # 1080p SDR (Aceptable) · AC-3 5.1 · SRT
        self.assertFalse(d.perfect)
        self.assertFalse(d.golden)
        self.assertEqual((d.overall, d.overall_text), (Level.ACCEPTABLE, "Aceptable"))

    def test_optimal_without_max_is_optimal(self):
        d = dx(GENERAL + video(3840, 2160) + A_AC3_51 + srt())    # 4K SDR (Óptimo) · 5.1 (Óptimo) · SRT
        self.assertTrue(d.perfect)
        self.assertFalse(d.golden)
        self.assertEqual((d.overall, d.overall_text), (Level.OPTIMAL, "Óptimo"))

    def test_golden_egg(self):
        d = dx(GENERAL + video(3840, 2160, hdr_nits=1000) + A_ATMOS + srt())
        self.assertTrue(d.perfect and d.golden)
        self.assertEqual((d.overall, d.overall_text), (Level.MAX, "Máxima Calidad"))

    def test_no_egg_if_any_field_is_mejorable(self):
        d = dx(GENERAL + video(3840, 2160, hdr_nits=1000) + A_ATMOS)   # sin subtítulos → Faltante
        self.assertFalse(d.perfect)
        self.assertFalse(d.golden)
        self.assertEqual((d.overall, d.overall_text), (Level.MISSING, "Faltante"))

    def test_worst_ignores_gold(self):
        self.assertEqual(worst(Level.MAX, Level.OPTIMAL), Level.OPTIMAL)
        self.assertEqual(worst(Level.MAX, Level.BLOCKED), Level.BLOCKED)
        self.assertEqual(worst(Level.MAX, Level.GREY), Level.MAX)


class NewDeviceTests(unittest.TestCase):
    def test_devices_are_registered(self):
        self.assertIn("qn70f", DISPLAY_BY_KEY)
        self.assertIn("q600f", AUDIO_BY_KEY)
        self.assertEqual(AUDIO_BY_KEY["q600f"].layout, "3.1.2")

    def test_qn70f_video(self):
        dv5 = GENERAL + ("Video\nFormat : HEVC\nWidth : 3 840 pixels\nHeight : 2 160 pixels\nBit depth : 10 bits\n"
                         "HDR format : Dolby Vision, Version 1.0, dvhe.05.06, BL+RPU\n\n") + A_AC3_51
        self.assertEqual(dx(dv5, "qn70f").tv.level, Level.BLOCKED)               # sin Dolby Vision
        self.assertEqual(dx(GENERAL + video(3840, 2160, "AV1", 1000) + A_AC3_51, "qn70f").tv.level, Level.MAX)
        bright = dx(GENERAL + video(3840, 2160, hdr_nits=4000) + A_AC3_51, "qn70f")
        self.assertEqual(bright.tv.level, Level.ACCEPTABLE)                               # ~450 nits: tone-mapping
        self.assertIn("450", " ".join(bright.tv.details))

    def test_qn70f_audio(self):
        self.assertEqual(dx(GENERAL + video() + A_DTS_EN, "qn70f", "q600f").audio.level, Level.BLOCKED)
        self.assertEqual(dx(GENERAL + video() + A_ATMOS, "qn70f", "q600f").audio.level, Level.MAX)
        self.assertEqual(dx(GENERAL + video() + A_ATMOS, "qn70f", "none").audio.level, Level.ACCEPTABLE)  # 2.0

    def test_q600f_dts_without_dtsx(self):
        dtsx = audio(1, "DTS XLL X", "A_DTS", 8, "English", default=True,
                     extra="Commercial name : DTS-HD Master Audio + DTS:X\n")
        d = dx(GENERAL + video() + dtsx, "tvbox3", "q600f")
        self.assertTrue(d.audio.level in (Level.OPTIMAL, Level.FIXABLE))                  # suena, sin máximo
        self.assertEqual(dx(GENERAL + video() + dtsx, "tvbox3", "q600c").audio.level, Level.MAX)


if __name__ == "__main__":
    unittest.main()
