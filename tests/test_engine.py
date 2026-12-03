"""Pruebas del parser MediaInfo/NFO, el motor de reglas y el comando FFmpeg.
Ejecutar:  python -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cine.analyzer import Level, diagnose, parse_text  # noqa: E402
from cine.media_engine import build_ffmpeg_args, parse_progress_line  # noqa: E402
from cine.models import classify_language  # noqa: E402

REMUX_DV8_TRUEHD_PLUS_DDP = """General
Unique ID                                : 1234
Complete name                            : D:\\Peliculas\\Dune.Part.Two.2024.2160p.UHD.BluRay.REMUX.DV.HDR10.HEVC.TrueHD.Atmos.7.1-GRP.mkv
Format                                   : Matroska
File size                                : 72.4 GiB
Duration                                 : 2 h 46 min
Overall bit rate                         : 62.3 Mb/s

Video
ID                                       : 1
Format                                   : HEVC
Format/Info                              : High Efficiency Video Coding
Format profile                           : Main 10@L5.1@High
HDR format                               : Dolby Vision, Version 1.0, Profile 8.1, dvhe.08.06, BL+RPU, HDR10 compatible / SMPTE ST 2086, HDR10 compatible
Codec ID                                 : V_MPEGH/ISO/HEVC
Width                                    : 3 840 pixels
Height                                   : 1 600 pixels
Display aspect ratio                     : 2.40:1
Bit depth                                : 10 bits
Color primaries                          : BT.2020
Transfer characteristics                 : PQ
Mastering display luminance              : min: 0.0001 cd/m2, max: 1000 cd/m2
Maximum Content Light Level              : 803 cd/m2
Maximum Frame-Average Light Level        : 245 cd/m2

Audio #1
ID                                       : 2
Format                                   : MLP FBA 16-ch
Format/Info                              : Meridian Lossless Packing FBA with 16-channel presentation
Commercial name                          : Dolby TrueHD with Dolby Atmos
Codec ID                                 : A_TRUEHD
Channel(s)                               : 8 channels
Title                                    : TrueHD Atmos 7.1
Language                                 : English
Default                                  : Yes
Forced                                   : No

Audio #2
ID                                       : 3
Format                                   : E-AC-3
Commercial name                          : Dolby Digital Plus
Codec ID                                 : A_EAC3
Bit rate                                 : 768 kb/s
Channel(s)                               : 6 channels
Title                                    : DD+ 5.1
Language                                 : English
Default                                  : No
Forced                                   : No

Audio #3
ID                                       : 4
Format                                   : AC-3
Commercial name                          : Dolby Digital
Codec ID                                 : A_AC3
Channel(s)                               : 6 channels
Title                                    : Latino
Language                                 : Spanish
Default                                  : No

Text #1
ID                                       : 5
Format                                   : PGS
Codec ID                                 : S_HDMV/PGS
Language                                 : English
Default                                  : No
Forced                                   : No

Text #2
ID                                       : 6
Format                                   : UTF-8
Codec ID                                 : S_TEXT/UTF8
Codec ID/Info                            : UTF-8 Plain Text
Title                                    : Latino
Language                                 : Spanish (Latin America)
Default                                  : No
Forced                                   : No

Text #3
ID                                       : 7
Format                                   : UTF-8
Codec ID                                 : S_TEXT/UTF8
Title                                    : Forced
Language                                 : Spanish (Latin America)
Default                                  : No
Forced                                   : Yes

Menu
00:00:00.000                             : en:Chapter 01
"""

WEB_DV5 = """General
Complete name                            : Show.S01E01.2160p.WEB-DL.DDP5.1.Atmos.DV.H.265-GRP.mkv
Format                                   : Matroska

Video
Format                                   : HEVC
HDR format                               : Dolby Vision, Version 1.0, dvhe.05.06, BL+RPU
Codec ID                                 : V_MPEGH/ISO/HEVC
Width                                    : 3 840 pixels
Height                                   : 2 160 pixels
Display aspect ratio                     : 16:9
Bit depth                                : 10 bits

Audio
Format                                   : E-AC-3 JOC
Commercial name                          : Dolby Digital Plus with Dolby Atmos
Codec ID                                 : A_EAC3
Channel(s)                               : 6 channels
Language                                 : English
Default                                  : Yes

Text #1
Format                                   : UTF-8
Codec ID                                 : S_TEXT/UTF8
Language                                 : English
Forced                                   : No
"""

TRUEHD_ONLY_TRUNCATED = """General
Complete name                            : Movie.2019.1080p.BluRay.REMUX.AVC.DTS-HD.MA.5.1-GRP.mkv

Video
Format                                   : AVC
Width                                    : 1 920 pixels
Height                                   : 1 080 pixels
Display aspect ratio                     : 16:9
Bit depth                                : 8 bits
Color primaries                          : BT.709

Audio #1
Format                                   : DTS XLL
Commercial name                          : DTS-HD Master Audio
Codec ID                                 : A_DTS
Channel(s)                               : 6 channels
Language                                 : English
Default                                  : Yes

Audio #2
Format                                   : DTS
"""

NFO_TEXT = """
                 Release Name : The.Movie.2023.2160p.WEB-DL.DDP5.1.Atmos.HDR10.H.265-GRP
VIDEO......: HEVC 10bit HDR10 3840x2160
AUDIO......: English DD+ 5.1 Atmos / Spanish Latino AC3 5.1
SUBTITLES..: English SRT, Spanish Latino SRT
"""


class ParserTests(unittest.TestCase):
    def test_remux_fields(self):
        r = parse_text(REMUX_DV8_TRUEHD_PLUS_DDP)
        self.assertEqual(r.name, "Dune.Part.Two.2024.2160p.UHD.BluRay.REMUX.DV.HDR10.HEVC.TrueHD.Atmos.7.1-GRP.mkv")
        self.assertEqual(r.release_type, "REMUX")
        v = r.video
        self.assertEqual((v.codec, v.width, v.height, v.dar), ("HEVC", 3840, 1600, "2.40:1"))
        self.assertEqual((v.dv_profile, v.dv_compat), (8, "hdr10"))
        self.assertEqual(v.mastering_max_nits, 1000)
        self.assertEqual([a.codec for a in r.audios], ["TRUEHD", "EAC3", "AC3"])
        self.assertTrue(r.audios[0].atmos)
        self.assertEqual(r.audios[2].language, "es-419")
        self.assertEqual([t.codec for t in r.texts], ["PGS", "SRT", "SRT"])
        self.assertTrue(r.texts[2].forced)
        self.assertFalse(r.truncated)

    def test_truncated(self):
        r = parse_text(TRUEHD_ONLY_TRUNCATED)
        self.assertTrue(r.truncated)
        self.assertEqual([a.codec for a in r.audios], ["DTSHD_MA", "DTS"])

    def test_paste_without_headers(self):
        r = parse_text("Width : 3 840 pixels\nHeight : 2 160 pixels\nFormat : HEVC\n\nAudio #1\nFormat : AC-3\n"
                       "Channel(s) : 6 channels\nLanguage : English\n")
        self.assertEqual(r.video.width, 3840)
        self.assertEqual(r.audios[0].codec, "AC3")

    def test_languages(self):
        self.assertEqual(classify_language("Spanish (Latin America)"), "es-419")
        self.assertEqual(classify_language("spa", "Castellano"), "es-ES")
        self.assertEqual(classify_language("Spanish"), "es")
        self.assertEqual(classify_language("eng"), "en")

    def test_nfo_heuristic(self):
        r = parse_text(NFO_TEXT)
        self.assertTrue(r.heuristic)
        self.assertEqual((r.video.codec, r.video.width), ("HEVC", 3840))
        self.assertEqual([(a.codec, a.atmos, a.language) for a in r.audios],
                         [("EAC3", True, "en"), ("AC3", False, "es-419")])


def _custom(video: str, audio: str) -> str:
    return "General\nComplete name : X.2024.2160p.WEB-DL.mkv\n\n" + video + "\n" + audio


V_4K_HDR10_HEVC = ("Video\nFormat : HEVC\nWidth : 3 840 pixels\nHeight : 2 160 pixels\nBit depth : 10 bits\n"
                   "Transfer characteristics : PQ\nColor primaries : BT.2020\n"
                   "Mastering display luminance : min: 0.0050 cd/m2, max: 4000 cd/m2\n")
V_AV1 = V_4K_HDR10_HEVC.replace("Format : HEVC", "Format : AV1")
A_EAC3_ATMOS = ("Audio\nFormat : E-AC-3 JOC\nCommercial name : Dolby Digital Plus with Dolby Atmos\n"
                "Codec ID : A_EAC3\nChannel(s) : 6 channels\nLanguage : English\nDefault : Yes\n")
A_AC3 = "Audio\nFormat : AC-3\nCodec ID : A_AC3\nChannel(s) : 6 channels\nLanguage : English\nDefault : Yes\n"
T_SRT = "\nText\nFormat : UTF-8\nCodec ID : S_TEXT/UTF8\nLanguage : Spanish (Latin America)\nForced : No\n"


class CrossTests(unittest.TestCase):
    """Cruce Selector A (pantalla/reproductor) × Selector B (sistema de audio)."""

    def test_s90c_q930c_truehd_with_ddp_backup(self):
        d = diagnose(parse_text(REMUX_DV8_TRUEHD_PLUS_DDP), "s90c", "q930c")
        self.assertEqual(d.tv.level, Level.MAX)                  # 4K + capa HDR10 en OLED con HDR
        self.assertIn("DV+HDR10", d.tv.headline)
        self.assertEqual(d.audio.level, Level.FIXABLE)            # E-AC-3 5.1: pierde el Atmos del TrueHD bloqueado
        self.assertIn("YA INCLUYE Audio #2", d.audio.action)
        self.assertFalse(d.can_convert)
        self.assertEqual(d.subs.level, Level.OPTIMAL)
        self.assertIn("Text #2", d.subs.headline)

    def test_tvbox3_q930c_truehd_atmos_is_max(self):
        d = diagnose(parse_text(REMUX_DV8_TRUEHD_PLUS_DDP), "tvbox3", "q930c")
        self.assertEqual(d.audio.level, Level.MAX)
        self.assertIn("Audio #1", d.audio.headline)
        self.assertIn("9.1.4", " ".join(d.audio.details))

    def test_tvbox2_prefers_intact_ddp_over_transcoded_truehd(self):
        d = diagnose(parse_text(REMUX_DV8_TRUEHD_PLUS_DDP), "tvbox2", "q930c")
        self.assertIn("Audio #2", d.audio.headline)

    def test_eac3_atmos_on_s90c_q930c_is_perfect(self):
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_EAC3_ATMOS) + T_SRT), "s90c", "q930c")
        self.assertTrue(d.perfect)
        self.assertTrue(d.golden)

    def test_q600c_atmos_gold_and_51_sage(self):
        self.assertEqual(diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_EAC3_ATMOS)), "s90c", "q600c").audio.level,
                         Level.MAX)
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_AC3)), "s90c", "q600c")
        self.assertEqual(d.audio.level, Level.OPTIMAL)
        self.assertIn("canal central", " ".join(d.audio.details))

    def test_sony_rules(self):
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_AC3)), "s90c", "hts20r")
        self.assertEqual(d.audio.level, Level.MAX)               # AC-3 5.1 = máximo de un 5.1 sin Atmos
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_EAC3_ATMOS)), "s90c", "hts20r")
        self.assertEqual(d.audio.level, Level.OPTIMAL)               # suena en 5.1 si el TV convierte a AC-3
        self.assertIn("Automático", " ".join(d.audio.details))
        self.assertTrue(d.can_convert)
        self.assertEqual((d.convert_codec, d.convert_bitrate), ("ac3", "640k"))
        d = diagnose(parse_text(TRUEHD_ONLY_TRUNCATED), "s90c", "hts20r")
        self.assertEqual(d.audio.level, Level.BLOCKED)
        self.assertEqual(d.convert_codec, "ac3")

    def test_dts_only_on_samsung_q930c_converts_to_eac3(self):
        d = diagnose(parse_text(TRUEHD_ONLY_TRUNCATED), "s90c", "q930c")
        self.assertEqual(d.audio.level, Level.BLOCKED)
        self.assertTrue(d.can_convert)
        self.assertEqual((d.convert_codec, d.convert_bitrate), ("eac3", "768k"))

    def test_no_soundbar_downmix(self):
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_AC3)), "tu8000", "none")
        self.assertEqual(d.audio.level, Level.ACCEPTABLE)               # 5.1 mezclado a estéreo
        self.assertIn("downmix", " ".join(d.audio.details))

    def test_av1_terracotta_on_old_devices(self):
        for dev in ("tu8000", "mibox1", "ccgtv"):
            self.assertEqual(diagnose(parse_text(_custom(V_AV1, A_AC3)), dev, "q930c").tv.level, Level.BLOCKED)
        self.assertEqual(diagnose(parse_text(_custom(V_AV1, A_AC3)), "s90c", "q930c").tv.level, Level.MAX)

    def test_crystal_bright_hdr_acceptable_not_gold(self):
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_AC3)), "tu8000", "q930c")
        self.assertEqual(d.tv.level, Level.ACCEPTABLE)               # se ve, pero el panel recorta los 4000 nits
        self.assertIn("tone-mapping", " ".join(d.tv.details))

    def test_miray_4k_hdr_mustard(self):
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, A_AC3)), "miray32", "none")
        self.assertEqual(d.tv.level, Level.SUBOPTIMAL)                  # HDR en un panel sin HDR
        self.assertIn("reescalará", " ".join(d.tv.details))

    def test_dv5_red_on_samsung_ok_on_dv_player(self):
        self.assertEqual(diagnose(parse_text(WEB_DV5), "s90c", "q930c").tv.level, Level.BLOCKED)
        self.assertEqual(diagnose(parse_text(WEB_DV5), "ccgtv", "q930c").tv.level, Level.MAX)

    def test_mibox1_remux_bitrate_terracotta(self):
        d = diagnose(parse_text(REMUX_DV8_TRUEHD_PLUS_DDP), "mibox1", "q930c")
        self.assertEqual(d.tv.level, Level.BLOCKED)

    def test_aac_multichannel_samsung_mapping(self):
        d = diagnose(parse_text(_custom(V_4K_HDR10_HEVC, "Audio\nFormat : AAC LC\nChannel(s) : 6 channels\n"
                                        "Language : English\nCodec ID : A_AAC-2\n")), "s90c", "q930c")
        self.assertEqual(d.audio.level, Level.SUBOPTIMAL)
        self.assertEqual(d.audio.label, "Mapeo Incorrecto")
        self.assertIn("mapeo", " ".join(d.audio.details).lower())
        self.assertTrue(d.can_convert)

    def test_every_combination_runs(self):
        from cine.profiles import AUDIO_SYSTEMS, DISPLAYS
        for sample in (REMUX_DV8_TRUEHD_PLUS_DDP, WEB_DV5, TRUEHD_ONLY_TRUNCATED, NFO_TEXT):
            rep = parse_text(sample)
            for dsp in DISPLAYS:
                for bar in AUDIO_SYSTEMS:
                    d = diagnose(rep, dsp.key, bar.key)
                    self.assertTrue(d.tv.headline and d.audio.headline and d.subs.headline)


class EngineTests(unittest.TestCase):
    def test_ffmpeg_args_eac3_and_ac3(self):
        rep = parse_text(TRUEHD_ONLY_TRUNCATED)
        rep.source, rep.path = "file", os.path.join("D:\\", "x.mkv")
        rep.audios[0].stream_index = 1
        s = " ".join(build_ffmpeg_args(rep, rep.audios[0], Path("D:/o.mkv"), "eac3", "768k"))
        self.assertIn("-map 0:1", s)
        self.assertIn("-c:a:0 eac3 -b:a:0 768k -ac:a:0 6", s)
        s = " ".join(build_ffmpeg_args(rep, rep.audios[0], Path("D:/o.mkv"), "ac3", "640k"))
        self.assertIn("-c:a:0 ac3 -b:a:0 640k -ac:a:0 6", s)

    def test_progress(self):
        self.assertAlmostEqual(parse_progress_line("out_time_us=30000000", 60), 50.0)
        self.assertIsNone(parse_progress_line("speed=2.1x", 60))


if __name__ == "__main__":
    unittest.main()
