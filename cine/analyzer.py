"""analyzer.py — Parser regex de MediaInfo/NFO + motor de diagnóstico cruzado (pantalla × audio).

PARTE 1: parser robusto de reportes MediaInfo pegados (completos, parciales o cortados)
y de textos .nfo "libres" de torrents.

Estrategia:
1. Se buscan cabeceras de bloque (General, Video, Audio #1, Text #2, ...).
   También se aceptan en español (Vídeo, Texto, Menú) por si MediaInfo está en ese idioma.
2. Cada línea `Clave      : Valor` se asigna al bloque abierto. El valor puede
   contener ':' (rutas, HDR format), por eso se corta en el primer ' : '.
3. Si el texto está cortado, el último bloque se usa igualmente y se marca el aviso.
4. Si no hay ninguna cabecera, se aplica un modo heurístico (NFO / nombre de release).
"""
from __future__ import annotations

import re
from typing import Optional

from .codecs import (norm_audio_codec, norm_primaries, norm_sub_codec,
                     norm_transfer, norm_video_codec, parse_hdr_format)
from .models import (AudioTrack, MediaReport, TextTrack, VideoTrack,
                     classify_language, clean_release_name, detect_release_type, find_imdb_id,
                     parse_bitrate_kbps,
                     parse_bool, parse_number)

_SECTION_ALIASES = {
    "general": "general",
    "video": "video", "vídeo": "video",
    "audio": "audio",
    "text": "text", "texto": "text", "subtitle": "text", "subtítulo": "text",
    "menu": "menu", "menú": "menu",
    "image": "image", "imagen": "image",
    "other": "other", "otro": "other",
    "chapters": "menu",
}
_SECTION_RE = re.compile(
    r"^\s*(general|v[ií]deo|audio|text|texto|subtitle|subt[ií]tulo|men[uú]|image|imagen|other|otro|chapters)"
    r"\s*(?:#\s*(\d+))?\s*$",
    re.I,
)
# Clave (con espacios de relleno) + ':' + valor. El primer ' : ' manda.
_KV_RE = re.compile(r"^\s*([^:\r\n]{1,60}?)\s+:\s?(.*)$")
_KV_LOOSE_RE = re.compile(r"^\s*([A-Za-zÁÉÍÓÚáéíóúñÑ()/ #._-]{2,60}?)\s*:\s*(.+)$")

# Alias de campos de MediaInfo en español -> inglés
_FIELD_ALIASES = {
    "nombre completo": "complete name",
    "formato": "format",
    "perfil de formato": "format profile",
    "formato/info": "format/info",
    "identificador del códec": "codec id",
    "id de códec": "codec id",
    "códec id": "codec id",
    "ancho": "width",
    "alto": "height",
    "relación de aspecto": "display aspect ratio",
    "relación de aspecto de la pantalla": "display aspect ratio",
    "tasa de bits": "bit rate",
    "velocidad de bits": "bit rate",
    "profundidad de bits": "bit depth",
    "profundidad de bit": "bit depth",
    "formato hdr": "hdr format",
    "canal(es)": "channel(s)",
    "canales": "channel(s)",
    "disposición de canales": "channel layout",
    "nombre comercial": "commercial name",
    "idioma": "language",
    "título": "title",
    "titulo": "title",
    "por defecto": "default",
    "predeterminado": "default",
    "forzado": "forced",
    "tamaño de archivo": "file size",
    "duración": "duration",
    "colores primarios": "color primaries",
    "características de transferencia": "transfer characteristics",
    "librería de codificación": "writing library",
    "nombre de la película": "movie name",
}


class _Section:
    def __init__(self, kind: str, number: Optional[int]):
        self.kind = kind
        self.number = number
        self.fields: dict[str, str] = {}
        self.all_values: list[str] = []

    def add(self, key: str, value: str) -> None:
        k = re.sub(r"\s+", " ", key.strip().lower())
        k = _FIELD_ALIASES.get(k, k)
        v = value.strip()
        self.all_values.append(f"{k}: {v}")
        if k not in self.fields:
            self.fields[k] = v

    def get(self, *keys: str) -> str:
        for k in keys:
            if self.fields.get(k):
                return self.fields[k]
        return ""

    @property
    def blob(self) -> str:
        return " | ".join(self.all_values)


def _basename(path: str) -> str:
    return re.split(r"[\\/]", path.strip())[-1] if path else ""


# --------------------------------------------------------------------------- #
#  API pública
# --------------------------------------------------------------------------- #
def parse_text(text: str) -> MediaReport:
    """Punto de entrada: decide entre modo MediaInfo y modo NFO heurístico."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    sections = _split_sections(text)
    useful = [s for s in sections if s.kind in ("video", "audio", "text", "general") and s.fields]
    if useful and any(s.kind in ("video", "audio") for s in useful):
        rep = _build_from_sections(sections, text)
    else:
        rep = _parse_nfo_heuristic(text)
    rep.imdb_id = find_imdb_id(text)
    return rep


def _split_sections(text: str) -> list[_Section]:
    sections: list[_Section] = []
    current: Optional[_Section] = None
    for line in text.split("\n"):
        if not line.strip():
            continue
        m = _SECTION_RE.match(line)
        if m:
            kind = _SECTION_ALIASES.get(m.group(1).lower(), m.group(1).lower())
            number = int(m.group(2)) if m.group(2) else None
            current = _Section(kind, number)
            sections.append(current)
            continue
        kv = _KV_RE.match(line) or _KV_LOOSE_RE.match(line)
        if kv and current is not None:
            current.add(kv.group(1), kv.group(2))
        elif kv and current is None:
            # Campos antes de cualquier cabecera (texto pegado desde la mitad):
            # se acumulan en un bloque General implícito.
            current = _Section("general", None)
            current.implicit = True
            sections.append(current)
            current.add(kv.group(1), kv.group(2))

    # Texto pegado desde la mitad de un bloque (sin cabecera): deducir su tipo.
    for sec in sections:
        if getattr(sec, "implicit", False) and "complete name" not in sec.fields:
            if any(k in sec.fields for k in ("width", "height", "hdr format", "display aspect ratio")):
                sec.kind = "video"
            elif any(k in sec.fields for k in ("channel(s)", "channel layout", "sampling rate")):
                sec.kind = "audio"
    return sections


def _build_from_sections(sections: list[_Section], raw: str) -> MediaReport:
    rep = MediaReport(source="text")
    counters = {"video": 0, "audio": 0, "text": 0}

    for sec in sections:
        if sec.kind == "general":
            name = sec.get("complete name", "file name", "movie name", "title")
            if name and not rep.name:
                rep.name = _basename(name)
            rep.container = rep.container or sec.get("format")
            size = sec.get("file size")
            if size:
                n = parse_number(size)
                if n is not None:
                    unit = size.lower()
                    mult = 1024 ** 4 if "tib" in unit or "tb" in unit else 1024 ** 3 if "gib" in unit or "gb" in unit \
                        else 1024 ** 2 if "mib" in unit or "mb" in unit else 1024 if "kib" in unit or "kb" in unit else 1
                    rep.size_bytes = int(n * mult)
            dur = sec.get("duration")
            if dur:
                rep.duration_s = _parse_duration(dur)
            br = sec.get("overall bit rate")
            if br:
                rep.overall_bitrate_kbps = parse_bitrate_kbps(br)
        elif sec.kind == "video":
            counters["video"] += 1
            rep.videos.append(_video_from(sec, sec.number or counters["video"]))
        elif sec.kind == "audio":
            counters["audio"] += 1
            rep.audios.append(_audio_from(sec, sec.number or counters["audio"]))
        elif sec.kind == "text":
            counters["text"] += 1
            rep.texts.append(_text_from(sec, sec.number or counters["text"]))

    rep.release_type = detect_release_type(rep.name or raw[:400])

    # ¿Texto cortado?
    last = next((s for s in reversed(sections) if s.kind in ("video", "audio", "text")), None)
    if last is not None and (not last.get("format") or len(last.fields) < 4):
        if sections[-1] is last:
            rep.truncated = True
            label = {"video": "Video", "audio": "Audio", "text": "Text"}[last.kind]
            num = f" #{last.number}" if last.number else ""
            rep.notes.append(
                f"El texto parece cortado en el bloque «{label}{num}». Se evaluó con los datos disponibles; "
                "puede haber más pistas que no aparecen en lo pegado.")
    if not any(s.kind == "general" for s in sections):
        rep.notes.append("No se encontró el bloque General (nombre/tamaño del archivo); se analizaron solo las pistas.")
    if not rep.videos:
        rep.notes.append("No se encontró ningún bloque Video en el texto pegado.")
    if not rep.audios:
        rep.notes.append("No se encontró ningún bloque Audio en el texto pegado.")
    return rep


def _parse_duration(s: str) -> Optional[float]:
    total = 0.0
    found = False
    for val, unit in re.findall(r"(\d+(?:[.,]\d+)?)\s*(h|min|mn|s|ms)\b", s.lower()):
        v = float(val.replace(",", "."))
        found = True
        total += {"h": 3600, "min": 60, "mn": 60, "s": 1, "ms": 0.001}[unit] * v
    if found:
        return total
    m = re.match(r"(\d+):(\d+):(\d+)", s)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    return None


def _video_from(sec: _Section, idx: int) -> VideoTrack:
    v = VideoTrack(index=idx)
    v.format_raw = sec.get("format")
    v.codec_id = sec.get("codec id")
    v.profile = sec.get("format profile")
    v.encoder = sec.get("writing library", "encoded library name", "encoded_library_name")
    v.codec = norm_video_codec(v.format_raw, v.codec_id, v.encoder)
    w, h = parse_number(sec.get("width")), parse_number(sec.get("height"))
    v.width = int(w) if w else None
    v.height = int(h) if h else None
    v.dar = sec.get("display aspect ratio")
    bd = parse_number(sec.get("bit depth"))
    v.bit_depth = int(bd) if bd else (10 if "main 10" in v.profile.lower() else None)
    v.bitrate_kbps = parse_bitrate_kbps(sec.get("bit rate", "nominal bit rate", "maximum bit rate"))
    v.frame_rate = sec.get("frame rate")
    v.hdr_format_raw = sec.get("hdr format", "hdr_format")
    v.transfer = norm_transfer(sec.get("transfer characteristics", "transfer characteristics original"))
    v.primaries = norm_primaries(sec.get("color primaries", "mastering display color primaries"))

    hdr = parse_hdr_format(v.hdr_format_raw + " " + sec.get("hdr format compatibility"))
    v.dv_profile = hdr["dv_profile"]
    v.dv_compat = hdr["dv_compat"]
    v.dv_layers = hdr["dv_layers"]
    v.hdr10plus = hdr["hdr10plus"]
    v.hdr10 = hdr["hdr10"] or (v.transfer == "PQ")
    v.hlg = hdr["hlg"] or v.transfer == "HLG"

    lum = sec.get("mastering display luminance")
    if lum:
        mx = re.search(r"max\w*\s*:\s*([\d.,]+)", lum, re.I)
        mn = re.search(r"min\w*\s*:\s*([\d.,]+)", lum, re.I)
        v.mastering_max_nits = float(mx.group(1).replace(",", ".")) if mx else None
        v.mastering_min_nits = float(mn.group(1).replace(",", ".")) if mn else None
    v.max_cll = parse_number(sec.get("maximum content light level", "maxcll"))
    v.max_fall = parse_number(sec.get("maximum frame-average light level", "maxfall"))
    if v.mastering_max_nits or v.max_cll:
        v.hdr10 = True if v.transfer in ("PQ", "") else v.hdr10
    return v


def _audio_from(sec: _Section, idx: int) -> AudioTrack:
    a = AudioTrack(index=idx)
    a.format_raw = sec.get("format")
    a.codec_id = sec.get("codec id")
    a.commercial_name = sec.get("commercial name", "format/info")
    extra = " ".join([sec.get("format additional features"), sec.get("format profile"),
                      sec.get("format settings"), sec.get("complexity index") and "joc" or "",
                      sec.get("number of dynamic objects") and "joc" or ""])
    a.codec, a.atmos = norm_audio_codec(a.format_raw, a.codec_id, a.commercial_name, extra)
    ch = parse_number(sec.get("channel(s)", "channels"))
    a.channels = int(ch) if ch else None
    a.channel_layout = sec.get("channel layout", "channel positions")
    a.bitrate_kbps = parse_bitrate_kbps(sec.get("bit rate", "maximum bit rate", "nominal bit rate"))
    a.title = sec.get("title")
    a.language_raw = sec.get("language")
    a.language = classify_language(a.language_raw, a.title)
    a.default = parse_bool(sec.get("default"))
    a.forced = parse_bool(sec.get("forced"))
    return a


def _text_from(sec: _Section, idx: int) -> TextTrack:
    t = TextTrack(index=idx)
    t.format_raw = sec.get("format")
    t.codec_id = sec.get("codec id")
    t.codec = norm_sub_codec(t.format_raw, t.codec_id, sec.get("codec id/info"))
    t.title = sec.get("title")
    t.language_raw = sec.get("language")
    t.language = classify_language(t.language_raw, t.title)
    t.default = parse_bool(sec.get("default"))
    t.forced = parse_bool(sec.get("forced"))
    title_l = t.title.lower()
    if not t.forced and re.search(r"forced|forzad|signs|carteles|songs only", title_l):
        t.forced = True
    t.sdh = bool(re.search(r"\bsdh\b|\bcc\b|hearing|sordos|\bhi\b", title_l))
    cnt = parse_number(sec.get("count of elements"))
    t.element_count = int(cnt) if cnt else None
    return t


# --------------------------------------------------------------------------- #
#  Modo NFO heurístico (sin bloques MediaInfo)
# --------------------------------------------------------------------------- #
_RES_RE = re.compile(r"\b(2160p|4k|uhd|1080p|1080i|720p|576p|480p)\b", re.I)
_DIM_RE = re.compile(r"\b(\d{3,4})\s*[x×]\s*(\d{3,4})\b")
_CHANNELS_RE = re.compile(r"(?<![\d.])([1-7])[ .]([0-4])(?![\d])")
_LANG_WORDS = {
    "english": "en", "inglés": "en", "ingles": "en", "eng": "en",
    "latino": "es-419", "latin": "es-419", "lat": "es-419", "es-419": "es-419",
    "castellano": "es-ES", "castilian": "es-ES", "es-es": "es-ES",
    "spanish": "es", "español": "es", "espanol": "es", "spa": "es", "esp": "es",
    "french": "fre", "francés": "fre", "german": "ger", "italian": "ita",
    "japanese": "jpn", "portuguese": "por", "korean": "kor", "russian": "rus",
}


def _lang_in(chunk: str) -> str:
    c = chunk.lower()
    found = ""
    for word, code in _LANG_WORDS.items():
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", c):
            if code == "es" and found in ("es-419", "es-ES"):
                continue
            if code in ("es-419", "es-ES") or not found:
                found = code
    if found == "es":
        found = classify_language("spa", chunk)
    return found or "und"


def _parse_nfo_heuristic(text: str) -> MediaReport:
    rep = MediaReport(source="nfo", heuristic=True)
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]

    # Nombre de release
    for ln in lines:
        m = re.search(r"(?:release\s*name|name|nombre|title|título)\s*[.:]*\s*:?\s*(\S.+)$", ln, re.I)
        if m and re.search(r"\d{3,4}p|x26[45]|hevc|web|bluray|remux", m.group(1), re.I):
            rep.name = m.group(1).strip()
            break
    if not rep.name:
        for ln in lines:
            m = re.search(r"[\w\-\[\]()]+(?:[. ][\w\-\[\]()@+]+){3,}", ln)
            if m and _RES_RE.search(m.group(0)):
                rep.name = m.group(0).strip()
                break
    rep.release_type = detect_release_type(text)

    def key_lines(pattern: str) -> list[str]:
        out = []
        for ln in lines:
            m = re.match(rf"^\W*({pattern})[\w #]*?\s*[.:\-=]*\s*[:=\-]\s*(.+)$", ln, re.I)
            if m:
                out.append(m.group(2))
        return out

    # ---------------- Video ----------------
    vtext = " ".join(key_lines(r"video|vídeo|codec")) or text
    v = VideoTrack(index=1)
    v.codec = norm_video_codec(vtext) if norm_video_codec(vtext) not in ("?", "") else norm_video_codec(text)
    if v.codec in ("?", ""):
        v.codec = ""
    dm = _DIM_RE.search(vtext) or _DIM_RE.search(text)
    if dm:
        v.width, v.height = int(dm.group(1)), int(dm.group(2))
    else:
        rm = _RES_RE.search(rep.name or "") or _RES_RE.search(text)
        if rm:
            r = rm.group(1).lower()
            v.width, v.height = {"2160p": (3840, 2160), "4k": (3840, 2160), "uhd": (3840, 2160),
                                 "1080p": (1920, 1080), "1080i": (1920, 1080), "720p": (1280, 720),
                                 "576p": (720, 576), "480p": (720, 480)}[r]
    whole = f"{rep.name} {text}"
    has_dv = bool(re.search(r"\b(dv|dovi|dolby[ .]?vision)\b", whole, re.I))
    v.hdr10plus = bool(re.search(r"hdr10\+|hdr10plus|hdr10p\b|\bhdr\+", whole, re.I))
    v.hdr10 = v.hdr10plus or bool(re.search(r"\bhdr(10)?\b", whole, re.I))
    v.hlg = bool(re.search(r"\bhlg\b", whole, re.I))
    if has_dv:
        pm = re.search(r"(?:profile|perfil|\bp)\s*\.?\s*([4578])(?:\.(\d))?\b", whole, re.I)
        v.dv_profile = int(pm.group(1)) if pm else -1
        v.hdr_format_raw = "Dolby Vision (inferido del NFO)"
        if pm and pm.group(2):
            v.dv_compat = {"1": "hdr10", "2": "sdr", "4": "hlg"}.get(pm.group(2), "")
        elif v.hdr10:
            v.dv_compat = "hdr10"
    if re.search(r"10[- ]?bit", whole, re.I) or v.hdr10:
        v.bit_depth = 10
    elif re.search(r"8[- ]?bit", whole, re.I):
        v.bit_depth = 8
    if v.hdr10 or has_dv:
        v.transfer = "PQ" if not v.hlg else "HLG"
        v.primaries = "BT.2020"
    if v.codec or v.width:
        rep.videos.append(v)

    # ---------------- Audio ----------------
    a_lines = key_lines(r"audio|sonido|idioma|language")
    idx = 0
    for ln in a_lines:
        for chunk in re.split(r"\s*(?:/|\||;|,(?=\s*[A-Za-zÁÉÍÓÚ]))\s*", ln):
            codec, atmos = norm_audio_codec(chunk)
            if codec in ("", "?") or codec not in (
                    "EAC3", "AC3", "TRUEHD", "DTS", "DTSHD_MA", "DTSHD_HRA", "DTSX", "DTS_EXPRESS",
                    "AAC", "OPUS", "FLAC", "PCM", "MP3", "VORBIS"):
                continue
            idx += 1
            a = AudioTrack(index=idx, codec=codec, atmos=atmos, format_raw=chunk)
            cm = _CHANNELS_RE.search(chunk)
            if cm:
                a.channels = int(cm.group(1)) + int(cm.group(2))
            a.language = _lang_in(chunk)
            a.language_raw = a.language
            a.title = chunk[:80]
            br = re.search(r"(\d{2,5})\s*kb(?:ps|/s)", chunk, re.I)
            a.bitrate_kbps = float(br.group(1)) if br else None
            rep.audios.append(a)
    if not rep.audios:
        # Última opción: tokens del nombre del release (ej. DDP5.1.Atmos, TrueHD.7.1)
        src = rep.name or text
        codec, atmos = norm_audio_codec(src)
        if codec not in ("", "?"):
            a = AudioTrack(index=1, codec=codec, atmos=atmos, format_raw=src[:80])
            cm = _CHANNELS_RE.search(src)
            if cm:
                a.channels = int(cm.group(1)) + int(cm.group(2))
            a.language = _lang_in(src)
            rep.audios.append(a)
            rep.notes.append("El audio se dedujo del nombre del release; podría haber más pistas no listadas.")

    # ---------------- Subtítulos ----------------
    s_lines = key_lines(r"sub(?:title|titulo|título|s)?s?|subt[ií]tulos")
    tidx = 0
    for ln in s_lines:
        global_codec = norm_sub_codec(ln) if re.search(r"srt|pgs|sup|ass|vobsub|utf", ln, re.I) else ""
        for chunk in re.split(r"\s*(?:/|\||;|,)\s*", ln):
            lang = _lang_in(chunk)
            if lang == "und" and not re.search(r"srt|pgs|ass", chunk, re.I):
                continue
            tidx += 1
            t = TextTrack(index=tidx, language=lang, language_raw=lang, title=chunk[:60])
            t.codec = norm_sub_codec(chunk) if re.search(r"srt|pgs|sup|ass|vobsub|utf", chunk, re.I) else global_codec
            if t.codec == "?":
                t.codec = ""
            t.forced = bool(re.search(r"forced|forzad", chunk, re.I))
            t.sdh = bool(re.search(r"\bsdh\b", chunk, re.I))
            rep.texts.append(t)

    rep.notes.insert(0, "No se detectaron bloques MediaInfo: el análisis se hizo de forma aproximada a partir "
                        "del texto NFO / nombre del release. Para un veredicto exacto pega el MediaInfo completo.")
    if has_dv and (v.dv_profile in (None, -1)):
        rep.notes.append("El NFO menciona Dolby Vision sin indicar el perfil. Si no menciona también HDR/HDR10, "
                         "podría ser Perfil 5 (incompatible con Samsung).")
    return rep


# =========================================================================== #
#  MOTOR DE DIAGNÓSTICO CRUZADO  (Pantalla/Reproductor  ×  Sistema de audio)
# =========================================================================== #
from dataclasses import dataclass, field  # noqa: E402
from enum import IntEnum  # noqa: E402

from .codecs import SUB_LABELS, VIDEO_LABELS, audio_label  # noqa: E402
from .models import is_spanish, language_label, same_language  # noqa: E402
from .profiles import (AUDIO_BY_KEY, DEFAULT_AUDIO, DEFAULT_DISPLAY,  # noqa: E402
                       DISPLAY_BY_KEY, DTS_FAMILY, AudioSystemProfile,
                       DisplayProfile, Pass)


class Level(IntEnum):
    GREY = 0          # sin datos
    SAGE = 1          # óptimo / máximo provecho
    MUSTARD = 2       # compatible pero mejorable / requiere ajuste
    TERRACOTTA = 3    # incompatible / bloqueado


LEVEL_TEXT = {Level.GREY: "Sin datos", Level.SAGE: "Óptimo", Level.MUSTARD: "Mejorable",
              Level.TERRACOTTA: "Bloqueado"}
_SCORE = {Level.SAGE: 3, Level.MUSTARD: 2, Level.GREY: 1, Level.TERRACOTTA: 0}


def worst(*levels: Level) -> Level:
    return Level(max(levels)) if levels else Level.GREY


@dataclass
class Verdict:
    component: str
    level: Level = Level.GREY
    headline: str = ""
    action: str = ""
    details: list[str] = field(default_factory=list)


@dataclass
class TrackStatus:
    label: str
    level: Level
    codec: str
    info: str
    verdict: str


@dataclass
class Diagnosis:
    report: MediaReport
    display: DisplayProfile
    audio_system: AudioSystemProfile
    tv: Verdict
    audio: Verdict
    subs: Verdict
    audio_tracks: list[TrackStatus] = field(default_factory=list)
    text_tracks: list[TrackStatus] = field(default_factory=list)
    language_notes: list[tuple[Level, str]] = field(default_factory=list)
    can_convert: bool = False
    convert_track: Optional[AudioTrack] = None
    convert_codec: str = "eac3"
    convert_bitrate: str = "768k"
    convert_reason: str = ""
    srt_filename: str = ""
    search_title: str = ""
    glossary_terms: list[str] = field(default_factory=list)

    @property
    def overall(self) -> Level:
        return worst(self.tv.level, self.audio.level, self.subs.level)

    @property
    def perfect(self) -> bool:
        """Máximo provecho posible para esta combinación: todo en Sage Green."""
        return self.tv.level == self.audio.level == self.subs.level == Level.SAGE


# --------------------------------------------------------------------------- #
#  VIDEO
# --------------------------------------------------------------------------- #
def _aspect(w: Optional[int], h: Optional[int], dar: str) -> str:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*$", dar or "")
    if m and float(m.group(2)) > 0:
        r = float(m.group(1)) / float(m.group(2))
    elif w and h:
        r = w / h
    else:
        return dar or ""
    if abs(r - 16 / 9) < 0.03:
        return "16:9"
    if abs(r - 4 / 3) < 0.02:
        return "4:3"
    return f"{r:.2f}:1"


def _fps(value: str) -> Optional[float]:
    if not value:
        return None
    m = re.match(r"^\s*(\d+)/(\d+)\s*$", value)
    if m and int(m.group(2)):
        return int(m.group(1)) / int(m.group(2))
    n = parse_number(value)
    return n


def _peak_nits(v: VideoTrack) -> Optional[float]:
    vals = [x for x in (v.mastering_max_nits, v.max_cll) if x]
    return max(vals) if vals else None


def evaluate_video(rep: MediaReport, disp: DisplayProfile) -> Verdict:
    vd = Verdict(disp.name)
    v = rep.video
    if not v:
        vd.headline = "Sin información de video"
        vd.details.append("No se encontró una pista de video para evaluar.")
        return vd
    lv: list[Level] = []
    d = vd.details
    is_player = disp.kind == "player"

    # --- Códec ---
    clabel = VIDEO_LABELS.get(v.codec, v.codec or "Códec no indicado")
    if v.codec in disp.video_codecs:
        lv.append(Level.SAGE)
        d.append(f"✓ {clabel}: compatible nativo con {disp.name}.")
        if v.codec == "AVC" and (v.height or 0) <= 1100 and (is_player or (disp.panel and disp.panel[0] >= 3800)):
            d.append(f"⚠ {clabel} en 1080p: compatible, pero no aprovecha la resolución 4K.")
    elif v.codec == "AV1":
        lv.append(Level.TERRACOTTA)
        d.append(f"✗ AV1: {disp.name} no tiene decodificador AV1 por hardware. No se reproducirá o irá a saltos.")
        vd.action = "Busca una versión en HEVC (x265 / H.265)."
    elif v.codec in ("MPEG2", "VC1", "MPEG4", "VP8", "VP9"):
        lv.append(Level.MUSTARD)
        d.append(f"⚠ {clabel}: formato antiguo o poco soportado; puede fallar o verse con calidad limitada.")
    elif v.codec:
        lv.append(Level.TERRACOTTA)
        d.append(f"✗ {clabel}: códec no soportado por {disp.name}.")
    else:
        d.append("? Códec de video no indicado.")

    # --- Resolución ---
    w, h = v.width, v.height
    ar = _aspect(w, h, v.dar)
    res = ""
    if w and h:
        res = "4K" if w >= 3800 else "1080p" if (w >= 1900 or h >= 1060) else "720p" if w >= 1260 else f"{h}p"
        panel = disp.panel
        if panel and panel[0] < 3800 and w >= 3800:
            lv.append(Level.MUSTARD)
            d.append(f"⚠ {w}x{h}: el TV reescalará hacia abajo a su panel HD {panel[0]}x{panel[1]}; "
                     "pierdes el detalle 4K y el archivo pesa mucho más de lo necesario.")
        elif w >= 3800:
            target = "la pantalla 4K" if not is_player else "tu TV 4K"
            if h >= 2100:
                d.append(f"✓ {w}x{h} ({ar}): ocupa el 100% de {target} (imagen completa, sin franjas).")
            else:
                d.append(f"✓ {w}x{h} ({ar}): 4K nativo panorámico. Verás franjas negras arriba y abajo: "
                         "es el formato original de cine, no un defecto.")
        elif res == "1080p":
            if panel and panel[0] < 1900:
                d.append(f"• {w}x{h} ({ar}): Full HD; el TV lo reduce a {panel[1]}p sin problema en 32\".")
            else:
                d.append(f"• {w}x{h} ({ar}): Full HD, se escalará a 4K: buena, pero no es 4K nativo.")
        else:
            if panel and panel[0] >= 3800:
                lv.append(Level.MUSTARD)
                d.append(f"⚠ {w}x{h}: definición baja para un panel 4K; se verá suave.")
            else:
                d.append(f"• {w}x{h}: resolución adecuada para esta pantalla.")
    else:
        d.append("? Resolución no indicada.")

    fps = _fps(v.frame_rate)
    if fps and fps > disp.max_fps + 1:
        lv.append(Level.MUSTARD)
        d.append(f"⚠ {fps:.0f} fps supera el máximo de {disp.max_fps} Hz: se reproducirá con saltos o a menos cuadros.")

    # --- HDR / Dolby Vision ---
    hdr_label, extra, hlv = "SDR", "", Level.SAGE
    p = v.dv_profile
    has_base = v.dv_compat == "hdr10" or (v.dv_compat == "" and (v.hdr10 or v.transfer == "PQ"))
    hdr_path = False   # True -> evaluar como HDR10/HDR10+ más abajo
    if v.is_dolby_vision:
        pname = f"Perfil {p}" if p and p > 0 else "perfil no indicado"
        if disp.dolby_vision and (p in (5, 8, 9, 10, -1, None) or p == 4):
            hlv, hdr_label = Level.SAGE, "Dolby Vision"
            extra = pname
            d.append(f"✓ Dolby Vision {pname}: {disp.name} lo decodifica de forma nativa.")
            if is_player:
                d.append("• Requiere que tu TV también acepte Dolby Vision; si no (p. ej. Samsung), el reproductor "
                         "usará la capa HDR10 cuando exista. Con Perfil 5 sin TV Dolby Vision verías colores alterados.")
        elif p == 5:
            hlv, hdr_label = Level.TERRACOTTA, "Dolby Vision Perfil 5"
            d.append(f"✗ Dolby Vision Perfil 5 (sin capa base HDR10): {disp.name} no tiene Dolby Vision y este perfil "
                     "no trae respaldo HDR10. Se verá con colores alterados (tonos verdes/morados).")
            vd.action = "Busca otra versión en HDR10, HDR10+ o Dolby Vision Perfil 8 (híbrido DV+HDR10)."
        elif p == 7 or has_base or v.dv_compat == "hdr10":
            hdr_path = True
            extra = f"Perfil híbrido DV+{'HDR10+' if v.hdr10plus else 'HDR10'}" if p and p > 0 else "DV + HDR10"
            d.append(f"✓ Dolby Vision {pname} + HDR10 compatible: {disp.name} no usa la capa Dolby Vision, pero leerá "
                     "automáticamente la capa base HDR10 incluida en el archivo, manteniendo el brillo y color HDR.")
        elif v.dv_compat == "sdr":
            hlv, hdr_label = Level.MUSTARD, "SDR"
            d.append("⚠ Dolby Vision con capa base SDR: se mostrará la versión SDR (sin HDR).")
        elif v.dv_compat == "hlg":
            hdr_path = True
            hdr_label = "HLG"
        else:
            hlv, hdr_label = Level.MUSTARD, f"Dolby Vision ({pname})"
            d.append("⚠ Dolby Vision sin capa base HDR10 identificada. Si es Perfil 5, se verá con colores alterados.")
    elif v.hdr10plus or v.hdr10 or v.transfer == "PQ" or v.hlg:
        hdr_path = True

    if hdr_path:
        hdr_label = "HLG" if (v.hlg and not v.hdr10) else ("HDR10+" if v.hdr10plus else "HDR10")
        peak = _peak_nits(v)
        q = disp.hdr_quality
        if not disp.hdr10 or q == "none":
            hlv = Level.MUSTARD
            d.append(f"⚠ {hdr_label}: {disp.name} no tiene HDR. Perderá el rango dinámico (colores más apagados o "
                     "lavados); una versión SDR se vería igual o mejor.")
        elif q == "bright_limited" and peak and disp.hdr_nits_limit and peak > disp.hdr_nits_limit:
            hlv = Level.MUSTARD
            d.append(f"⚠ {hdr_label} masterizado a {peak:g} nits: el panel (~300 nits) hará tone-mapping fuerte y la "
                     "imagen puede verse oscura. Sube «Brillo de sombras/Contraste» o prefiere versiones SDR.")
        elif q == "no_local_dimming":
            hlv = Level.MUSTARD
            d.append(f"⚠ {hdr_label}: compatible, pero un panel sin atenuación local muestra el HDR con negros "
                     "grisáceos y brillo limitado.")
        else:
            hlv = Level.SAGE
            if v.hdr10plus and disp.hdr10plus:
                d.append("✓ HDR10+ (metadatos dinámicos): soporte nativo, máximo aprovechamiento escena por escena.")
            elif v.hdr10plus:
                d.append("✓ HDR10+: este equipo usará los metadatos HDR10 estáticos (se ve en HDR igualmente).")
            elif hdr_label == "HLG":
                d.append("✓ HLG: compatible.")
            elif not v.is_dolby_vision:
                d.append("✓ HDR10 (PQ / BT.2020): aprovecha el brillo y el color HDR.")
            if is_player:
                d.append("• El resultado HDR final depende de tu TV.")
    elif not v.is_dolby_vision:
        if disp.hdr_quality == "full":
            hlv = Level.MUSTARD
            bits = f"{v.bit_depth}-bit" if v.bit_depth else "8-bit"
            d.append(f"⚠ SDR ({bits} / BT.709): imagen correcta, pero no aprovecha el HDR del equipo.")
        else:
            d.append("✓ SDR: adecuado para este panel.")
    lv.append(hlv)

    pk = _peak_nits(v)
    if pk:
        extra_n = f", MaxFALL {v.max_fall:g}" if v.max_fall else ""
        d.append(f"• Brillo: pico {pk:g} nits{extra_n}.")
    if v.bit_depth:
        d.append(f"• Profundidad de color: {v.bit_depth}-bit")

    # --- Bitrate ---
    br = rep.overall_bitrate_kbps or v.bitrate_kbps
    if br and disp.max_bitrate_mbps and br > disp.max_bitrate_mbps * 1000:
        lvl = Level(disp.bitrate_level)
        lv.append(lvl)
        mark = "✗" if lvl == Level.TERRACOTTA else "⚠"
        d.append(f"{mark} Bitrate {br / 1000:.0f} Mb/s supera lo que {disp.name} maneja con fluidez "
                 f"(~{disp.max_bitrate_mbps:g} Mb/s por USB 2.0): habrá cortes o lentitud.")
    elif br and br > 90_000:
        d.append(f"• Bitrate muy alto ({br / 1000:.0f} Mb/s, típico de REMUX): usa un SSD, no una memoria USB lenta.")

    # --- Sistema de archivos ---
    fs = (rep.filesystem or "").upper()
    if fs and fs not in disp.filesystems:
        lv.append(Level.MUSTARD)
        d.append(f"⚠ Tu disco está en {fs}. {disp.fs_note or 'Formato de disco no compatible.'}")
    elif disp.fs_note and not fs:
        d.append(f"• {disp.fs_note}")
    if "FAT32" in disp.filesystems and len(disp.filesystems) == 1 and (rep.size_bytes or 0) > 4 * 1024 ** 3:
        lv.append(Level.MUSTARD)
        d.append("⚠ El archivo pesa más de 4 GB: no cabe en un disco FAT32 (el único que este equipo lee nativo).")
    for n in disp.notes:
        d.append(f"• {n}")

    vd.level = worst(*lv) if lv else Level.GREY
    quality = {Level.SAGE: "Máxima calidad", Level.MUSTARD: "Compatible, mejorable",
               Level.TERRACOTTA: "No recomendado", Level.GREY: "Sin datos"}[vd.level]
    bracket = f" [{extra}]" if extra else ""
    if v.is_dolby_vision and p == 5 and hlv == Level.TERRACOTTA:
        vd.headline = f"{res} Dolby Vision Perfil 5 — Colores alterados".strip()
    else:
        vd.headline = f"{res} {hdr_label}{bracket} — {quality}".strip()
    if not vd.action:
        vd.action = {Level.SAGE: "Reproduce directo.",
                     Level.MUSTARD: "Se puede ver; revisa los avisos.",
                     Level.TERRACOTTA: "Busca otra versión del archivo."}.get(vd.level, "")
    return vd


# --------------------------------------------------------------------------- #
#  AUDIO (ruta: archivo → pantalla/reproductor → sistema de audio)
# --------------------------------------------------------------------------- #
@dataclass
class Route:
    level: Level
    msg: str
    mode: str = ""          # recomendación de modo de la barra
    delivered: str = ""     # lo que llega a la barra/altavoces
    core: bool = False      # llega transcodificado (con pérdida / sin Atmos)
    risk: bool = False      # riesgo de mapeo de canales (voces en el parlante derecho)

    @property
    def ok(self) -> bool:
        return self.level in (Level.SAGE, Level.MUSTARD)


ARC_SAFE = {"EAC3", "AC3", "PCM"}
MODE_930_ATMOS = "Barra en modo Standard: decodifica Atmos nativo con los 9.1.4 canales reales."
MODE_SURR = "Barra en modo Adaptive Sound o Surround para simular altura en el techo."


def _cname(a: AudioTrack) -> str:
    base = {"EAC3": "E-AC-3", "AC3": "AC-3", "TRUEHD": "TrueHD"}.get(a.codec, audio_label(a.codec))
    ch = {6: "5.1", 8: "7.1", 2: "2.0", 1: "1.0"}.get(a.channels or 0, "")
    return f"{base}{' Atmos' if a.atmos else ''}{' ' + ch if ch else ''}"


def route_track(a: AudioTrack, disp: DisplayProfile, bar: AudioSystemProfile) -> Route:
    ch = a.channels or (6 if a.codec in ("AC3", "EAC3", "TRUEHD") or a.codec in DTS_FAMILY else 2)
    name = _cname(a)

    # ---------------- Sin barra: altavoces propios ----------------
    if bar.is_none:
        if a.codec not in disp.decode:
            return Route(Level.TERRACOTTA, f"{disp.name} no puede reproducir {name}: la pista quedará muda.")
        if ch > 2:
            if a.atmos and disp.speakers_atmos:
                return Route(Level.SAGE, f"Atmos en los altavoces {disp.speakers} del TV (altura virtual).",
                             delivered="altavoces del TV")
            return Route(Level.MUSTARD, "El TV mezclará los canales a estéreo (downmix); las voces podrían sonar "
                                        "bajas frente a los efectos.", delivered="estéreo")
        return Route(Level.SAGE, f"Estéreo directo en los altavoces {disp.speakers}.", delivered="estéreo")

    # ---------------- Con barra: ¿qué deja pasar la fuente? ----------------
    via_arc = False
    pmap = dict(disp.passthrough)
    if disp.direct_to_bar and not bar.hdmi_in:
        via_arc = True   # la barra no tiene HDMI IN: el reproductor va al TV y el TV la manda por ARC
        pmap = {c: v for c, v in pmap.items() if c in ARC_SAFE}
    if bar.key == "hts20r":
        via_arc = True   # HDMI ARC / óptico: sin TrueHD/DTS-HD ni PCM multicanal

    p = pmap.get(a.codec)
    delivered_codec, delivered_atmos, delivered_ch = a.codec, a.atmos, ch
    if p is None:
        if a.codec == "TRUEHD" or a.codec in DTS_FAMILY:
            p = Pass.BLOCK
        elif a.codec in disp.decode:
            # el equipo lo decodifica y manda PCM
            delivered_codec, delivered_atmos = "PCM", False
            if via_arc:
                delivered_ch = 2
            if disp.samsung_usb and a.codec in ("AAC", "OPUS") and ch > 2:
                return Route(Level.MUSTARD, "Riesgo de mapeo: el reproductor USB de Samsung suele mandar las voces "
                                            "del canal central al parlante derecho.", MODE_SURR, "PCM", risk=True)
            p = Pass.PASS
        else:
            p = Pass.BLOCK

    if p == Pass.BLOCK:
        src = "El USB del TV Samsung" if disp.samsung_usb else disp.name
        why = " (la barra no tiene HDMI IN y el ARC no transporta este formato)" if via_arc and disp.direct_to_bar else ""
        return Route(Level.TERRACOTTA, f"{src} bloquea {name}{why}: quedará muda.")
    if p == Pass.CORE:
        delivered_codec = "CORE"
        delivered_atmos = False

    # ---------------- ¿Qué hace la barra con lo que llega? ----------------
    if bar.key == "hts20r":
        if delivered_codec == "AC3" and delivered_ch >= 6:
            return Route(Level.SAGE, "Aprovecha al 100% los 5.1 canales reales de tu Sony HT-S20R, incluyendo "
                                     "parlantes traseros y canal central.", delivered="AC-3 5.1")
        if delivered_codec == "EAC3":
            return Route(Level.MUSTARD, "El HT-S20R no tiene canales de techo Atmos ni decodifica E-AC-3 nativo; "
                                        "asegúrate de configurar la salida digital del TV en «Automático» para que el "
                                        "TV lo convierta a Dolby Digital AC-3 5.1.", delivered="AC-3 5.1 (vía TV)")
        if delivered_codec == "CORE":
            return Route(Level.MUSTARD, f"{disp.name} transcodifica {name}; llega con pérdida a la barra.", core=True)
        if delivered_codec in ("PCM", "AC3"):
            return Route(Level.MUSTARD, "Llega en estéreo (PCM 2.0): sin traseros ni canal central reales. Usa el "
                                        "modo de sonido envolvente de la barra.", delivered="PCM 2.0")
        return Route(Level.TERRACOTTA, f"El HT-S20R no decodifica {name}.")

    if delivered_codec not in bar.accepts and delivered_codec != "CORE":
        return Route(Level.TERRACOTTA, f"{bar.name} no decodifica {name}.")

    max_codec = (delivered_atmos and delivered_codec in ("EAC3", "TRUEHD")) or \
        (delivered_codec == "DTSX" and bar.dtsx)
    if bar.key == "q930c":
        if max_codec:
            what = "TrueHD Atmos sin pérdida" if delivered_codec == "TRUEHD" else \
                "DTS:X" if delivered_codec == "DTSX" else "Dolby Atmos"
            return Route(Level.SAGE, f"Máximo provecho 9.1.4: {what} con voces centradas, traseros y sonido real "
                                     "desde el techo.", MODE_930_ATMOS, "bitstream")
        if delivered_codec == "CORE":
            return Route(Level.MUSTARD, f"{disp.name} transcodifica {name}: llega sin Atmos/sin pérdida. Traseros "
                                        "activos, techo simulado.", MODE_SURR, core=True)
        if delivered_ch >= 6:
            return Route(Level.MUSTARD, "Envolvente 5.1/7.1: traseros físicos activos y voces centradas; la altura del "
                                        "techo es simulada.", MODE_SURR)
        return Route(Level.MUSTARD, "Solo estéreo: no activa traseros ni techo reales.", "Modo Surround para expandir.")

    if bar.key == "q600c":
        if max_codec:
            return Route(Level.SAGE, "Aprovecha al máximo los 3.1.2 canales (voces en canal central + efectos de "
                                     "techo reales).", "Modo Standard.", "bitstream")
        if delivered_ch >= 6 or delivered_codec == "CORE":
            return Route(Level.MUSTARD, "Usa el canal central para voces claras, pero no activa los canales de techo "
                                        "nativos (usar modo Surround/Adaptive).", MODE_SURR,
                         core=delivered_codec == "CORE")
        return Route(Level.MUSTARD, "Solo estéreo: sin canal central dedicado ni techo.", "Modo Surround.")

    # Barra genérica
    if max_codec:
        return Route(Level.SAGE, "Máximo provecho del sistema de audio.")
    return Route(Level.MUSTARD, "Compatible sin aprovechar todos los canales.")


def _lang_pref(a: AudioTrack) -> int:
    return 2 if a.language in ("en", "es-419") else 1 if is_spanish(a.language) else 0


def _convert_target(disp: DisplayProfile, bar: AudioSystemProfile) -> tuple[str, str]:
    if not bar.is_none:
        return bar.convert_codec, bar.convert_bitrate
    return ("ac3", "640k") if disp.prefer_ac3 else ("eac3", "768k")


def evaluate_audio(rep: MediaReport, disp: DisplayProfile, bar: AudioSystemProfile, diag: Diagnosis) -> Verdict:
    vd = Verdict(bar.name if not bar.is_none else f"Audio · {disp.name}")
    tracks = rep.audios
    if not tracks:
        vd.headline = "Sin información de audio"
        vd.details.append("No se encontró ninguna pista de audio." +
                          (" El texto pegado parece cortado." if rep.truncated else ""))
        return vd

    routes = {a.index: route_track(a, disp, bar) for a in tracks}
    for a in tracks:
        r = routes[a.index]
        flags = [x for x in ("por defecto" if a.default else "", "forzada" if a.forced else "") if x]
        info = " · ".join(x for x in [a.channels_label if a.channels else "", language_label(a.language),
                                      a.title, ", ".join(flags)] if x)
        diag.audio_tracks.append(TrackStatus(f"Audio #{a.index}", r.level, audio_label(a.codec, a.atmos), info, r.msg))

    def key(a: AudioTrack):
        r = routes[a.index]
        return (_SCORE[r.level], not r.core, a.atmos, a.channels or 0, _lang_pref(a))

    primary = next((a for a in tracks if a.default), tracks[0])
    same = [a for a in tracks if same_language(a.language, primary.language)]
    others = [a for a in tracks if a not in same]
    best_same = max(same, key=key)
    rb = routes[best_same.index]
    prim_desc = f"Audio #{primary.index} ({_cname(primary)})"
    lang_p = language_label(primary.language)

    if rb.ok:
        vd.level = rb.level
        chosen = best_same
        if chosen is primary:
            vd.headline = f"Audio #{chosen.index} [{_cname(chosen)}] — " + (
                "Máximo provecho" if rb.level == Level.SAGE else "Compatible, mejorable")
            vd.action = "Reproduce directo: no hay que cambiar de pista."
        else:
            vd.headline = f"Cambiar a Audio #{chosen.index} [{_cname(chosen)}] en el reproductor"
            if not routes[primary.index].ok:
                vd.action = (f"{prim_desc} será ignorado, pero este archivo YA INCLUYE Audio #{chosen.index} "
                             f"({_cname(chosen)}). Solo cambia a la Pista {chosen.index} en el menú de audio; no "
                             "necesitas convertir ni descargar otra versión.")
            else:
                vd.action = (f"{prim_desc} es la pista por defecto, pero Audio #{chosen.index} rinde más en este "
                             "equipo. Selecciónala en el menú de audio.")
        vd.details.append(rb.msg)
    else:
        good_other = max([a for a in others if routes[a.index].ok], key=key, default=None)
        if good_other:
            vd.level = Level.MUSTARD
            lang_o = language_label(good_other.language)
            vd.headline = f"En {lang_p}: {prim_desc} quedará muda — compatible solo en {lang_o} (Audio #{good_other.index})"
            vd.action = (f"Si te sirve {lang_o}, cambia a la Pista {good_other.index}. Para escuchar en {lang_p} hay "
                         "que convertir el audio.")
            vd.details.append(routes[good_other.index].msg)
        else:
            vd.level = Level.TERRACOTTA
            vd.headline = f"{prim_desc} bloqueada — sin pista compatible"
            vd.action = routes[primary.index].msg + " El archivo no trae otra pista que funcione en esta combinación."
        chosen = None

    if chosen is not None:
        mode = routes[chosen.index].mode
        if mode:
            vd.details.append(mode)

    # --- Conversión: ¿convertir mejoraría el resultado? ---
    codec, bitrate = _convert_target(disp, bar)
    src_pool = sorted(same, key=lambda a: (a.codec in ("TRUEHD",) or a.codec in DTS_FAMILY or a.codec == "FLAC",
                                           a.channels or 0), reverse=True)
    src = src_pool[0] if src_pool else primary
    hyp = AudioTrack(index=0, codec=codec.upper(), channels=6 if (src.channels or 6) >= 6 else 2,
                     language=src.language)
    hroute = route_track(hyp, disp, bar)
    current = vd.level if rb.ok else Level.TERRACOTTA
    fixes_mapping = rb.ok and rb.risk and not hroute.risk and _SCORE[hroute.level] >= _SCORE[current]
    if (_SCORE[hroute.level] > _SCORE[current] or fixes_mapping) and src.codec not in ("", "?"):
        diag.can_convert = True
        diag.convert_track = src
        diag.convert_codec, diag.convert_bitrate = codec, bitrate
        ch_txt = "5.1" if hyp.channels == 6 else "2.0"
        cname = "AC-3 (Dolby Digital)" if codec == "ac3" else "E-AC-3 (Dolby Digital Plus)"
        diag.convert_reason = (f"Convertir Audio #{src.index} ({_cname(src)}) a {cname} {ch_txt} @ {bitrate.replace('k', ' kb/s')} "
                               f"→ {LEVEL_TEXT[hroute.level].lower()}: {hroute.msg}")
        if rep.source != "file":
            vd.details.append("Antes de descargar: busca un release con pista "
                              + ("AC-3 (DD 5.1)" if codec == "ac3" else "E-AC-3 (DDP) o AC-3 (DD 5.1)")
                              + ", o descárgalo y conviértelo luego en la pestaña «Archivo Local».")

    # --- Ajuste de la salida del TV ---
    if not bar.is_none:
        if bar.eac3_via_tv_ac3:
            vd.details.append("TV: Sonido › Ajustes expertos › Formato de salida de audio digital = Automático "
                              "(el TV convierte E-AC-3 a AC-3 para la barra).")
        elif disp.direct_to_bar and bar.hdmi_in:
            vd.details.append(f"Conexión: {disp.name} al HDMI IN de la barra (el audio no pasa por el TV).")
        elif disp.kind == "tv":
            vd.details.append("TV: Formato de salida de audio digital = Transferencia (Pass-through), salida por "
                              "HDMI eARC.")
        else:
            vd.details.append("Reproductor: activa el passthrough de Dolby/DTS en Ajustes › Pantalla y sonido › Audio.")

    _language_notes(rep, routes, diag)
    return vd


def _language_notes(rep: MediaReport, routes: dict, diag: Diagnosis) -> None:
    notes = diag.language_notes
    langs = {a.language for a in rep.audios}

    def summary(pred, label: str) -> None:
        tr = [a for a in rep.audios if pred(a.language)]
        if not tr:
            return
        ok = [a for a in tr if routes[a.index].ok]
        if ok:
            b = max(ok, key=lambda a: _SCORE[routes[a.index].level])
            notes.append((routes[b.index].level, f"✓ {label}: Audio #{b.index} ({_cname(b)}) funciona."))
        else:
            notes.append((Level.TERRACOTTA, f"✗ {label}: solo en Audio #{tr[0].index} ({_cname(tr[0])}), que quedará muda."))

    summary(lambda c: c == "en", "Inglés")
    summary(lambda c: c == "es-419", "Español Latino")
    summary(lambda c: c == "es", "Español (variante no indicada)")
    if "es-ES" in langs and "es-419" not in langs:
        summary(lambda c: c == "es-ES", "Español de España")
        notes.append((Level.MUSTARD, "⚠ Solo trae Español de España (Castellano), no Español Latino."))
    if not langs & {"en", "es-419", "es-ES", "es"}:
        names = ", ".join(sorted(language_label(x) for x in langs))
        notes.append((Level.MUSTARD, f"⚠ No trae audio en Inglés ni Español ({names})."))


# --------------------------------------------------------------------------- #
#  SUBTÍTULOS
# --------------------------------------------------------------------------- #
SHORT_SUB = {"SRT": "UTF-8 SRT", "ASS": "ASS", "SSA": "SSA", "WEBVTT": "WebVTT", "TX3G": "Timed Text",
             "PGS": "PGS", "VOBSUB": "VobSub", "DVB": "DVB"}
IMAGE_SUBS = ("PGS", "VOBSUB", "DVB")


def _sl(t: TextTrack) -> str:
    return SHORT_SUB.get(t.codec, t.codec or "formato no indicado")


def evaluate_subs(rep: MediaReport, disp: DisplayProfile, diag: Diagnosis, latino_ok: bool) -> Verdict:
    vd = Verdict("Subtítulos")
    texts = rep.texts
    for t in texts:
        if t.is_text_based:
            lvl, txt = Level.SAGE, "Compatible nativo (texto)."
        elif t.codec in IMAGE_SUBS:
            lvl, txt = (Level.SAGE, "Subtítulo de imagen: este reproductor lo muestra bien.") if disp.pgs_ok else \
                (Level.MUSTARD, "Subtítulo de imagen: suele fallar o verse mal en Samsung por USB.")
        else:
            lvl, txt = Level.GREY, "Formato no indicado."
        info = " · ".join(x for x in [language_label(t.language), t.kind, t.title,
                                      "por defecto" if t.default else ""] if x)
        diag.text_tracks.append(TrackStatus(f"Text #{t.index}", lvl, SUB_LABELS.get(t.codec, t.codec or "?"), info, txt))

    srt = diag.srt_filename or "<nombre-del-archivo>.srt"
    ext = (f"Descarga un .srt externo y guárdalo junto al video con el MISMO nombre exacto: «{srt}» "
           "(se carga automáticamente).")
    ES = ("es-419", "es", "es-ES")
    usable = [t for t in texts if not t.forced and (t.is_text_based or (t.codec in IMAGE_SUBS and disp.pgs_ok))]
    usable.sort(key=lambda t: (not t.is_text_based,))       # texto primero
    image = [t for t in texts if t.codec in IMAGE_SUBS]
    forced = [t for t in texts if t.forced and t.is_text_based]

    def pick(codes: tuple) -> Optional[TextTrack]:
        for c in codes:
            for t in usable:
                if t.language == c:
                    return t
        return None

    best_es, best_en = pick(ES), pick(("en",))
    if best_es or best_en:
        main = best_es or best_en
        vd.level = Level.SAGE
        vd.headline = f"Usa Text #{main.index} ({_sl(main)}, {language_label(main.language)})"
        alt = [t for t in image if t is not main and same_language(t.language, main.language)]
        vd.action = (f"Usa Text #{main.index} ({_sl(main)}) en lugar de Text #{alt[0].index} ({_sl(alt[0])})."
                     if alt and main.is_text_based and not disp.pgs_ok else
                     f"Selecciona Text #{main.index} en el menú de subtítulos.")
        if best_es and best_en:
            vd.details.append(f"✓ En inglés: Text #{best_en.index} ({_sl(best_en)}).")
        if best_es and best_es.language == "es-ES":
            vd.details.append("⚠ Los subtítulos en español son de España (Castellano).")
        for f in forced:
            vd.details.append(f"• Text #{f.index} ({language_label(f.language)}) son FORZADOS: solo traducen carteles "
                              "o diálogos en otro idioma.")
        if not best_es:
            vd.details.append("No hay subtítulos completos en español. " + ext)
    elif [t for t in image if t.language in ES + ("en",)]:
        t = next(t for t in image if t.language in ES + ("en",))
        vd.level = Level.MUSTARD
        vd.headline = f"Solo subtítulos de imagen ({_sl(t)}) en {language_label(t.language)}"
        vd.action = ext
        vd.details.append("Los subtítulos PGS/VobSub suelen fallar o verse mal en televisores Samsung por USB.")
    elif [t for t in forced if t.language in ES + ("en",)]:
        f = next(t for t in forced if t.language in ES + ("en",))
        vd.level = Level.MUSTARD
        vd.headline = f"Solo forzados: Text #{f.index} ({language_label(f.language)})"
        vd.action = "Los forzados solo traducen carteles. Para la película completa: " + ext
    elif [t for t in texts if t.codec in ("", "?") and t.language in ES + ("en",)]:
        t = next(t for t in texts if t.codec in ("", "?") and t.language in ES + ("en",))
        vd.level = Level.MUSTARD
        vd.headline = f"Subtítulos en {language_label(t.language)} (formato no indicado)"
        vd.action = f"Si son SRT funcionarán; si son PGS podrían fallar. Ten a mano «{srt}»."
    elif texts:
        vd.level = Level.MUSTARD
        langs = ", ".join(sorted({language_label(t.language) for t in texts}))
        vd.headline = f"Sin subtítulos en Español ni Inglés (solo: {langs})"
        vd.action = ext
    elif latino_ok:
        vd.level = Level.SAGE
        vd.headline = "Sin subtítulos internos — el audio en Español Latino no los requiere"
        vd.action = "Si los quieres igualmente: " + ext
    else:
        vd.level = Level.MUSTARD
        vd.headline = "El archivo no trae subtítulos internos"
        vd.action = ext
    if rep.truncated and not texts:
        vd.details.append("El texto pegado parece cortado: puede que falten los bloques «Text».")
    return _apply_external_subs(vd, rep, disp)


def _apply_external_subs(vd: Verdict, rep: MediaReport, disp: DisplayProfile) -> Verdict:
    """Un .srt junto al video con el mismo nombre base gana sobre las pistas internas."""
    if not rep.external_subs:
        return vd
    import os
    exact = [p for p in rep.external_subs if os.path.basename(p).lower() == f"{rep.stem}.srt".lower()]
    internal = f"Pistas internas: {vd.headline}" if vd.headline else ""
    if exact:
        name = os.path.basename(exact[0])
        out = Verdict(vd.component, Level.SAGE, f"Subtítulo externo listo: «{name}»",
                      "Está junto al video con el mismo nombre: se carga automáticamente al reproducir.")
    else:
        name = os.path.basename(rep.external_subs[0])
        if disp.samsung_usb:
            out = Verdict(vd.component, Level.MUSTARD, f"Subtítulo externo con sufijo: «{name}»",
                          f"Los TV Samsung por USB solo cargan el nombre exacto: renómbralo a «{rep.stem}.srt».")
        else:
            out = Verdict(vd.component, Level.SAGE, f"Subtítulo externo listo: «{name}»",
                          "El reproductor lo detecta junto al video (sufijo de idioma admitido).")
    out.details = [d for d in [internal] if d] + [p for p in rep.external_subs[1:]]
    return out


# --------------------------------------------------------------------------- #
#  ORQUESTACIÓN
# --------------------------------------------------------------------------- #
def _search_title(stem: str) -> str:
    cleaned = clean_release_name(stem)
    if cleaned:
        return cleaned
    s = re.sub(r"[._]+", " ", stem)
    m = re.match(r"^(.*?)[\s\-\(\[]*((?:19|20)\d{2})\b", s)
    if m and m.group(1).strip():
        return f"{m.group(1).strip()} {m.group(2)}"
    m = re.match(r"^(.*?)\s*(?:S\d{1,2}E\d{1,3}|2160p|1080p|720p|4k|uhd)\b", s, re.I)
    if m and m.group(1).strip():
        return m.group(1).strip()
    return s.strip()


def _glossary_terms(rep: MediaReport) -> list[str]:
    terms: list[str] = []

    def add(t: str) -> None:
        if t and t not in terms:
            terms.append(t)
    v = rep.video
    if v:
        add({"HEVC": "HEVC/x265", "AV1": "AV1", "AVC": "AVC/H.264"}.get(v.codec, ""))
        if v.is_dolby_vision:
            add("DV Profile 5" if v.dv_profile == 5 else "DV Profile 8.1")
            add("Dolby Vision")
        if v.hdr10plus:
            add("HDR10+")
        if v.hdr10 or v.transfer == "PQ":
            add("HDR10")
        if v.hlg:
            add("HLG")
        if not (v.hdr10 or v.hdr10plus or v.hlg or v.is_dolby_vision):
            add("SDR")
        if v.bit_depth and v.bit_depth >= 10:
            add("10-bit")
    for a in rep.audios:
        add({"TRUEHD": "MLP FBA / TrueHD", "EAC3": "E-AC-3", "AC3": "AC-3",
             "AAC": "AAC / Opus", "OPUS": "AAC / Opus"}.get(a.codec,
            "DTS / DTS-HD MA / DTS:X" if a.codec in DTS_FAMILY else ""))
        if a.atmos:
            add("Dolby Atmos / JOC")
    if rep.release_type:
        add({"BluRay Encode": "BDRip"}.get(rep.release_type, rep.release_type))
    for t in rep.texts:
        add("PGS" if t.codec == "PGS" else "VobSub" if t.codec == "VOBSUB" else "UTF-8" if t.is_text_based else "")
        if t.forced:
            add("Forced")
        if t.sdh:
            add("SDH")
    add("eARC / Pass-through")
    return terms


def diagnose(rep: MediaReport, display: str | DisplayProfile = DEFAULT_DISPLAY,
             audio: str | AudioSystemProfile = DEFAULT_AUDIO) -> Diagnosis:
    disp = DISPLAY_BY_KEY[display] if isinstance(display, str) else display
    bar = AUDIO_BY_KEY[audio] if isinstance(audio, str) else audio
    diag = Diagnosis(report=rep, display=disp, audio_system=bar,
                     tv=Verdict(disp.name), audio=Verdict(bar.name), subs=Verdict("Subtítulos"))
    if rep.stem:
        diag.srt_filename = rep.stem + ".srt"
        diag.search_title = _search_title(rep.stem)
    diag.tv = evaluate_video(rep, disp)
    diag.audio = evaluate_audio(rep, disp, bar, diag)
    latino_ok = any(a.language == "es-419" and route_track(a, disp, bar).ok for a in rep.audios)
    diag.subs = evaluate_subs(rep, disp, diag, latino_ok)
    diag.glossary_terms = _glossary_terms(rep)
    return diag


def analyze_text(text: str, display: str = DEFAULT_DISPLAY, audio: str = DEFAULT_AUDIO) -> Diagnosis:
    return diagnose(parse_text(text), display, audio)
