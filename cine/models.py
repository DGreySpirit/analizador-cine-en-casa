"""Modelo de datos unificado.

Tanto ffprobe (archivo real) como el parser de texto MediaInfo producen un
`MediaReport`; el motor de diagnóstico solo conoce este modelo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional


# --------------------------------------------------------------------------- #
#  Idiomas
# --------------------------------------------------------------------------- #
_LATAM_MARKERS = (
    "es-419", "es_419", "latin", "latino", "latam", "lat)", "(lat", "[lat",
    "mexic", "méxic", "es-mx", "es-ar", "es-co", "es-cl", "es-us", "américa", "america",
)
_SPAIN_MARKERS = (
    "es-es", "es_es", "castellano", "españa", "espana", "spain", "european",
    "europe", "castilian", "ibéric", "iberic", "(esp)", "[esp]",
)


def classify_language(language: str = "", title: str = "") -> str:
    """Devuelve un código simple: 'en', 'es-419', 'es-ES', 'es' (variante
    desconocida), 'und' (sin dato) u otro código/nombre en minúsculas."""
    lang = (language or "").strip().lower()
    text = f"{lang} {(title or '').lower()}"

    is_spanish = (
        lang in ("spa", "es", "esp", "spanish", "español", "espanol", "castellano")
        or lang.startswith(("es-", "es_", "spanish"))
        or (not lang and any(m in text for m in ("español", "espanol", "spanish", "latino", "castellano")))
    )
    if is_spanish:
        if any(m in text for m in _LATAM_MARKERS):
            return "es-419"
        if any(m in text for m in _SPAIN_MARKERS):
            return "es-ES"
        return "es"

    if lang in ("eng", "en", "english", "inglés", "ingles") or lang.startswith(("en-", "en_", "english")):
        return "en"
    if not lang or lang in ("und", "undetermined", "zxx", "mul"):
        if "english" in text or "inglés" in text:
            return "en"
        return "und"
    return lang


LANG_LABELS = {
    "en": "Inglés",
    "es-419": "Español Latino",
    "es-ES": "Español de España",
    "es": "Español (variante no indicada)",
    "und": "Idioma no indicado",
    "fre": "Francés", "fra": "Francés", "fr": "Francés", "french": "Francés",
    "ger": "Alemán", "deu": "Alemán", "de": "Alemán", "german": "Alemán",
    "ita": "Italiano", "it": "Italiano", "italian": "Italiano",
    "por": "Portugués", "pt": "Portugués", "pt-br": "Portugués (Brasil)", "portuguese": "Portugués",
    "jpn": "Japonés", "ja": "Japonés", "japanese": "Japonés",
    "kor": "Coreano", "ko": "Coreano", "korean": "Coreano",
    "chi": "Chino", "zho": "Chino", "zh": "Chino", "chinese": "Chino",
    "rus": "Ruso", "ru": "Ruso", "russian": "Ruso",
}


def language_label(code: str) -> str:
    return LANG_LABELS.get(code, code.capitalize() if code else "Idioma no indicado")


def is_spanish(code: str) -> bool:
    return code in ("es-419", "es-ES", "es")


# Acciones del gestor de pistas de audio
ACTION_CONVERT, ACTION_COPY, ACTION_DROP = "convert", "copy", "drop"
ACTION_CONVERT_KEEP = "convert_keep"          # convertida (por defecto) + original intacta como pista extra
CONVERTING_ACTIONS = (ACTION_CONVERT, ACTION_CONVERT_KEEP)


# Familias de idioma: los distintos códigos ISO 639-1/639-2/nombre de un mismo idioma → una sola clave.
_FAMILY = {
    "fr": ("fre", "fra", "fr", "french", "français", "francais", "francés", "frances"),
    "de": ("ger", "deu", "de", "german", "deutsch", "alemán", "aleman"),
    "it": ("ita", "it", "italian", "italiano"),
    "pt": ("por", "pt", "pt-br", "pt-pt", "portuguese", "português", "portugues", "portugués"),
    "ja": ("jpn", "ja", "japanese", "japonés", "japones"),
    "ko": ("kor", "ko", "korean", "coreano"),
    "zh": ("chi", "zho", "zh", "chinese", "chino", "cmn", "yue"),
    "ru": ("rus", "ru", "russian", "ruso"),
}
_FAMILY_OF = {alias: key for key, aliases in _FAMILY.items() for alias in aliases}
# Idiomas que se pueden marcar como preferidos en Preferencias (código, nombre)
AUDIO_LANGUAGE_CHOICES = [("en", "Inglés"), ("es-419", "Español Latino"), ("es-ES", "Español de España"),
                          ("fr", "Francés"), ("de", "Alemán"), ("it", "Italiano"), ("pt", "Portugués"),
                          ("ja", "Japonés"), ("ko", "Coreano"), ("zh", "Chino"), ("ru", "Ruso")]
DEFAULT_AUDIO_LANGUAGES = ["en", "es-419", "es-ES"]


def language_family(code: str) -> str:
    """'fre'/'fra'/'fr' → 'fr'; los españoles y 'en' se quedan como están."""
    c = (code or "").lower()
    if code in ("es-419", "es-ES", "es", "en", "und"):
        return code
    return _FAMILY_OF.get(c, _FAMILY_OF.get(c.split("-")[0], c))


def language_matches(code: str, preferred: list[str] | tuple[str, ...] | set[str]) -> bool:
    """¿La pista (código normalizado) está en la lista de idiomas preferidos?
    'es' sin variante cuenta si se prefiere cualquier español."""
    fam = language_family(code)
    if fam in preferred:
        return True
    return fam == "es" and any(is_spanish(p) for p in preferred)


def same_language(a: str, b: str) -> bool:
    if a == b:
        return True
    # 'es' sin variante se considera compatible con cualquier español
    if is_spanish(a) and is_spanish(b) and "es" in (a, b):
        return True
    return False


# --------------------------------------------------------------------------- #
#  Pistas
# --------------------------------------------------------------------------- #
@dataclass
class VideoTrack:
    index: int = 1
    codec: str = ""              # HEVC | AV1 | AVC | VP9 | MPEG2 | VC1 | ... (normalizado)
    format_raw: str = ""
    codec_id: str = ""
    profile: str = ""
    width: Optional[int] = None
    height: Optional[int] = None
    dar: str = ""                # "16:9", "2.40:1"...
    bit_depth: Optional[int] = None
    bitrate_kbps: Optional[float] = None
    frame_rate: str = ""
    hdr_format_raw: str = ""
    transfer: str = ""           # PQ | HLG | BT.709 | ...
    primaries: str = ""          # BT.2020 | BT.709 ...
    dv_profile: Optional[int] = None
    dv_compat: str = ""          # hdr10 | sdr | hlg | none | "" (desconocido)
    dv_layers: str = ""          # "BL+RPU", "BL+EL+RPU"...
    hdr10: bool = False
    hdr10plus: bool = False
    hlg: bool = False
    mastering_max_nits: Optional[float] = None
    mastering_min_nits: Optional[float] = None
    max_cll: Optional[float] = None
    max_fall: Optional[float] = None
    encoder: str = ""            # x265, x264...

    @property
    def is_dolby_vision(self) -> bool:
        return self.dv_profile is not None or "dolby vision" in self.hdr_format_raw.lower()


@dataclass
class AudioTrack:
    index: int = 1               # Audio #N (1-based, como MediaInfo)
    stream_index: Optional[int] = None   # índice absoluto ffprobe (para -map)
    codec: str = ""              # EAC3 | AC3 | TRUEHD | DTS | DTSHD_MA | DTSHD_HRA | DTSX | DTS_EXPRESS | AAC | OPUS | FLAC | PCM | MP3 | VORBIS | ...
    format_raw: str = ""
    codec_id: str = ""
    commercial_name: str = ""
    atmos: bool = False
    channels: Optional[int] = None
    channel_layout: str = ""
    bitrate_kbps: Optional[float] = None
    language_raw: str = ""
    language: str = "und"        # código normalizado (classify_language)
    title: str = ""
    default: Optional[bool] = None
    forced: Optional[bool] = None
    size_bytes: Optional[int] = None      # tag NUMBER_OF_BYTES de mkvmerge (peso real de la pista)

    @property
    def channels_label(self) -> str:
        c = self.channels
        if not c:
            return "?"
        return {1: "1.0 (mono)", 2: "2.0 (estéreo)", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}.get(c, f"{c} canales")


@dataclass
class TextTrack:
    index: int = 1               # Text #N
    stream_index: Optional[int] = None
    codec: str = ""              # SRT | ASS | SSA | WEBVTT | TX3G | PGS | VOBSUB | DVB | ...
    format_raw: str = ""
    codec_id: str = ""
    language_raw: str = ""
    language: str = "und"
    title: str = ""
    default: Optional[bool] = None
    forced: Optional[bool] = None
    sdh: bool = False
    element_count: Optional[int] = None

    @property
    def is_text_based(self) -> bool:
        return self.codec in ("SRT", "ASS", "SSA", "WEBVTT", "TX3G")

    @property
    def kind(self) -> str:
        if self.forced:
            return "Forzados"
        if self.sdh:
            return "Completos (SDH)"
        return "Completos"


@dataclass
class MediaReport:
    source: str = "text"         # "file" | "text" | "nfo"
    name: str = ""               # nombre de archivo (sin ruta)
    path: str = ""               # ruta completa (modo archivo)
    container: str = ""
    size_bytes: Optional[int] = None
    duration_s: Optional[float] = None
    overall_bitrate_kbps: Optional[float] = None
    release_type: str = ""       # REMUX | WEB-DL | BDRip ...
    videos: list[VideoTrack] = field(default_factory=list)
    audios: list[AudioTrack] = field(default_factory=list)
    texts: list[TextTrack] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # avisos del lector/parser
    filesystem: str = ""         # NTFS / EXFAT / FAT32 del disco (solo modo archivo)
    imdb_id: str = ""            # tt1234567 si aparece en el MediaInfo/NFO o en los tags del MKV
    external_subs: list[str] = field(default_factory=list)   # .srt junto al video (mismo nombre base)
    truncated: bool = False
    heuristic: bool = False      # datos inferidos de NFO "libre" (aproximados)

    @property
    def video(self) -> Optional[VideoTrack]:
        return self.videos[0] if self.videos else None

    @property
    def stem(self) -> str:
        n = self.name or ""
        return re.sub(r"\.(mkv|mp4|m4v|ts|m2ts|avi|mov)$", "", n, flags=re.I)


# --------------------------------------------------------------------------- #
#  Utilidades comunes de parsing
# --------------------------------------------------------------------------- #
RELEASE_PATTERNS = [
    ("REMUX", r"\bremux\b"),
    ("WEB-DL", r"\bweb[-_. ]?dl\b"),
    ("WEBRip", r"\bweb[-_. ]?rip\b"),
    ("BDRip", r"\b(bd|br)[-_. ]?rip\b"),
    ("BluRay Encode", r"\bblu[-_. ]?ray\b"),
    ("HDTV", r"\bhdtv\b"),
    ("DVDRip", r"\bdvd[-_. ]?rip\b"),
]


def detect_release_type(text: str) -> str:
    t = text or ""
    for label, pat in RELEASE_PATTERNS:
        if re.search(pat, t, re.I):
            return label
    if re.search(r"\bweb\b", t, re.I):
        return "WEB"
    return ""


def parse_number(value: str) -> Optional[float]:
    """'3 840 pixels' -> 3840 ; '24.0 Mb/s' -> 24.0 ; '1 000 cd/m2' -> 1000."""
    if not value:
        return None
    m = re.search(r"\d[\d\s  ]*(?:[.,]\d+)?", value)
    if not m:
        return None
    raw = re.sub(r"[\s  ]", "", m.group(0)).replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_bitrate_kbps(value: str) -> Optional[float]:
    n = parse_number(value)
    if n is None:
        return None
    v = value.lower()
    if "mb/s" in v or "mbps" in v:
        return n * 1000
    if "gb/s" in v:
        return n * 1_000_000
    if "kb/s" in v or "kbps" in v:
        return n
    if "b/s" in v:
        return n / 1000
    return n


def parse_bool(value: str) -> Optional[bool]:
    v = (value or "").strip().lower()
    if v.startswith(("yes", "sí", "si", "true", "1")):
        return True
    if v.startswith(("no", "false", "0")):
        return False
    return None


def human_size(n: Optional[int]) -> str:
    if not n:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return ""


def human_duration(s: Optional[float]) -> str:
    if not s:
        return ""
    s = int(s)
    h, rem = divmod(s, 3600)
    m, _ = divmod(rem, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


# --------------------------------------------------------------------------- #
#  Sugerencias de búsqueda (IMDb ID y título limpio)
# --------------------------------------------------------------------------- #
IMDB_RE = re.compile(r"\btt(\d{7,8})\b")


def find_imdb_id(*texts: str) -> str:
    """Primer IMDb ID (tt1234567) encontrado en los textos (MediaInfo, NFO, tags del MKV)."""
    for t in texts:
        m = IMDB_RE.search(t or "")
        if m:
            return f"tt{m.group(1)}"
    return ""


_TECH = re.compile(
    r"^(?:\d{3,4}[pi]|4k|8k|uhd|hd|fhd|sd|hdr\d*\+?|hdr10plus|dv|dovi|dolby|vision|sdr|10bit|8bit|12bit|"
    r"blu-?ray|bdrip|brrip|bdremux|remux|web-?dl|web-?rip|web|webrip|hdtv|dvdrip|hdrip|uhdrip|"
    r"hevc|avc|av1|x26[45]|h\.?26[45]|vp9|xvid|divx|"
    r"truehd|atmos|dts(?:-?hd)?|dts-?x|ma|ddp?(?:\d\.\d)?|dd\+|eac3|ac3|aac(?:\d\.\d)?|flac|opus|lpcm|"
    r"\d\.\d|7\.1|5\.1|2\.0|"
    r"proper|repack|extended|unrated|remastered|imax|hybrid|multi|dual|latino|castellano|spanish|english|"
    r"amzn|nf|dsnp|hmax|atvp|pcok|max|itunes|criterion|"
    r"mkv|mp4|m4v)$", re.I)


def clean_release_name(name: str) -> str:
    """'Dune.Part.One.2021.Bluray.2160p.AV1.HDR10.EN.FR-GRP.mkv' -> 'Dune Part One 2021'.
    Corta en el año (incluido) o en la primera etiqueta técnica; conserva SxxEyy de series."""
    s = re.sub(r"\.(mkv|mp4|m4v|avi|ts|m2ts|mov)$", "", name or "", flags=re.I)
    s = re.sub(r"\[[^\]]*\]|\{[^}]*\}", " ", s)               # [grupo] {tags}
    s = re.sub(r"-[A-Za-z0-9]+$", "", s.strip())              # -GRUPO final
    tokens = [t for t in re.split(r"[\s._()]+", s) if t]
    # El año de estreno es el ÚLTIMO año seguido de etiquetas técnicas/fin (Blade.Runner.2049.2017.1080p)
    years = [i for i, t in enumerate(tokens) if i > 0 and re.fullmatch(r"(19|20)\d{2}", t)]
    year_idx = next((i for i in reversed(years)
                     if i + 1 >= len(tokens) or _TECH.match(tokens[i + 1])
                     or re.fullmatch(r"S\d{1,2}(E\d{1,3})?", tokens[i + 1], re.I)), years[0] if years else -1)
    out: list[str] = []
    for i, tok in enumerate(tokens):
        if i == year_idx:
            out.append(tok)
            nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
            if re.fullmatch(r"S\d{1,2}E\d{1,3}", nxt, re.I):
                out.append(nxt.upper())
            break
        if re.fullmatch(r"S\d{1,2}(E\d{1,3})?", tok, re.I):
            out.append(tok.upper())
            break
        if _TECH.match(tok) and i > 0:
            break
        out.append(tok)
    return " ".join(out).replace(" - ", " ").strip(" -")
