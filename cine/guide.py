"""guide.py — «Etiquetas recomendadas» para buscar releases según el equipo elegido.

No hay reglas duplicadas: cada etiqueta es un MediaInfo mínimo que se pasa por el mismo motor de
diagnóstico (analyzer.diagnose). Así la guía nunca contradice al veredicto real.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from .analyzer import Level, diagnose, parse_text

_GENERAL = "General\nComplete name : Guia.2024.2160p.WEB-DL.mkv\nFormat : Matroska\n\n"
_V_HDR10 = ("Video\nFormat : HEVC\nWidth : 3 840 pixels\nHeight : 2 160 pixels\nBit depth : 10 bits\n"
            "Color primaries : BT.2020\nTransfer characteristics : PQ\n"
            "Mastering display luminance : min: 0.0050 cd/m2, max: 1000 cd/m2\n")
_A_DDP = ("Audio\nFormat : E-AC-3\nCodec ID : A_EAC3\nChannel(s) : 6 channels\nLanguage : Spanish (Latin America)\n"
          "Default : Yes\n")
# Para evaluar subtítulos el audio va en inglés: con audio en español no hacen falta (siempre «Óptimo»).
_A_DDP_EN = _A_DDP.replace("Spanish (Latin America)", "English")
_T_SRT = "Text\nFormat : UTF-8\nCodec ID : S_TEXT/UTF8\nLanguage : Spanish (Latin America)\nForced : No\n"


def _video(extra_lines: str, base: str = _V_HDR10) -> str:
    return base + extra_lines


@dataclass(frozen=True)
class TagCase:
    tag: str            # lo que se escribe en el buscador / aparece en el nombre del release
    meaning: str        # qué es, en lenguaje normal
    part: str           # video | audio | subs
    mediainfo: str      # bloque de la pista a evaluar


CASES: tuple[TagCase, ...] = (
    TagCase("2160p HDR10 HEVC", "4K con HDR estándar", "video", _V_HDR10),
    TagCase("HDR10+", "HDR con metadatos dinámicos (Samsung)", "video",
            _video("HDR format : SMPTE ST 2094 App 4, Version 1, HDR10+ Profile B compatible\n")),
    TagCase("DV P8 · HDR10 compatible", "Dolby Vision híbrido con capa HDR10", "video",
            _video("HDR format : Dolby Vision, Version 1.0, Profile 8.1, dvhe.08.06, BL+RPU, HDR10 compatible\n")),
    TagCase("DV P7 (Blu-ray)", "Dolby Vision de disco con capa HDR10", "video",
            _video("HDR format : Dolby Vision, Version 1.0, Profile 7.6, dvhe.07.06, BL+EL+RPU, HDR10 compatible\n")),
    TagCase("DV P5 (sin HDR10)", "Dolby Vision «puro» de streaming", "video",
            "Video\nFormat : HEVC\nWidth : 3 840 pixels\nHeight : 2 160 pixels\nBit depth : 10 bits\n"
            "HDR format : Dolby Vision, Version 1.0, Profile 5, dvhe.05.06, BL+RPU\n"),
    TagCase("AV1 2160p HDR", "Códec moderno muy eficiente", "video",
            _V_HDR10.replace("Format : HEVC", "Format : AV1")),
    TagCase("1080p x264 SDR", "Full HD clásico, sin HDR", "video",
            "Video\nFormat : AVC\nWidth : 1 920 pixels\nHeight : 1 080 pixels\nBit depth : 8 bits\n"
            "Color primaries : BT.709\nTransfer characteristics : BT.709\n"),
    TagCase("DDP5.1 Atmos", "E-AC-3 con Atmos (JOC)", "audio",
            "Audio\nFormat : E-AC-3 JOC\nCommercial name : Dolby Digital Plus with Dolby Atmos\nCodec ID : A_EAC3\n"
            "Channel(s) : 6 channels\nLanguage : Spanish (Latin America)\nDefault : Yes\n"),
    TagCase("DDP5.1", "E-AC-3 5.1 (Dolby Digital Plus)", "audio", _A_DDP),
    TagCase("DD5.1 / AC3", "Dolby Digital 5.1 clásico", "audio",
            _A_DDP.replace("E-AC-3", "AC-3").replace("A_EAC3", "A_AC3")),
    TagCase("TrueHD Atmos", "Sin pérdida de Blu-ray, con Atmos", "audio",
            "Audio\nFormat : MLP FBA 16-ch\nCommercial name : Dolby TrueHD with Dolby Atmos\nCodec ID : A_TRUEHD\n"
            "Channel(s) : 8 channels\nLanguage : Spanish (Latin America)\nDefault : Yes\n"),
    TagCase("DTS-HD MA", "DTS sin pérdida de Blu-ray", "audio",
            "Audio\nFormat : DTS XLL\nCommercial name : DTS-HD Master Audio\nCodec ID : A_DTS\n"
            "Channel(s) : 6 channels\nLanguage : Spanish (Latin America)\nDefault : Yes\n"),
    TagCase("AAC 5.1", "Audio comprimido multicanal", "audio",
            "Audio\nFormat : AAC LC\nCodec ID : A_AAC-2\nChannel(s) : 6 channels\n"
            "Language : Spanish (Latin America)\nDefault : Yes\n"),
    TagCase("AAC 2.0", "Estéreo comprimido", "audio",
            "Audio\nFormat : AAC LC\nCodec ID : A_AAC-2\nChannel(s) : 2 channels\n"
            "Language : Spanish (Latin America)\nDefault : Yes\n"),
    TagCase("SRT (subtítulo de texto)", "Texto UTF-8: nítido y universal", "subs", _T_SRT),
    TagCase("PGS (subtítulo de imagen)", "Subtítulos de Blu-ray en imagen", "subs",
            "Text\nFormat : PGS\nCodec ID : S_HDMV/PGS\nLanguage : Spanish (Latin America)\nForced : No\n"),
)


@dataclass(frozen=True)
class TagAdvice:
    tag: str
    meaning: str
    part: str
    level: Level
    why: str


@lru_cache(maxsize=64)
def recommended_tags(display_key: str, audio_key: str) -> tuple[TagAdvice, ...]:
    out: list[TagAdvice] = []
    for c in CASES:
        video = c.mediainfo if c.part == "video" else _V_HDR10
        audio = c.mediainfo if c.part == "audio" else _A_DDP_EN if c.part == "subs" else _A_DDP
        subs = c.mediainfo if c.part == "subs" else _T_SRT
        rep = parse_text(f"{_GENERAL}{video}\n{audio}\n{subs}")
        d = diagnose(rep, display_key, audio_key)
        v = {"video": d.tv, "audio": d.audio, "subs": d.subs}[c.part]
        out.append(TagAdvice(c.tag, c.meaning, c.part, v.level, v.headline))
    return tuple(out)


# Columnas de la Guía. La clave es el nivel cuyo color lleva la pastilla de la columna.
SEEK, NUANCED, AVOID = Level.OPTIMAL, Level.FIXABLE, Level.BLOCKED


def column_of(level: Level) -> Level:
    """Busca (Máxima Calidad, Óptimo) · Sirve con matices (Aceptable, Solucionable) · Evita (el resto)."""
    if level in (Level.MAX, Level.OPTIMAL):
        return SEEK
    if level in (Level.ACCEPTABLE, Level.FIXABLE, Level.GREY):
        return NUANCED
    return AVOID


def grouped(display_key: str, audio_key: str) -> dict[Level, list[TagAdvice]]:
    """Etiquetas por columna; dentro de cada una, de mejor a peor nivel."""
    groups: dict[Level, list[TagAdvice]] = {SEEK: [], NUANCED: [], AVOID: []}
    for a in sorted(recommended_tags(display_key, audio_key), key=lambda a: a.level or 99):
        groups[column_of(a.level)].append(a)
    return groups
