"""Normalización de códecs: convierte las muchas formas en que MediaInfo,
ffprobe o un NFO nombran un formato en un identificador único."""
from __future__ import annotations

import re
from typing import Optional


def norm_video_codec(*parts: str) -> str:
    s = " ".join(p for p in parts if p).lower()
    if not s:
        return ""
    if re.search(r"\bav1\b|av01|v_av1", s):
        return "AV1"
    if re.search(r"hevc|h\.?265|x265|hvc1|hev1|dvhe|dvh1|mpegh", s):
        return "HEVC"
    if re.search(r"\bavc\b|h\.?264|x264|avc1|v_mpeg4/iso/avc|dvav|dva1", s):
        return "AVC"
    if re.search(r"\bvp9\b|v_vp9", s):
        return "VP9"
    if re.search(r"\bvp8\b", s):
        return "VP8"
    if re.search(r"vc-?1|wvc1", s):
        return "VC1"
    if re.search(r"mpeg-?2|mpeg video|mpeg2video|v_mpeg2", s):
        return "MPEG2"
    if re.search(r"mpeg-?4 visual|xvid|divx|mpeg4", s):
        return "MPEG4"
    return parts[0].upper() if parts and parts[0] else "?"


VIDEO_LABELS = {
    "HEVC": "HEVC (H.265)",
    "AV1": "AV1",
    "AVC": "AVC (H.264)",
    "VP9": "VP9",
    "VP8": "VP8",
    "VC1": "VC-1",
    "MPEG2": "MPEG-2",
    "MPEG4": "MPEG-4 Visual (XviD/DivX)",
}


def norm_audio_codec(*parts: str) -> tuple[str, bool]:
    """Devuelve (codec, atmos)."""
    s = " ".join(p for p in parts if p).lower()
    if not s:
        return "", False
    atmos = "atmos" in s or bool(re.search(r"\bjoc\b|joint object|16-ch", s))

    if re.search(r"truehd|mlp fba|a_truehd|\bmlp\b", s):
        return "TRUEHD", atmos
    if "dts" in s:
        if re.search(r"dts[:\- ]?x\b|xll x|dts-hd ma \+ dts:x|imax enhanced", s):
            return "DTSX", False
        if re.search(r"\bxll\b|master audio|dts-hd ma|dts-hd\.ma|dtshd-?ma|\bma\b", s):
            return "DTSHD_MA", False
        if re.search(r"\bxbr\b|high resolution|dts-hd hra|\bhra\b", s):
            return "DTSHD_HRA", False
        if re.search(r"express|\blbr\b", s):
            return "DTS_EXPRESS", False
        return "DTS", False
    if re.search(r"e-?ac-?3|eac3|ec-3|a_eac3|digital plus|\bddp|dd\+", s):
        return "EAC3", atmos
    if re.search(r"\bac-?3\b|a_ac3|dolby digital|\bdd\b|\bdd5|\bdd2", s):
        return "AC3", False
    if re.search(r"\baac\b|a_aac|mp4a|he-aac|aac lc", s):
        return "AAC", False
    if re.search(r"opus", s):
        return "OPUS", False
    if re.search(r"flac", s):
        return "FLAC", False
    if re.search(r"\bpcm\b|lpcm|a_pcm|pcm_", s):
        return "PCM", False
    if re.search(r"vorbis", s):
        return "VORBIS", False
    if re.search(r"mp3|mpeg audio|layer 3|a_mpeg/l3", s):
        return "MP3", False
    if re.search(r"\bmp2\b|layer 2", s):
        return "MP2", False
    return (parts[0].upper() if parts and parts[0] else "?"), atmos


AUDIO_LABELS = {
    "EAC3": "E-AC-3 (Dolby Digital Plus)",
    "AC3": "AC-3 (Dolby Digital)",
    "TRUEHD": "Dolby TrueHD",
    "DTS": "DTS",
    "DTSHD_MA": "DTS-HD Master Audio",
    "DTSHD_HRA": "DTS-HD High Resolution",
    "DTSX": "DTS:X",
    "DTS_EXPRESS": "DTS Express",
    "AAC": "AAC",
    "OPUS": "Opus",
    "FLAC": "FLAC",
    "PCM": "PCM (sin comprimir)",
    "VORBIS": "Vorbis",
    "MP3": "MP3",
    "MP2": "MP2",
}


def audio_label(codec: str, atmos: bool = False) -> str:
    base = AUDIO_LABELS.get(codec, codec or "?")
    return f"{base} + Dolby Atmos" if atmos else base


def norm_sub_codec(*parts: str) -> str:
    s = " ".join(p for p in parts if p).lower()
    if not s:
        return ""
    if re.search(r"pgs|hdmv|sup\b", s):
        return "PGS"
    if re.search(r"vobsub|dvd_subtitle|dvdsub|s_vobsub|\bidx\b", s):
        return "VOBSUB"
    if re.search(r"dvb", s):
        return "DVB"
    if re.search(r"webvtt|wvtt", s):
        return "WEBVTT"
    if re.search(r"\bass\b|s_text/ass|advanced substation", s):
        return "ASS"
    if re.search(r"\bssa\b|s_text/ssa|substation alpha", s):
        return "SSA"
    if re.search(r"tx3g|mov_text|timed text", s):
        return "TX3G"
    if re.search(r"utf-?8|subrip|\bsrt\b|s_text/utf8|plain text|text/ascii", s):
        return "SRT"
    return parts[0].upper() if parts and parts[0] else "?"


SUB_LABELS = {
    "SRT": "UTF-8 / SRT (texto)",
    "ASS": "ASS (texto con estilos)",
    "SSA": "SSA (texto con estilos)",
    "WEBVTT": "WebVTT (texto)",
    "TX3G": "Timed Text MP4 (texto)",
    "PGS": "PGS (imagen Blu-ray)",
    "VOBSUB": "VobSub (imagen DVD)",
    "DVB": "DVB (imagen TV)",
}


# --------------------------------------------------------------------------- #
#  Dolby Vision / HDR a partir del texto "HDR format"
# --------------------------------------------------------------------------- #
def parse_hdr_format(hdr: str) -> dict:
    """Extrae perfil DV, compatibilidad y flags HDR10/HDR10+ de cadenas como:
    'Dolby Vision, Version 1.0, dvhe.08.06, BL+RPU, HDR10 compatible / SMPTE ST 2086, HDR10 compatible'
    'Dolby Vision, Version 1.0, Profile 8.1, dvhe.08.06, BL+RPU, HDR10+ Profile A compatible'
    'SMPTE ST 2094 App 4, Version 1, HDR10+ Profile B compatible'
    """
    out: dict = {"dv_profile": None, "dv_compat": "", "dv_layers": "",
                 "hdr10": False, "hdr10plus": False, "hlg": False}
    s = (hdr or "").lower()
    if not s:
        return out

    m = re.search(r"dv(?:he|h1|av|a1|01|ay)\.(\d{1,2})\.(\d{1,2})", s)
    if m:
        out["dv_profile"] = int(m.group(1))
    m2 = re.search(r"profile\s*(\d{1,2})(?:\.(\d))?", s)
    if "dolby vision" in s and m2 and out["dv_profile"] is None:
        out["dv_profile"] = int(m2.group(1))
    compat_digit: Optional[str] = None
    m3 = re.search(r"profile\s*(\d{1,2})\.(\d)", s)
    if m3:
        compat_digit = m3.group(2)
    if "dolby vision" in s and out["dv_profile"] is None:
        out["dv_profile"] = -1  # DV presente pero perfil desconocido

    lm = re.search(r"\b(bl\+el\+rpu|bl\+rpu|el\+rpu|rpu)\b", s)
    if lm:
        out["dv_layers"] = lm.group(1).upper()

    if "hdr10 compatible" in s or "hdr10+ profile" in s:
        out["dv_compat"] = "hdr10"
    elif "sdr compatible" in s:
        out["dv_compat"] = "sdr"
    elif "hlg compatible" in s:
        out["dv_compat"] = "hlg"
    elif compat_digit is not None:
        out["dv_compat"] = {"1": "hdr10", "6": "hdr10", "2": "sdr", "4": "hlg", "0": "none"}.get(compat_digit, "")

    if "2094" in s or "hdr10+" in s or "hdr10 plus" in s:
        out["hdr10plus"] = True
    if "2086" in s or "hdr10" in s:
        out["hdr10"] = True
    if "hlg" in s or "b67" in s:
        out["hlg"] = True
    return out


def norm_transfer(value: str) -> str:
    v = (value or "").lower()
    if "pq" in v or "2084" in v:
        return "PQ"
    if "hlg" in v or "b67" in v:
        return "HLG"
    if "709" in v or "601" in v or "bt1886" in v or "gamma" in v:
        return "BT.709"
    return value or ""


def norm_primaries(value: str) -> str:
    v = (value or "").lower()
    if "2020" in v:
        return "BT.2020"
    if "p3" in v:
        return "DCI-P3"
    if "709" in v:
        return "BT.709"
    return value or ""
