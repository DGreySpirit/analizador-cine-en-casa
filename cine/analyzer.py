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
from .models import (ACTION_CONVERT, ACTION_COPY, ACTION_DROP, is_spanish, language_family,  # noqa: E402
                     language_label, language_matches, same_language)
from .profiles import (AUDIO_BY_KEY, DEFAULT_AUDIO, DEFAULT_DISPLAY,  # noqa: E402
                       DISPLAY_BY_KEY, DTS_FAMILY, AudioSystemProfile,
                       DisplayProfile, Pass)


class Level(IntEnum):
    """Jerarquía de 7 niveles del semáforo, de mejor (1) a peor (7). GREY (0) = sin datos.

    El valor numérico ES la gravedad: `worst` toma el mayor (GREY no empeora nada).

    1. MAX «Máxima Calidad»: aprovecha al máximo el equipo (4K HDR10/HDR10+ nativo en un panel 4K HDR,
       Atmos/TrueHD Atmos completo en una barra con techo, AC-3 5.1 en un 5.1 sin Atmos…).
    2. OPTIMAL «Óptimo»: formato nativo de buena calidad sin bloqueos (4K SDR, 5.1 directo, SRT listo).
    3. ACCEPTABLE «Aceptable»: funciona sin pérdida crítica (1080p en panel 4K, estéreo, núcleo DTS
       transcodificado, HDR con tone-mapping fuerte).
    4. FIXABLE «Solucionable»: hay un problema con arreglo rápido (cambiar a Audio #2, convertir con
       FFmpeg, descargar un .srt, renombrar el .srt, reformatear el disco).
    5. SUBOPTIMAL «Subóptimo» o «Mapeo Incorrecto»: calidad baja (720p en TV 4K, códec antiguo, HDR en un
       panel sin HDR) o canales cruzados (AAC/Opus 5.1 por el USB de Samsung). Mejor buscar otra versión.
    6. BLOCKED «Bloqueado» (en las tarjetas) / «No recomendado» (veredicto global): el equipo no
       soporta el códec (AV1 sin hardware, DV Perfil 5 sin HDR10, TrueHD/DTS sin pista secundaria).
    7. MISSING «Faltante»: no hay ninguna pista de audio o ningún subtítulo en el idioma necesario.

    Veredicto global (`Diagnosis.overall`): el eslabón más débil de Pantalla, Audio y Subtítulos, salvo la
    excepción de excelencia: si nada está por debajo de Óptimo y algo es Máxima Calidad → Máxima Calidad
    (y en Diagnóstico aparece la tarjeta «Me atrapaste, es cine»).
    """
    GREY = 0
    MAX = 1
    OPTIMAL = 2
    ACCEPTABLE = 3
    FIXABLE = 4
    SUBOPTIMAL = 5
    BLOCKED = 6
    MISSING = 7


LEVELS = (Level.MAX, Level.OPTIMAL, Level.ACCEPTABLE, Level.FIXABLE, Level.SUBOPTIMAL, Level.BLOCKED,
          Level.MISSING)
LEVEL_TEXT = {Level.GREY: "Sin datos", Level.MAX: "Máxima Calidad", Level.OPTIMAL: "Óptimo",
              Level.ACCEPTABLE: "Aceptable", Level.FIXABLE: "Solucionable", Level.SUBOPTIMAL: "Subóptimo",
              Level.BLOCKED: "Bloqueado", Level.MISSING: "Faltante"}
# Nombre completo de cada nivel (Preferencias y leyendas)
LEVEL_NAME = {**LEVEL_TEXT, Level.SUBOPTIMAL: "Subóptimo / Mapeo Incorrecto",
              Level.BLOCKED: "Bloqueado / No recomendado"}
MAPPING_TEXT = "Mapeo Incorrecto"
EXECUTIVE_TEXT = {**LEVEL_TEXT, Level.BLOCKED: "No recomendado", Level.GREY: "Datos incompletos"}
GOOD_LEVELS = (Level.MAX, Level.OPTIMAL)
NEEDS_SUBS = (Level.FIXABLE, Level.MISSING)                       # se arregla buscando un .srt


def worst(*levels: Level) -> Level:
    real = [lv for lv in levels if lv != Level.GREY]
    return Level(max(real)) if real else Level.GREY


def overall_level(*levels: Level) -> Level:
    """Eslabón más débil, con la excepción de excelencia (todo ≤ Óptimo y algo en Máxima Calidad)."""
    lv = worst(*levels)
    if lv in GOOD_LEVELS and Level.MAX in levels:
        return Level.MAX
    return lv


@dataclass
class Verdict:
    component: str
    level: Level = Level.GREY
    headline: str = ""
    action: str = ""
    details: list[str] = field(default_factory=list)
    tag: str = ""                 # etiqueta visible del nivel («Mapeo Incorrecto», «Óptimo»…)

    @property
    def label(self) -> str:
        return self.tag or LEVEL_TEXT[self.level]


@dataclass
class TrackStatus:
    label: str
    level: Level
    codec: str
    info: str
    verdict: str
    tag: str = ""

    @property
    def level_label(self) -> str:
        return self.tag or LEVEL_TEXT[self.level]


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
    main_language: str = ""          # idioma principal del audio (pista por defecto, sin comentarios)
    audio_compare: list["AudioComparison"] = field(default_factory=list)   # ¿convertir mejora? por idioma
    problem_tracks: list[int] = field(default_factory=list)  # Audio #N bloqueadas / mapeo / núcleo con pérdida

    @property
    def can_manage_audio(self) -> bool:
        """Mostrar «Convertir / Optimizar pistas de audio»: archivo local con alguna pista problemática
        (aunque haya otra compatible) o con 2+ pistas (para quitar idiomas que no se usan)."""
        r = self.report
        return r.source == "file" and bool(r.audios) and (bool(self.problem_tracks) or len(r.audios) >= 2)

    @property
    def verdicts(self) -> tuple[Verdict, Verdict, Verdict]:
        return self.tv, self.audio, self.subs

    @property
    def overall(self) -> Level:
        """Veredicto global: el eslabón más débil, o Máxima Calidad por la excepción de excelencia."""
        return overall_level(*(v.level for v in self.verdicts))

    @property
    def overall_text(self) -> str:
        lv = self.overall
        if lv == Level.SUBOPTIMAL and any(v.level == lv and v.tag == MAPPING_TEXT for v in self.verdicts):
            return MAPPING_TEXT
        return EXECUTIVE_TEXT[lv]

    @property
    def perfect(self) -> bool:
        """Nada por debajo de Óptimo en Pantalla, Audio y Subtítulos."""
        return all(v.level in GOOD_LEVELS for v in self.verdicts)

    @property
    def golden(self) -> bool:
        """Excepción de excelencia → tarjeta «Me atrapaste, es cine»."""
        return self.overall == Level.MAX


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
        lv.append(Level.OPTIMAL)
        d.append(f"✓ {clabel}: compatible nativo con {disp.name}.")
        if v.codec == "AVC" and (v.height or 0) <= 1100 and (is_player or (disp.panel and disp.panel[0] >= 3800)):
            d.append(f"⚠ {clabel} en 1080p: compatible, pero no aprovecha la resolución 4K.")
    elif v.codec == "AV1":
        lv.append(Level.BLOCKED)
        d.append(f"✗ AV1: {disp.name} no tiene decodificador AV1 por hardware. No se reproducirá o irá a saltos.")
        vd.action = "Busca una versión en HEVC (x265 / H.265)."
    elif v.codec in ("MPEG2", "VC1", "MPEG4", "VP8", "VP9"):
        lv.append(Level.SUBOPTIMAL)
        d.append(f"⚠ {clabel}: formato antiguo o poco soportado; puede fallar o verse con calidad limitada.")
    elif v.codec:
        lv.append(Level.BLOCKED)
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
                lv.append(Level.ACCEPTABLE)
                d.append(f"• {w}x{h} ({ar}): Full HD, se escalará a 4K: buena, pero no es 4K nativo.")
        else:
            lv.append(Level.SUBOPTIMAL if not panel or panel[0] >= 1900 else Level.ACCEPTABLE)
            if panel and panel[0] >= 3800:
                d.append(f"⚠ {w}x{h}: definición baja para un panel 4K; se verá suave.")
            else:
                d.append(f"⚠ {w}x{h}: menos de 1080p; busca una versión Full HD o superior.")
    else:
        d.append("? Resolución no indicada.")

    fps = _fps(v.frame_rate)
    if fps and fps > disp.max_fps + 1:
        lv.append(Level.BLOCKED)
        d.append(f"✗ {fps:.0f} fps supera el máximo de {disp.max_fps} Hz: se reproducirá con saltos o a menos cuadros.")

    # --- HDR / Dolby Vision ---
    hdr_label, extra, hlv = "SDR", "", Level.OPTIMAL
    hdr_full = True          # False si el panel tiene que recortar fuerte el brillo HDR
    p = v.dv_profile
    has_base = v.dv_compat == "hdr10" or (v.dv_compat == "" and (v.hdr10 or v.transfer == "PQ"))
    hdr_path = False   # True -> evaluar como HDR10/HDR10+ más abajo
    if v.is_dolby_vision:
        pname = f"Perfil {p}" if p and p > 0 else "perfil no indicado"
        if disp.dolby_vision and (p in (5, 8, 9, 10, -1, None) or p == 4):
            hlv, hdr_label = Level.OPTIMAL, "Dolby Vision"
            extra = pname
            d.append(f"✓ Dolby Vision {pname}: {disp.name} lo decodifica de forma nativa.")
            if is_player:
                d.append("• Requiere que tu TV también acepte Dolby Vision; si no (p. ej. Samsung), el reproductor "
                         "usará la capa HDR10 cuando exista. Con Perfil 5 sin TV Dolby Vision verías colores alterados.")
        elif p == 5:
            hlv, hdr_label = Level.BLOCKED, "Dolby Vision Perfil 5"
            d.append(f"✗ Dolby Vision Perfil 5 (sin capa base HDR10): {disp.name} no tiene Dolby Vision y este perfil "
                     "no trae respaldo HDR10. Se verá con colores alterados (tonos verdes/morados).")
            vd.action = "Busca otra versión en HDR10, HDR10+ o Dolby Vision Perfil 8 (híbrido DV+HDR10)."
        elif p == 7 or has_base or v.dv_compat == "hdr10":
            hdr_path = True
            extra = f"Perfil híbrido DV+{'HDR10+' if v.hdr10plus else 'HDR10'}" if p and p > 0 else "DV + HDR10"
            d.append(f"✓ Dolby Vision {pname} + HDR10 compatible: {disp.name} no usa la capa Dolby Vision, pero leerá "
                     "automáticamente la capa base HDR10 incluida en el archivo, manteniendo el brillo y color HDR.")
        elif v.dv_compat == "sdr":
            hlv, hdr_label = Level.ACCEPTABLE, "SDR"
            d.append("⚠ Dolby Vision con capa base SDR: se mostrará la versión SDR (sin HDR).")
        elif v.dv_compat == "hlg":
            hdr_path = True
            hdr_label = "HLG"
        else:
            hlv, hdr_label = Level.SUBOPTIMAL, f"Dolby Vision ({pname})"
            d.append("⚠ Dolby Vision sin capa base HDR10 identificada. Si es Perfil 5, se verá con colores alterados.")
    elif v.hdr10plus or v.hdr10 or v.transfer == "PQ" or v.hlg:
        hdr_path = True

    if hdr_path:
        hdr_label = "HLG" if (v.hlg and not v.hdr10) else ("HDR10+" if v.hdr10plus else "HDR10")
        peak = _peak_nits(v)
        q = disp.hdr_quality
        if not disp.hdr10 or q == "none":
            hlv = Level.SUBOPTIMAL
            d.append(f"⚠ {hdr_label}: {disp.name} no tiene HDR. Perderá el rango dinámico (colores más apagados o "
                     "lavados); una versión SDR se vería igual o mejor.")
        elif q == "bright_limited" and peak and disp.hdr_nits_limit and peak > disp.hdr_nits_limit:
            hlv = Level.ACCEPTABLE
            hdr_full = False
            nits = f"~{disp.panel_nits} nits" if disp.panel_nits else "brillo limitado"
            d.append(f"⚠ {hdr_label} masterizado a {peak:g} nits: el panel ({nits}) hará tone-mapping fuerte y la "
                     "imagen puede verse oscura. Sube «Brillo de sombras/Contraste» o prefiere versiones SDR.")
        elif q == "no_local_dimming":
            hlv = Level.OPTIMAL
            d.append(f"• {hdr_label}: compatible, pero un panel sin atenuación local muestra el HDR con negros "
                     "grisáceos y brillo limitado.")
        else:
            hlv = Level.OPTIMAL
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
        if disp.hdr10 and disp.hdr_quality != "none":
            bits = f"{v.bit_depth}-bit" if v.bit_depth else "8-bit"
            d.append(f"• SDR ({bits} / BT.709): imagen correcta, pero no aprovecha el HDR del equipo.")
        else:
            d.append("✓ SDR: adecuado para este panel.")
    lv.append(hlv)
    hdr_shown = hlv == Level.OPTIMAL and hdr_label != "SDR" and hdr_full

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
        mark = "✗" if lvl >= Level.BLOCKED else "⚠"
        d.append(f"{mark} Bitrate {br / 1000:.0f} Mb/s supera lo que {disp.name} maneja con fluidez "
                 f"(~{disp.max_bitrate_mbps:g} Mb/s por USB 2.0): habrá cortes o lentitud.")
    elif br and br > 90_000:
        d.append(f"• Bitrate muy alto ({br / 1000:.0f} Mb/s, típico de REMUX): usa un SSD, no una memoria USB lenta.")

    # --- Sistema de archivos ---
    fs = (rep.filesystem or "").upper()
    if fs and fs not in disp.filesystems:
        lv.append(Level.FIXABLE)
        d.append(f"⚠ Tu disco está en {fs}. {disp.fs_note or 'Formato de disco no compatible.'}")
    elif disp.fs_note and not fs:
        d.append(f"• {disp.fs_note}")
    if "FAT32" in disp.filesystems and len(disp.filesystems) == 1 and (rep.size_bytes or 0) > 4 * 1024 ** 3:
        lv.append(Level.SUBOPTIMAL)
        d.append("⚠ El archivo pesa más de 4 GB: no cabe en un disco FAT32 (el único que este equipo lee nativo).")
    for n in disp.notes:
        d.append(f"• {n}")

    vd.level = worst(*lv) if lv else Level.GREY
    # ¿Aprovecha las capacidades del equipo? → Máxima Calidad
    if vd.level == Level.OPTIMAL and w and h:
        panel = disp.panel
        if panel is None:
            full_res = w >= 3800
        elif panel[0] >= 3800:
            full_res = w >= 3800
        else:                                    # panel HD: basta con cubrirlo sin pasarse a 4K
            full_res = (w >= panel[0] - 10 or h >= panel[1] - 10) and w < 3800
        has_hdr = disp.hdr10 and disp.hdr_quality != "none"
        uses_range = hdr_shown if has_hdr else hdr_label == "SDR"
        if full_res and uses_range:
            vd.level = Level.MAX
    quality = vd.label
    bracket = f" [{extra}]" if extra else ""
    if v.is_dolby_vision and p == 5 and hlv == Level.BLOCKED:
        vd.headline = f"{res} Dolby Vision Perfil 5 — Colores alterados".strip()
    else:
        vd.headline = f"{res} {hdr_label}{bracket} — {quality}".strip()
    if not vd.action:
        vd.action = {Level.MAX: "Reproduce directo: aprovecha al máximo tu pantalla.",
                     Level.OPTIMAL: "Reproduce directo.",
                     Level.ACCEPTABLE: "Reproduce directo, sin aprovechar todo el equipo.",
                     Level.FIXABLE: "Se arregla fácil: revisa los avisos.",
                     Level.SUBOPTIMAL: "Se puede ver, pero conviene buscar una versión mejor.",
                     Level.BLOCKED: "Busca otra versión del archivo."}.get(vd.level, "")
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
    ch: int = 0             # canales que de verdad se aprovechan (2 si hay downmix a estéreo)

    @property
    def ok(self) -> bool:
        """La pista suena (aunque sea con el mapeo cruzado)."""
        return Level.MAX <= self.level <= Level.SUBOPTIMAL

    @property
    def tag(self) -> str:
        return MAPPING_TEXT if self.risk else LEVEL_TEXT[self.level]


ARC_SAFE = {"EAC3", "AC3", "PCM"}
MODE_930_ATMOS = "Barra en modo Standard: decodifica Atmos nativo con los 9.1.4 canales reales."
MODE_SURR = "Barra en modo Adaptive Sound o Surround para simular altura en el techo."
_ROUTE_SCORE = {Level.MAX: 6, Level.OPTIMAL: 5, Level.ACCEPTABLE: 4, Level.FIXABLE: 3, Level.SUBOPTIMAL: 2,
                Level.GREY: 1, Level.BLOCKED: 0, Level.MISSING: 0}
_COMMENTARY_RE = re.compile(r"comment|comentario|commentaire|kommentar|director'?s|audiodescrip|"
                            r"audio description|descriptive", re.I)


def _rscore(r: Route) -> int:
    return _ROUTE_SCORE[r.level]


def is_commentary(a: AudioTrack) -> bool:
    """Pista de comentario / audiodescripción: nunca cuenta como pista principal de la película."""
    return bool(_COMMENTARY_RE.search(a.title or ""))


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
            return Route(Level.BLOCKED, f"{disp.name} no puede reproducir {name}: la pista quedará muda.")
        if ch > 2:
            if a.atmos and disp.speakers_atmos:
                return Route(Level.MAX, f"Atmos en los altavoces {disp.speakers} del TV (altura virtual).",
                             delivered="altavoces del TV", ch=ch)
            return Route(Level.ACCEPTABLE, "El TV mezclará los canales a estéreo (downmix); las voces podrían sonar "
                                     "bajas frente a los efectos.", delivered="estéreo", ch=2)
        return Route(Level.OPTIMAL, f"Estéreo directo en los altavoces {disp.speakers}.", delivered="estéreo", ch=2)

    # ---------------- Con barra: ¿qué deja pasar la fuente? ----------------
    via_arc = False
    pmap = dict(disp.passthrough)
    if disp.direct_to_bar and not bar.hdmi_in:
        via_arc = True   # la barra no tiene HDMI IN: el reproductor va al TV y el TV la manda por ARC
        pmap = {c: v for c, v in pmap.items() if c in ARC_SAFE}
    if bar.arc_only:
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
                return Route(Level.SUBOPTIMAL, "Riesgo de mapeo: el reproductor USB de Samsung suele mandar las "
                                               "voces del canal central al parlante derecho.", MODE_SURR, "PCM",
                             risk=True, ch=ch)
            p = Pass.PASS
        else:
            p = Pass.BLOCK

    if p == Pass.BLOCK:
        src = "El USB del TV Samsung" if disp.samsung_usb else disp.name
        why = " (la barra no tiene HDMI IN y el ARC no transporta este formato)" if via_arc and disp.direct_to_bar else ""
        return Route(Level.BLOCKED, f"{src} bloquea {name}{why}: quedará muda.")
    if p == Pass.CORE:
        delivered_codec = "CORE"
        delivered_atmos = False
        delivered_ch = min(delivered_ch, 6)

    # ---------------- ¿Qué hace la barra con lo que llega? ----------------
    if bar.arc_only:      # Sony HT-S20R y similares: solo AC-3 / PCM 2.0
        short = bar.name.split("(")[0].replace("Sony Teatro en Casa", "").strip() or bar.name
        if delivered_codec == "AC3" and delivered_ch >= 6:
            return Route(Level.MAX, f"Aprovecha al 100% los 5.1 canales reales de tu {bar.name.split('(')[0].strip()}, "
                                     "incluyendo altavoces traseros y canal central.", delivered="AC-3 5.1", ch=6)
        if delivered_codec == "EAC3":
            return Route(Level.OPTIMAL, f"El {short} no tiene canales de techo Atmos ni decodifica E-AC-3 nativo; "
                                     "asegúrate de configurar la salida digital del TV en «Automático» para que el "
                                     "TV lo convierta a Dolby Digital AC-3 5.1.", delivered="AC-3 5.1 (vía TV)",
                         ch=min(delivered_ch, 6))
        if delivered_codec == "CORE":
            return Route(Level.ACCEPTABLE, f"{disp.name} transcodifica {name}; llega con pérdida a la barra.", core=True,
                         ch=delivered_ch)
        if delivered_codec in ("PCM", "AC3"):
            return Route(Level.ACCEPTABLE, "Llega en estéreo (PCM 2.0): sin altavoces traseros ni canal central reales. Usa el "
                                     "modo de sonido envolvente de la barra.", delivered="PCM 2.0", ch=2)
        return Route(Level.BLOCKED, f"El {short} no decodifica {name}.")

    if delivered_codec not in bar.accepts and delivered_codec != "CORE":
        return Route(Level.BLOCKED, f"{bar.name} no decodifica {name}.")

    eff = min(delivered_ch, 8)
    max_codec = bar.atmos and ((delivered_atmos and delivered_codec in ("EAC3", "TRUEHD")) or
                               (delivered_codec == "DTSX" and bar.dtsx))
    if bar.layout == "9.1.4":
        if max_codec:
            what = "TrueHD Atmos sin pérdida" if delivered_codec == "TRUEHD" else \
                "DTS:X" if delivered_codec == "DTSX" else "Dolby Atmos"
            return Route(Level.MAX, f"Máximo provecho 9.1.4: {what} con voces centradas, altavoces traseros y sonido real "
                                     "desde el techo.", MODE_930_ATMOS, "bitstream", ch=eff)
        if delivered_codec == "CORE":
            return Route(Level.ACCEPTABLE, f"{disp.name} transcodifica {name}: llega sin Atmos/sin pérdida. Altavoces "
                                        "traseros activos, techo simulado.", MODE_SURR, core=True, ch=eff)
        if delivered_ch >= 6:
            return Route(Level.OPTIMAL, "Envolvente 5.1/7.1: altavoces traseros activos y voces centradas; la altura del "
                                     "techo es simulada.", MODE_SURR, ch=eff)
        return Route(Level.ACCEPTABLE, "Solo estéreo: no activa los altavoces traseros ni el techo.", "Modo Surround para expandir.",
                     ch=2)

    if bar.layout == "3.1.2":
        if max_codec:
            return Route(Level.MAX, "Aprovecha al máximo los 3.1.2 canales (voces en canal central + efectos de "
                                     "techo reales).", "Modo Standard.", "bitstream", ch=eff)
        if delivered_codec == "CORE":
            return Route(Level.ACCEPTABLE, f"{disp.name} transcodifica {name}: llega con pérdida y sin Atmos. Usa el canal "
                                        "central para voces claras (modo Surround/Adaptive para el techo).", MODE_SURR,
                         core=True, ch=eff)
        if delivered_ch >= 6:
            return Route(Level.OPTIMAL, "Usa el canal central para voces claras, pero no activa los canales de techo "
                                     "nativos (usar modo Surround/Adaptive).", MODE_SURR, ch=eff)
        return Route(Level.ACCEPTABLE, "Solo estéreo: sin canal central dedicado ni techo.", "Modo Surround.", ch=2)

    # Barra genérica
    if max_codec:
        return Route(Level.MAX, "Máximo provecho del sistema de audio.", ch=eff)
    if delivered_codec == "CORE":
        return Route(Level.ACCEPTABLE, f"{disp.name} transcodifica {name}: llega con pérdida.", core=True, ch=eff)
    return Route(Level.OPTIMAL, "Compatible sin aprovechar todos los canales.", ch=eff)


def _lang_pref(a: AudioTrack) -> int:
    return 2 if a.language in ("en", "es-419") else 1 if is_spanish(a.language) else 0


def _convert_target(disp: DisplayProfile, bar: AudioSystemProfile) -> tuple[str, str]:
    if not bar.is_none:
        return bar.convert_codec, bar.convert_bitrate
    return ("ac3", "640k") if disp.prefer_ac3 else ("eac3", "768k")


def _quality(r: Route) -> tuple[int, int]:
    """Para comparar la pista elegida con la conversión: (nivel, canales aprovechados).
    Un núcleo DTS transcodificado ya es Aceptable (con pérdida): convertirlo a 5.1 sí lo mejora."""
    return (_rscore(r), r.ch)


def evaluate_audio(rep: MediaReport, disp: DisplayProfile, bar: AudioSystemProfile, diag: Diagnosis) -> Verdict:
    vd = Verdict(bar.name if not bar.is_none else f"Audio · {disp.name}")
    tracks = rep.audios
    if not tracks:
        vd.level = Level.MISSING
        vd.headline = "Sin pistas de audio"
        vd.details.append("No se encontró ninguna pista de audio." +
                          (" El texto pegado parece cortado." if rep.truncated else ""))
        return vd

    routes = {a.index: route_track(a, disp, bar) for a in tracks}
    for a in tracks:
        r = routes[a.index]
        flags = [x for x in ("por defecto" if a.default else "", "forzada" if a.forced else "") if x]
        info = " · ".join(x for x in [a.channels_label if a.channels else "", language_label(a.language),
                                      a.title, ", ".join(flags)] if x)
        msg = r.msg + (" Es un comentario: no es la banda sonora principal." if is_commentary(a) and r.ok else "")
        diag.audio_tracks.append(TrackStatus(f"Audio #{a.index}", r.level, audio_label(a.codec, a.atmos), info, msg,
                                             tag=r.tag))

    def key(a: AudioTrack):
        r = routes[a.index]
        return (_rscore(r), not r.core, a.atmos, r.ch, a.channels or 0, _lang_pref(a))

    # Idioma principal: la pista por defecto que no sea un comentario (o la primera que no lo sea).
    film = [a for a in tracks if not is_commentary(a)] or tracks
    primary = next((a for a in film if a.default), film[0])
    diag.main_language = primary.language
    same = [a for a in tracks if same_language(a.language, primary.language)]
    main = [a for a in same if not is_commentary(a)] or same
    comments = [a for a in same if a not in main]
    others = [a for a in tracks if a not in same]
    prim_desc = f"Audio #{primary.index} ({_cname(primary)})"
    lang_p = language_label(primary.language)

    best_main = max((a for a in main if routes[a.index].ok), key=key, default=None)
    best_comment = max((a for a in comments if routes[a.index].ok), key=key, default=None)
    chosen: Optional[AudioTrack] = None          # pista que se recomienda escuchar
    cur_q = (-1, 0)                              # calidad actual del idioma principal (para la conversión)
    primary_headline = False

    if best_main is not None:
        chosen = best_main
        rb = routes[chosen.index]
        vd.level, vd.tag = rb.level, rb.tag
        cur_q = _quality(rb)
        if chosen is primary:
            primary_headline = True
            vd.action = "Reproduce directo: no hay que cambiar de pista."
        else:
            vd.headline = f"Cambiar a Audio #{chosen.index} [{_cname(chosen)}] en el reproductor"
            if not routes[primary.index].ok:
                vd.level, vd.tag = Level.FIXABLE, ""          # se arregla cambiando de pista
                vd.action = (f"{prim_desc} será ignorado, pero este archivo YA INCLUYE Audio #{chosen.index} "
                             f"({_cname(chosen)}). Solo cambia a la Pista {chosen.index} en el menú de audio; no "
                             "necesitas convertir ni descargar otra versión.")
            else:
                vd.action = (f"{prim_desc} es la pista por defecto, pero Audio #{chosen.index} rinde más en este "
                             "equipo. Selecciónala en el menú de audio.")
        vd.details.append(rb.msg)
        if rb.mode:
            vd.details.append(rb.mode)
        # ¿Pierde calidad frente a otra pista (bloqueada) del mismo idioma?
        lost_atmos = [a for a in main if a.atmos and not chosen.atmos and not routes[a.index].ok
                      and (bar.atmos or (bar.is_none and disp.speakers_atmos))]
        if lost_atmos and vd.level < Level.FIXABLE:
            vd.level, vd.tag = Level.FIXABLE, ""
            vd.details.append(f"⚠ Audio #{lost_atmos[0].index} ({_cname(lost_atmos[0])}) trae Atmos pero queda muda en "
                              "esta combinación: con la pista compatible pierdes los canales de altura.")
    elif best_comment is not None:
        chosen = best_comment
        vd.level = Level.FIXABLE
        vd.headline = (f"En {lang_p}: {prim_desc} quedará muda — solo suena el comentario "
                       f"(Audio #{chosen.index}, {_cname(chosen)})")
        vd.action = (f"Audio #{chosen.index} es un comentario, no la banda sonora de la película. Convierte {prim_desc} "
                     "a un formato compatible para escucharla completa.")
        vd.details.append(routes[chosen.index].msg)
    else:
        good_other = max([a for a in others if routes[a.index].ok], key=key, default=None)
        if good_other:
            vd.level = Level.FIXABLE
            lang_o = language_label(good_other.language)
            vd.headline = f"En {lang_p}: {prim_desc} quedará muda — compatible solo en {lang_o} (Audio #{good_other.index})"
            vd.action = (f"Si te sirve {lang_o}, cambia a la Pista {good_other.index}. Para escuchar en {lang_p} hay "
                         "que convertir el audio.")
            vd.details.append(routes[good_other.index].msg)
        else:
            vd.level = Level.BLOCKED
            vd.headline = f"{prim_desc} bloqueada — sin pista compatible"
            vd.action = routes[primary.index].msg + " El archivo no trae otra pista que funcione en esta combinación."

    # --- Conversión: ¿convertir la mejor pista del idioma principal mejoraría lo que se escucha? ---
    codec, bitrate = _convert_target(disp, bar)
    src_pool = sorted(main, key=lambda a: (a.codec == "TRUEHD" or a.codec in DTS_FAMILY or a.codec == "FLAC",
                                           a.channels or 0), reverse=True)
    src = src_pool[0] if src_pool else primary
    hyp = AudioTrack(index=0, codec=codec.upper(), channels=6 if (src.channels or 6) >= 6 else 2,
                     language=src.language)
    hroute = route_track(hyp, disp, bar)
    if hroute.ok and not hroute.risk and _quality(hroute) > cur_q and src.codec not in ("", "?"):
        diag.can_convert = True
        diag.convert_track = src
        diag.convert_codec, diag.convert_bitrate = codec, bitrate
        ch_txt = "5.1" if hyp.channels == 6 else "2.0"
        cname = "AC-3 (Dolby Digital)" if codec == "ac3" else "E-AC-3 (Dolby Digital Plus)"
        diag.convert_reason = (f"Convertir Audio #{src.index} ({_cname(src)}) a {cname} {ch_txt} @ {bitrate.replace('k', ' kb/s')} "
                               f"→ {hroute.tag.lower()}: {hroute.msg}")
        # La pista elegida pierde calidad frente a una bloqueada que se puede rescatar → Solucionable
        if chosen is not None and src is not chosen and not routes[src.index].ok and vd.level < Level.FIXABLE:
            vd.level, vd.tag = Level.FIXABLE, ""
            vd.details.append(f"⚠ Audio #{src.index} ({_cname(src)}) queda muda y tiene más calidad que "
                              f"Audio #{chosen.index}: conviértela para escucharla en {ch_txt}.")
        if rep.source != "file":
            vd.details.append("Antes de descargar: busca un release con pista "
                              + ("AC-3 (DD 5.1)" if codec == "ac3" else "E-AC-3 (DDP) o AC-3 (DD 5.1)")
                              + ", o descárgalo y conviértelo luego en la pestaña «Archivo Local».")
    if primary_headline:
        vd.headline = f"Audio #{chosen.index} [{_cname(chosen)}] — {vd.label}"

    # --- Comparador: ¿convertir la pista bloqueada mejora frente a la compatible del mismo idioma? ---
    diag.problem_tracks = [a.index for a in tracks if is_problem(routes[a.index])]
    diag.audio_compare = compare_all(rep, disp, bar, routes)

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


# --------------------------------------------------------------------------- #
#  Comparador de calidad: convertir vs. usar la pista compatible que ya trae el archivo
# --------------------------------------------------------------------------- #
LOSSLESS = {"TRUEHD", "DTSHD_MA", "DTSX", "FLAC", "PCM"}
_HIGH_SOURCE = LOSSLESS | {"DTS", "DTSHD_HRA", "DTS_ES", "DTS_EXPRESS"}     # vale la pena convertirlas
_CODEC_NAME = {"eac3": "E-AC-3", "ac3": "AC-3"}


def is_problem(r: Route) -> bool:
    """Bloqueada, con mapeo incorrecto o transcodificada con pérdida por el equipo."""
    return not r.ok or r.risk or r.core


def _kbps(v: str | float | None) -> float:
    try:
        return float(str(v).lower().rstrip("k")) if v else 0.0
    except ValueError:
        return 0.0


@dataclass
class AudioComparison:
    """Veredicto comparativo para una pista problemática de un idioma."""
    source: AudioTrack                    # pista bloqueada / mal mapeada de más calidad
    alternative: Optional[AudioTrack]     # mejor pista compatible del mismo idioma (None = no hay)
    improves: bool                        # convertir mejora frente a la alternativa
    message: str
    codec: str = "eac3"
    bitrate: str = "768k"

    @property
    def needed(self) -> bool:
        return self.alternative is None

    @property
    def recommended(self) -> bool:
        return self.improves or self.needed

    @property
    def level(self) -> Level:
        return Level.OPTIMAL if self.recommended else Level.FIXABLE

    @property
    def mark(self) -> str:
        return ("✓ Sí mejora la calidad (recomendado convertir)" if self.improves else
                "Conversión necesaria" if self.needed else "✗ No mejora la calidad")


def _alt_key(a: AudioTrack, r: Route) -> tuple:
    return (_rscore(r), r.ch, a.atmos, a.codec in LOSSLESS, a.codec == "EAC3", a.bitrate_kbps or 0)


def _src_key(a: AudioTrack) -> tuple:
    return (a.codec in LOSSLESS, a.codec in _HIGH_SOURCE, a.atmos, a.channels or 0, a.bitrate_kbps or 0)


def _target_for(src: AudioTrack, codec: str) -> AudioTrack:
    return AudioTrack(index=0, codec=codec.upper(), channels=6 if (src.channels or 6) >= 6 else 2,
                      language=src.language)


def compare_conversion(src: AudioTrack, alt: Optional[AudioTrack], routes: dict, disp: DisplayProfile,
                       bar: AudioSystemProfile, codec: Optional[str] = None,
                       bitrate: Optional[str] = None) -> AudioComparison:
    """¿Convertir `src` (TrueHD/DTS/AAC 5.1 problemático) a E-AC-3/AC-3 mejora frente a `alt`, la mejor
    pista compatible que el archivo ya trae en el mismo idioma?"""
    dcodec, dbr = _convert_target(disp, bar)
    codec, bitrate = codec or dcodec, bitrate or dbr
    hyp = _target_for(src, codec)
    hr = route_track(hyp, disp, bar)
    tname = f"{_CODEC_NAME[codec]} {'5.1' if hyp.channels == 6 else '2.0'}"
    sdesc = f"Audio #{src.index} ({_cname(src)})"
    lang = language_label(src.language)

    def out(improves: bool, msg: str) -> AudioComparison:
        return AudioComparison(src, alt, improves, msg, codec, bitrate)

    if alt is None:
        if not hr.ok or hr.risk:
            return out(False, f"{sdesc} no tiene arreglo en este equipo: ni convertida a {tname} sonaría bien.")
        return out(False, f"Sin pista alternativa compatible en {lang}: convertir {sdesc} a {tname} es "
                          "necesario para tener audio en ese idioma.")

    ar = routes[alt.index]
    adesc = f"Audio #{alt.index} ({_cname(alt)})"
    keep_alt = (f"Conserva Audio #{alt.index} y elimina las pistas sobrantes para ahorrar espacio.")
    if not hr.ok or hr.risk:
        return out(False, f"Convertir {sdesc} no sirve en este equipo. {keep_alt}")
    # E-AC-3 Atmos (JOC) o 7.1: FFmpeg solo genera 5.1 sin Atmos
    if (alt.atmos and ar.level == Level.MAX) or ((alt.channels or 0) > 6 and ar.ch > hr.ch):
        return out(False, f"No conviene convertir Audio #{src.index}: FFmpeg solo genera {_CODEC_NAME[codec]} 5.1 "
                          f"sin Atmos, por lo que perderías calidad/canales frente a Audio #{alt.index} "
                          f"({_cname(alt)}). {keep_alt}")
    max_fmt = codec == "ac3" and alt.codec == "AC3" and _kbps(alt.bitrate_kbps or 640) >= _kbps(bitrate) - 32
    if max_fmt and ar.ch >= hr.ch:
        return out(False, f"Sin mejora de calidad: Audio #{alt.index} ya está en el formato máximo de tu equipo "
                          f"(AC-3 {'5.1' if ar.ch >= 6 else '2.0'}). Puedes conservar Audio #{alt.index} como "
                          f"principal y eliminar Audio #{src.index} + idiomas extra para reducir peso.")
    worse = (f"Sin mejora de calidad: {adesc} ya rinde igual o mejor que una conversión a {tname}. "
             f"Puedes conservarla como principal y eliminar Audio #{src.index} para reducir peso.")
    if _rscore(hr) < _rscore(ar) or (alt.codec in LOSSLESS and ar.ok and not ar.core):
        return out(False, worse)
    better = (f"Convertir {sdesc} a {tname} mejora la calidad y fidelidad frente a {adesc} y permite "
              "dejarla como pista principal por defecto.")
    if ar.ch < hr.ch:                                       # la compatible es estéreo / downmix
        return out(True, better)
    if src.codec not in _HIGH_SOURCE:                       # AAC/Opus 5.1: recodificar no gana fidelidad
        return out(False, worse.replace("ya rinde igual o mejor que una conversión",
                                        "ya es 5.1 compatible; recodificar una pista con pérdida no la mejora,"
                                        " igual que una conversión"))
    if alt.codec == "AC3":
        if codec == "eac3":
            return out(True, better)
        return out((alt.bitrate_kbps or 640) < _kbps(bitrate) - 32, better if (alt.bitrate_kbps or 640) <
                   _kbps(bitrate) - 32 else worse)
    if alt.codec == "EAC3":
        gain = (alt.bitrate_kbps or 768) < _kbps(bitrate) - 64
        return out(gain, better if gain else worse)
    if _rscore(hr) > _rscore(ar) or alt.codec in ("AAC", "OPUS", "MP3", "VORBIS"):
        return out(True, better)
    return out(False, worse)


def _groups(tracks: list[AudioTrack]) -> dict[str, list[AudioTrack]]:
    g: dict[str, list[AudioTrack]] = {}
    for a in tracks:
        g.setdefault(language_family(a.language), []).append(a)
    return g


def _group_plan(group: list[AudioTrack], routes: dict, disp, bar, codec=None, bitrate=None):
    """(fuente a convertir, alternativa compatible, comparación) para un idioma."""
    film = [a for a in group if not is_commentary(a)]
    goods = [a for a in film if routes[a.index].ok and not routes[a.index].risk and not routes[a.index].core]
    alt = max(goods, key=lambda a: _alt_key(a, routes[a.index]), default=None)
    probs = sorted((a for a in film if is_problem(routes[a.index])), key=_src_key, reverse=True)
    if not probs:
        return None, alt, None
    src = probs[0]
    if alt is None:                     # un núcleo DTS que llega con pérdida igual sirve de alternativa
        okish = [a for a in film if a is not src and routes[a.index].ok and not routes[a.index].risk]
        alt = max(okish, key=lambda a: _alt_key(a, routes[a.index]), default=None)
    return src, alt, compare_conversion(src, alt, routes, disp, bar, codec, bitrate)


def compare_all(rep: MediaReport, disp: DisplayProfile, bar: AudioSystemProfile, routes: Optional[dict] = None,
                codec: Optional[str] = None, bitrate: Optional[str] = None) -> list[AudioComparison]:
    """Una comparación por idioma que tenga alguna pista problemática (sin contar comentarios)."""
    routes = routes or {a.index: route_track(a, disp, bar) for a in rep.audios}
    out = []
    for group in _groups(rep.audios).values():
        _src, _alt, cmp = _group_plan(group, routes, disp, bar, codec, bitrate)
        if cmp:
            out.append(cmp)
    out.sort(key=lambda c: c.source.index)
    return out


PLAN_SMART, PLAN_PREFERRED, PLAN_MAIN, PLAN_ALL = "smart", "preferred", "main", "all"


def main_track(tracks: list[AudioTrack]) -> Optional[AudioTrack]:
    film = [a for a in tracks if not is_commentary(a)] or tracks
    return next((a for a in film if a.default), film[0]) if film else None


def suggest_audio_plan(rep: MediaReport, disp: DisplayProfile, bar: AudioSystemProfile,
                       preferred: list[str] | tuple[str, ...], mode: str = PLAN_SMART,
                       codec: Optional[str] = None, bitrate: Optional[str] = None) -> tuple[dict[int, str], Optional[int]]:
    """Acción por pista (Audio #N → convert/copy/drop) y la pista que queda por defecto.

    smart      idiomas preferidos + idioma principal; el resto se elimina (al abrir el gestor).
    preferred  solo los idiomas preferidos («Solo Inglés + Español»).
    main       solo la mejor pista del idioma principal.
    all        todo intacto.
    En cada idioma conservado se aplica el comparador: si convertir mejora (o es la única forma de tener
    audio), se convierte y se elimina la compatible redundante; si no, se elimina la bloqueada."""
    tracks = rep.audios
    if not tracks:
        return {}, None
    routes = {a.index: route_track(a, disp, bar) for a in tracks}
    primary = main_track(tracks)
    main_lang = primary.language if primary else "und"
    if mode == PLAN_ALL:
        return {a.index: ACTION_COPY for a in tracks}, primary.index if primary else tracks[0].index

    def keep(a: AudioTrack) -> bool:
        if mode == PLAN_MAIN:
            return same_language(a.language, main_lang)
        pref = language_matches(a.language, preferred) or a.language == "und"
        return pref if mode == PLAN_PREFERRED else pref or same_language(a.language, main_lang)

    actions = {a.index: ACTION_COPY if keep(a) else ACTION_DROP for a in tracks}
    results: dict[str, AudioTrack] = {}
    for fam, group in _groups([a for a in tracks if actions[a.index] != ACTION_DROP]).items():
        src, alt, cmp = _group_plan(group, routes, disp, bar, codec, bitrate)
        result = alt
        if cmp is not None:
            fixable = cmp.recommended and "no tiene arreglo" not in cmp.message
            if fixable:
                actions[src.index] = ACTION_CONVERT
                result = src
                if alt is not None:
                    actions[alt.index] = ACTION_DROP          # la compatible queda redundante
            elif alt is not None:
                actions[src.index] = ACTION_DROP
        if result is not None:     # otras bloqueadas del mismo idioma ya no aportan nada
            for a in group:
                if a is not result and not routes[a.index].ok and actions[a.index] == ACTION_COPY:
                    actions[a.index] = ACTION_DROP
        if mode == PLAN_MAIN:
            best = result or max(group, key=lambda a: _alt_key(a, routes[a.index]))
            for a in group:
                if a is not best:
                    actions[a.index] = ACTION_DROP
            result = best
        if result is not None:
            results[fam] = result

    main_res = results.get(language_family(main_lang))
    if main_res is None and results:
        pref_order = [results[f] for f in (language_family(p) for p in preferred) if f in results]
        main_res = pref_order[0] if pref_order else next(iter(results.values()))
    default = main_res.index if main_res else next((a.index for a in tracks if actions[a.index] != ACTION_DROP),
                                                   None)
    return actions, default


def _language_notes(rep: MediaReport, routes: dict, diag: Diagnosis) -> None:
    notes = diag.language_notes
    langs = {a.language for a in rep.audios}

    def summary(pred, label: str) -> None:
        tr = [a for a in rep.audios if pred(a.language)]
        if not tr:
            return
        ok = [a for a in tr if routes[a.index].ok]
        if ok:
            b = max(ok, key=lambda a: (not is_commentary(a), _rscore(routes[a.index]), routes[a.index].ch))
            extra = " (solo el comentario)" if is_commentary(b) else ""
            lvl = Level.FIXABLE if is_commentary(b) else routes[b.index].level
            notes.append((lvl, f"✓ {label}: Audio #{b.index} ({_cname(b)}) funciona{extra}."))
        else:
            notes.append((Level.BLOCKED, f"✗ {label}: solo en Audio #{tr[0].index} ({_cname(tr[0])}), que quedará muda."))

    summary(lambda c: c == "en", "Inglés")
    summary(lambda c: c == "es-419", "Español Latino")
    summary(lambda c: c == "es", "Español (variante no indicada)")
    if "es-ES" in langs and "es-419" not in langs:
        summary(lambda c: c == "es-ES", "Español de España")
        notes.append((Level.ACCEPTABLE, "⚠ Solo trae Español de España (Castellano), no Español Latino."))
    if not langs & {"en", "es-419", "es-ES", "es"}:
        names = ", ".join(sorted(language_label(x) for x in langs))
        notes.append((Level.SUBOPTIMAL, f"⚠ No trae audio en Inglés ni Español ({names})."))


# --------------------------------------------------------------------------- #
#  SUBTÍTULOS
# --------------------------------------------------------------------------- #
SHORT_SUB = {"SRT": "UTF-8 SRT", "ASS": "ASS", "SSA": "SSA", "WEBVTT": "WebVTT", "TX3G": "Timed Text",
             "PGS": "PGS", "VOBSUB": "VobSub", "DVB": "DVB"}
IMAGE_SUBS = ("PGS", "VOBSUB", "DVB")


def _sl(t: TextTrack) -> str:
    return SHORT_SUB.get(t.codec, t.codec or "formato no indicado")


def evaluate_subs(rep: MediaReport, disp: DisplayProfile, diag: Diagnosis, spanish_audio: bool) -> Verdict:
    vd = Verdict("Subtítulos")
    texts = rep.texts
    for t in texts:
        if t.is_text_based:
            lvl, txt = Level.OPTIMAL, "Compatible nativo (texto)."
        elif t.codec in IMAGE_SUBS:
            lvl, txt = (Level.OPTIMAL, "Subtítulo de imagen: este reproductor lo muestra bien.") if disp.pgs_ok else \
                (Level.FIXABLE, "Subtítulo de imagen: suele fallar en Samsung por USB; usa un .srt.")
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
        vd.level = Level.OPTIMAL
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
        vd.level = Level.FIXABLE
        vd.headline = f"Solo subtítulos de imagen ({_sl(t)}) en {language_label(t.language)}"
        vd.action = ext
        vd.details.append("Los subtítulos PGS/VobSub suelen fallar o verse mal en televisores Samsung por USB.")
    elif [t for t in forced if t.language in ES + ("en",)]:
        f = next(t for t in forced if t.language in ES + ("en",))
        vd.level = Level.FIXABLE
        vd.headline = f"Solo forzados: Text #{f.index} ({language_label(f.language)})"
        vd.action = "Los forzados solo traducen carteles. Para la película completa: " + ext
    elif [t for t in texts if t.codec in ("", "?") and t.language in ES + ("en",)]:
        t = next(t for t in texts if t.codec in ("", "?") and t.language in ES + ("en",))
        vd.level = Level.FIXABLE
        vd.headline = f"Subtítulos en {language_label(t.language)} (formato no indicado)"
        vd.action = f"Si son SRT funcionarán; si son PGS podrían fallar. Ten a mano «{srt}»."
    elif texts:
        vd.level = Level.MISSING
        langs = ", ".join(sorted({language_label(t.language) for t in texts}))
        vd.headline = f"Sin subtítulos en Español ni Inglés (solo: {langs})"
        vd.action = ext
    elif spanish_audio:
        vd.level = Level.OPTIMAL
        vd.headline = f"Sin subtítulos internos — el audio en {language_label(diag.main_language)} no los requiere"
        vd.action = "Si los quieres igualmente: " + ext
    else:
        vd.level = Level.MISSING
        vd.headline = "El archivo no trae subtítulos internos"
        vd.action = ext
    if rep.truncated and not texts:
        vd.details.append("El texto pegado parece cortado: puede que falten los bloques «Text».")
    if vd.level in NEEDS_SUBS and spanish_audio:
        # Audio principal en español: los subtítulos son opcionales.
        vd.details.insert(0, f"Pistas internas: {vd.headline}")
        vd.level = Level.OPTIMAL
        vd.headline = f"El audio principal está en {language_label(diag.main_language)}: no necesitas subtítulos"
        vd.action = "Si los quieres igualmente: " + ext
    vd = _apply_external_subs(vd, rep, disp)
    if vd.level in NEEDS_SUBS:
        vd.details.append("Se soluciona con «Buscar Subtítulos en OpenSubtitles»: descarga un .srt con el nombre "
                          "exacto del video.")
    return vd


def _apply_external_subs(vd: Verdict, rep: MediaReport, disp: DisplayProfile) -> Verdict:
    """Un .srt junto al video con el mismo nombre base gana sobre las pistas internas."""
    if not rep.external_subs:
        return vd
    import os
    exact = [p for p in rep.external_subs if os.path.basename(p).lower() == f"{rep.stem}.srt".lower()]
    internal = f"Pistas internas: {vd.headline}" if vd.headline else ""
    if exact:
        name = os.path.basename(exact[0])
        out = Verdict(vd.component, Level.OPTIMAL, f"Subtítulo externo listo: «{name}»",
                      "Está junto al video con el mismo nombre: se carga automáticamente al reproducir.")
    else:
        name = os.path.basename(rep.external_subs[0])
        if disp.samsung_usb:
            out = Verdict(vd.component, Level.FIXABLE, f"Subtítulo externo con sufijo: «{name}»",
                          f"Los TV Samsung por USB solo cargan el nombre exacto: renómbralo a «{rep.stem}.srt».")
        else:
            out = Verdict(vd.component, Level.OPTIMAL, f"Subtítulo externo listo: «{name}»",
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
    spanish_audio = bool(rep.audios) and is_spanish(diag.main_language)
    diag.subs = evaluate_subs(rep, disp, diag, spanish_audio)
    diag.glossary_terms = _glossary_terms(rep)
    return diag


def analyze_text(text: str, display: str = DEFAULT_DISPLAY, audio: str = DEFAULT_AUDIO) -> Diagnosis:
    return diagnose(parse_text(text), display, audio)
