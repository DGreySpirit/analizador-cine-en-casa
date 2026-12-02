"""Perfiles de equipos: pantallas/reproductores (Selector A) y sistemas de audio (Selector B).

Todo es declarativo (dataclasses congeladas): el motor de `analyzer.py` solo lee estas
capacidades, así que agregar un equipo nuevo es agregar una entrada aquí.

Vocabulario de audio (ver cine/codecs.py): EAC3, AC3, TRUEHD, DTS, DTSHD_MA, DTSHD_HRA,
DTSX, DTS_EXPRESS, AAC, OPUS, FLAC, PCM, MP3, MP2, VORBIS. El Atmos va como flag aparte.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Pass(str, Enum):
    """Qué hace la fuente (TV / reproductor) con un códec al enviarlo al sistema de audio."""
    PASS = "pass"       # llega intacto (bitstream)
    CORE = "core"       # se transcodifica/extrae núcleo: llega con pérdida y sin Atmos/DTS:X
    BLOCK = "block"     # no se reproduce (pista muda)


DTS_FAMILY = frozenset({"DTS", "DTSHD_MA", "DTSHD_HRA", "DTSX", "DTS_EXPRESS"})
COMMON_DECODE = frozenset({"EAC3", "AC3", "AAC", "OPUS", "FLAC", "PCM", "MP3", "MP2", "VORBIS"})


def _pass_map(passing: set[str], core: set[str] = frozenset()) -> dict[str, Pass]:
    return {**{c: Pass.CORE for c in core}, **{c: Pass.PASS for c in passing}}


@dataclass(frozen=True)
class DisplayProfile:
    key: str
    name: str
    kind: str                                  # "tv" | "player"
    panel: tuple[int, int] | None              # resolución física (None = reproductor: depende del TV)
    max_fps: int = 60
    video_codecs: frozenset[str] = frozenset({"HEVC", "AVC"})
    hdr10: bool = True
    hdr10plus: bool = False
    dolby_vision: bool = False                 # decodifica DV nativo (P5 OK)
    hdr_quality: str = "full"                  # full | bright_limited | no_local_dimming | none
    hdr_nits_limit: int | None = None          # para bright_limited: brillo por encima del cual avisa
    max_bitrate_mbps: float | None = None
    bitrate_level: int = 2                     # nivel si se supera (2 = Mustard, 3 = Terracotta)
    passthrough: dict[str, Pass] = field(default_factory=dict)   # hacia barra externa
    decode: frozenset[str] = COMMON_DECODE     # lo que reproduce por sí mismo (altavoces propios)
    speakers: str = "2.0"
    speakers_atmos: bool = False               # altavoces propios con altura (S90C 2.1.2)
    samsung_usb: bool = False                  # reproductor USB de Samsung (mapeo AAC/Opus 5.1, PGS)
    pgs_ok: bool = False                       # subtítulos PGS/VobSub fiables
    direct_to_bar: bool = False                # conectado al HDMI IN de la barra (no pasa por el TV)
    filesystems: tuple[str, ...] = ("NTFS", "EXFAT", "FAT32")
    fs_note: str = ""
    notes: tuple[str, ...] = ()
    prefer_ac3: bool = False                   # equipo antiguo: convertir a AC-3 en vez de E-AC-3


@dataclass(frozen=True)
class AudioSystemProfile:
    key: str
    name: str
    layout: str                                # "9.1.4", "3.1.2", "5.1", "" (ninguno)
    accepts: frozenset[str] = frozenset()      # códecs que decodifica
    atmos: bool = False
    dtsx: bool = False
    rear: bool = False                         # parlantes traseros físicos
    height: bool = False                       # canales de techo reales
    hdmi_in: bool = False                      # admite reproductor directo en HDMI IN
    convert_codec: str = "eac3"                # códec objetivo de conversión con FFmpeg
    convert_bitrate: str = "768k"
    eac3_via_tv_ac3: bool = False              # necesita que el TV convierta E-AC-3 → AC-3

    @property
    def is_none(self) -> bool:
        return self.key == "none"


# --------------------------------------------------------------------------- #
#  Selector A — Pantalla / Reproductor
# --------------------------------------------------------------------------- #
_SAMSUNG_PASS = _pass_map({"EAC3", "AC3", "PCM"})
_SAMSUNG_DECODE = frozenset({"EAC3", "AC3", "AAC", "OPUS", "FLAC", "PCM", "MP3", "MP2", "VORBIS"})

DISPLAYS: list[DisplayProfile] = [
    DisplayProfile(
        key="s90c", name='Samsung OLED 65" S90C (Tizen USB)', kind="tv",
        panel=(3840, 2160), max_fps=120,
        video_codecs=frozenset({"HEVC", "AVC", "AV1", "VP9"}),
        hdr10=True, hdr10plus=True, dolby_vision=False, hdr_quality="full",
        passthrough=_SAMSUNG_PASS, decode=_SAMSUNG_DECODE,
        speakers="2.1.2", speakers_atmos=True, samsung_usb=True,
        notes=("Ignora Dolby Vision; usa la capa HDR10 si el archivo la trae (Perfil 8.1/7).",),
    ),
    DisplayProfile(
        key="tu8000", name='Samsung Crystal UHD 50" (UN50TU8000GXPE)', kind="tv",
        panel=(3840, 2160), max_fps=60,
        video_codecs=frozenset({"HEVC", "AVC", "VP9"}),
        hdr10=True, hdr10plus=True, hdr_quality="bright_limited", hdr_nits_limit=1000,
        passthrough=_SAMSUNG_PASS, decode=_SAMSUNG_DECODE, samsung_usb=True,
        notes=("Panel VA Edge-LED de ~300 nits (Tizen 2020): sin decodificador AV1 por hardware.",),
    ),
    DisplayProfile(
        key="samsung_other", name="Samsung Smart TV LCD / LED / QLED (otros Tizen)", kind="tv",
        panel=(3840, 2160), max_fps=60,
        video_codecs=frozenset({"HEVC", "AVC"}),
        hdr10=True, hdr10plus=True, hdr_quality="no_local_dimming",
        passthrough=_SAMSUNG_PASS, decode=_SAMSUNG_DECODE, samsung_usb=True,
    ),
    DisplayProfile(
        key="miray32", name='Miray Google TV LED HD 32" (MS32-E2000GBT)', kind="tv",
        panel=(1366, 768), max_fps=60,
        video_codecs=frozenset({"HEVC", "AVC", "VP9"}),
        hdr10=False, hdr_quality="none",
        max_bitrate_mbps=25, bitrate_level=2,
        passthrough=_pass_map({"EAC3", "AC3", "PCM"}),
        decode=frozenset({"EAC3", "AC3", "AAC", "MP3", "OPUS", "VORBIS", "FLAC", "PCM"}),
        speakers="2.0 (2x8W)", pgs_ok=True, prefer_ac3=True,
        notes=("Panel HD 1366x768: todo lo que sea 1080p o 4K se reescala hacia abajo.",),
    ),
    DisplayProfile(
        key="mibox1", name="Xiaomi Mi Box S (1ra Gen / MIBOX4)", kind="player",
        panel=None, max_fps=60,
        video_codecs=frozenset({"HEVC", "AVC", "VP9"}),
        hdr10=True, hdr10plus=False, hdr_quality="full",
        max_bitrate_mbps=30, bitrate_level=3,
        passthrough=_pass_map({"EAC3", "AC3", "PCM", "DTS"}, core={"DTSHD_MA", "DTSHD_HRA", "DTSX"}),
        pgs_ok=True,
        filesystems=("FAT32",),
        fs_note="Solo lee discos FAT32 de forma nativa (y FAT32 no admite archivos de más de 4 GB).",
    ),
    DisplayProfile(
        key="tvbox2", name="Xiaomi TV Box S (2da Gen)", kind="player",
        panel=None, max_fps=60,
        video_codecs=frozenset({"HEVC", "AVC", "AV1", "VP9"}),
        hdr10=True, hdr10plus=True, dolby_vision=True, hdr_quality="full",
        passthrough=_pass_map({"EAC3", "AC3", "PCM", "DTS"},
                              core={"TRUEHD", "DTSHD_MA", "DTSHD_HRA", "DTSX"}),
        pgs_ok=True,
    ),
    DisplayProfile(
        key="tvbox3", name="Xiaomi TV Box S (3ra Gen) → HDMI IN del Soundbar", kind="player",
        panel=None, max_fps=60,
        video_codecs=frozenset({"HEVC", "AVC", "AV1", "VP9"}),
        hdr10=True, hdr10plus=True, dolby_vision=True, hdr_quality="full",
        passthrough=_pass_map({"EAC3", "AC3", "PCM", "TRUEHD"} | set(DTS_FAMILY)),
        decode=COMMON_DECODE | {"TRUEHD"} | DTS_FAMILY,
        pgs_ok=True, direct_to_bar=True,
        filesystems=("NTFS", "FAT32"),
        fs_note="El SSD debe estar en NTFS: exFAT no se lee de forma nativa.",
    ),
    DisplayProfile(
        key="ccgtv", name="Chromecast con Google TV 4K", kind="player",
        panel=None, max_fps=60,
        video_codecs=frozenset({"HEVC", "AVC", "VP9"}),
        hdr10=True, hdr10plus=True, dolby_vision=True, hdr_quality="full",
        passthrough=_pass_map({"EAC3", "AC3", "PCM"}),
        pgs_ok=True,
    ),
]

# --------------------------------------------------------------------------- #
#  Selector B — Sistema de audio
# --------------------------------------------------------------------------- #
_ALL_DOLBY_DTS = frozenset({"EAC3", "AC3", "TRUEHD", "PCM"} | DTS_FAMILY)

AUDIO_SYSTEMS: list[AudioSystemProfile] = [
    AudioSystemProfile(key="none", name="Ninguno (solo altavoces del TV)", layout=""),
    AudioSystemProfile(
        key="q930c", name="Soundbar Samsung HW-Q930C (9.1.4 · traseros + techo)", layout="9.1.4",
        accepts=_ALL_DOLBY_DTS, atmos=True, dtsx=True, rear=True, height=True, hdmi_in=True,
        convert_codec="eac3", convert_bitrate="768k",
    ),
    AudioSystemProfile(
        key="q600c", name="Soundbar Samsung HW-Q600C/PE (3.1.2 · central + techo)", layout="3.1.2",
        accepts=_ALL_DOLBY_DTS, atmos=True, dtsx=True, rear=False, height=True, hdmi_in=True,
        convert_codec="eac3", convert_bitrate="768k",
    ),
    AudioSystemProfile(
        key="hts20r", name="Sony Teatro en Casa HT-S20R (5.1 cableado)", layout="5.1",
        accepts=frozenset({"AC3", "PCM"}), atmos=False, rear=True, height=False, hdmi_in=False,
        convert_codec="ac3", convert_bitrate="640k", eac3_via_tv_ac3=True,
    ),
]

DISPLAY_BY_KEY = {d.key: d for d in DISPLAYS}
AUDIO_BY_KEY = {a.key: a for a in AUDIO_SYSTEMS}
DEFAULT_DISPLAY = "s90c"
DEFAULT_AUDIO = "q930c"
