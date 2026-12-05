"""media_engine.py — ffprobe/ffmpeg locales: lectura de archivos, conversión de audio y tareas en segundo plano.

Las tareas largas corren en `threading.Thread(daemon=True)` y los procesos se lanzan con
CREATE_NO_WINDOW para que el .exe con GUI nunca abra consolas. `subprocess` y `json` se
importan de forma diferida (solo cuando se analiza o convierte algo) para acelerar el arranque.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

from .codecs import (audio_label, norm_audio_codec, norm_primaries, norm_sub_codec,
                     norm_transfer, norm_video_codec)
from dataclasses import dataclass, field

from .models import (ACTION_CONVERT_KEEP, ACTION_COPY, ACTION_DROP, CONVERTING_ACTIONS, AudioTrack, MediaReport, TextTrack, VideoTrack,
                     classify_language, detect_release_type, find_imdb_id)

VIDEO_EXTS = {".mkv", ".mp4", ".m4v", ".ts", ".m2ts", ".mov"}
NO_WINDOW = 0x08000000 if os.name == "nt" else 0          # subprocess.CREATE_NO_WINDOW
LANG_ISO = {"en": "eng", "es-419": "spa", "es-ES": "spa", "es": "spa", "und": "und"}


class MediaEngineError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
#  Rutas de ejecutables y recursos
# --------------------------------------------------------------------------- #
CODECS_DIR = "codecs"     # «Paquete de códecs completo»: carpeta opcional junto al .exe
LITE_TAG = "cine-lite"    # --extra-version del FFmpeg mínimo que trae el programa


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent           # desarrollo: carpeta del proyecto


def _candidate_dirs() -> list[Path]:
    """Orden: 1) paquete de códecs completo (codecs\\), 2) FFmpeg lite incluido (bin\\), 3) PATH."""
    app = _app_dir()
    dirs: list[Path] = [app / CODECS_DIR]
    meipass = getattr(sys, "_MEIPASS", None)               # PyInstaller (onedir: carpeta _internal)
    if meipass:
        dirs += [Path(meipass) / "bin", Path(meipass)]
    dirs += [app / "bin", app]
    return dirs


def find_tool(name: str) -> Optional[str]:
    exe = f"{name}.exe" if os.name == "nt" else name
    for d in _candidate_dirs():
        if (d / exe).is_file():
            return str(d / exe)
    return shutil.which(name)


def codec_pack_installed() -> bool:
    return (_app_dir() / CODECS_DIR / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")).is_file()


_EDITION: dict[str, str] = {}


def ffmpeg_edition() -> str:
    """'completo' (paquete de códecs o FFmpeg del sistema), 'lite' (el incluido) o '' si no hay FFmpeg."""
    exe = ffmpeg_path()
    if not exe:
        return ""
    if exe not in _EDITION:
        import subprocess
        try:
            out = subprocess.run([exe, "-hide_banner", "-version"], capture_output=True, timeout=10,
                                 creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            out = ""
        _EDITION[exe] = "lite" if LITE_TAG in out else "completo"
    return _EDITION[exe]


_MISSING_CODEC = re.compile(r"(decoder|encoder|demuxer|muxer|codec)[^\n]*(not found|unknown|not supported|"
                            r"no se encontr)|Unknown (decoder|encoder|format)|Invalid data found|"
                            r"Could not find codec parameters|unsupported codec", re.I)

PACK_HINT = ("El FFmpeg «lite» que trae el programa solo incluye los códecs más usados. Descarga el "
             "«Paquete de códecs completo» y descomprímelo junto a AnalizadorCine.exe (carpeta «codecs»).")


def with_pack_hint(message: str) -> str:
    """Si el error parece de un códec/formato ausente y se usa la edición lite, sugiere el paquete completo."""
    if _MISSING_CODEC.search(message or "") and ffmpeg_edition() == "lite":
        return f"{message}\n\n{PACK_HINT}"
    return message


def ffprobe_path() -> Optional[str]:
    return find_tool("ffprobe")


def ffmpeg_path() -> Optional[str]:
    return find_tool("ffmpeg")


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or str(Path(__file__).resolve().parent.parent)
    return str(Path(base) / rel)


def volume_filesystem(path: str | Path) -> str:
    """Sistema de archivos del disco donde está `path` (NTFS / EXFAT / FAT32), vía WinAPI."""
    if os.name != "nt":
        return ""
    import ctypes  # diferido
    root = os.path.splitdrive(os.path.abspath(str(path)))[0] + "\\"
    buf = ctypes.create_unicode_buffer(64)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), None, 0, None, None, None, buf, 64)
    return buf.value.upper() if ok else ""


# --------------------------------------------------------------------------- #
#  ffprobe
# --------------------------------------------------------------------------- #
def _run_json(args: list[str], timeout: int = 60) -> dict:
    import json
    import subprocess
    exe = ffprobe_path()
    if not exe:
        raise MediaEngineError("No se encontró ffprobe.exe. Colócalo en la carpeta 'bin' junto al programa.")
    try:
        proc = subprocess.run([exe, *args], capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        raise MediaEngineError("ffprobe tardó demasiado (¿disco desconectado o archivo dañado?).") from e
    if proc.returncode != 0:
        raise MediaEngineError(with_pack_hint(proc.stderr.decode("utf-8", "replace").strip()
                                              or f"ffprobe código {proc.returncode}"))
    try:
        return json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except json.JSONDecodeError as e:
        raise MediaEngineError("ffprobe devolvió una respuesta no válida.") from e


def _ratio(v) -> Optional[float]:
    if v is None:
        return None
    try:
        s = str(v)
        if "/" in s:
            a, b = s.split("/", 1)
            return float(a) / float(b) if float(b) else None
        return float(s)
    except ValueError:
        return None


def _tag(tags: dict, *keys: str) -> str:
    low = {k.lower(): v for k, v in (tags or {}).items()}
    for k in keys:
        if low.get(k.lower()):
            return str(low[k.lower()])
    return ""


def _bitrate_kbps(stream: dict) -> Optional[float]:
    br = stream.get("bit_rate") or _tag(stream.get("tags", {}), "BPS", "BPS-eng")
    try:
        return float(br) / 1000 if br else None
    except ValueError:
        return None


def _apply_side_data(v: VideoTrack, side_list: list) -> None:
    for sd in side_list or []:
        t = (sd.get("side_data_type") or "").lower()
        if "dovi" in t or "dolby vision" in t:
            if "dv_profile" in sd:
                v.dv_profile = int(sd["dv_profile"])
                comp = sd.get("dv_bl_signal_compatibility_id")
                if comp is not None:
                    v.dv_compat = {1: "hdr10", 6: "hdr10", 2: "sdr", 4: "hlg", 0: "none"}.get(int(comp), "")
                layers = [n for n, f in (("BL", "bl_present_flag"), ("EL", "el_present_flag"),
                                         ("RPU", "rpu_present_flag")) if sd.get(f)]
                v.dv_layers = "+".join(layers)
            elif v.dv_profile is None:
                v.dv_profile = -1
        elif "mastering display" in t:
            v.mastering_max_nits = _ratio(sd.get("max_luminance")) or v.mastering_max_nits
            v.mastering_min_nits = _ratio(sd.get("min_luminance")) or v.mastering_min_nits
            v.hdr10 = True
        elif "content light level" in t:
            v.max_cll = _ratio(sd.get("max_content")) or v.max_cll
            v.max_fall = _ratio(sd.get("max_average")) or v.max_fall
        elif "2094-40" in t or "hdr10+" in t or "hdr dynamic metadata" in t:
            v.hdr10plus = True


def probe_file(path: str | Path) -> MediaReport:
    path = Path(path)
    data = _run_json(["-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    rep = MediaReport(source="file", name=path.name, path=str(path))
    fmt = data.get("format", {})
    rep.container = fmt.get("format_long_name") or fmt.get("format_name", "")
    try:
        rep.size_bytes = int(fmt["size"]) if fmt.get("size") else path.stat().st_size
    except (OSError, ValueError):
        pass
    rep.duration_s = _ratio(fmt.get("duration"))
    rep.overall_bitrate_kbps = ((_ratio(fmt.get("bit_rate")) or 0) / 1000) or None
    rep.release_type = detect_release_type(path.name)
    try:
        rep.filesystem = volume_filesystem(path)
    except Exception:  # noqa: BLE001 - informativo
        rep.filesystem = ""
    # IMDb ID en cualquier tag del contenedor o de las pistas (IMDB, PURL, COMMENT, DESCRIPTION...)
    tag_values = [str(v) for v in (fmt.get("tags") or {}).values()]
    for s in data.get("streams", []):
        tag_values += [str(v) for v in (s.get("tags") or {}).values()]
    rep.imdb_id = find_imdb_id(*tag_values, path.name)
    rep.external_subs = find_external_subs(path)

    n_v = n_a = n_t = 0
    for s in data.get("streams", []):
        ctype = s.get("codec_type")
        tags = s.get("tags", {}) or {}
        disp = s.get("disposition", {}) or {}
        if ctype == "video":
            if disp.get("attached_pic"):
                continue
            n_v += 1
            v = VideoTrack(index=n_v, format_raw=s.get("codec_long_name", ""),
                           codec_id=s.get("codec_tag_string", ""), profile=s.get("profile", ""))
            v.codec = norm_video_codec(s.get("codec_name", ""), v.codec_id)
            v.width, v.height = s.get("width"), s.get("height")
            dar = s.get("display_aspect_ratio", "")
            v.dar = "" if dar in ("0:1", "N/A") else dar
            raw_bits, pix = s.get("bits_per_raw_sample"), s.get("pix_fmt", "")
            if raw_bits and str(raw_bits).isdigit():
                v.bit_depth = int(raw_bits)
            elif pix:
                v.bit_depth = 12 if "12" in pix else 10 if ("10" in pix or "p010" in pix) else 8
            v.bitrate_kbps = _bitrate_kbps(s)
            v.frame_rate = s.get("avg_frame_rate", "")
            v.transfer = norm_transfer(s.get("color_transfer", ""))
            v.primaries = norm_primaries(s.get("color_primaries", ""))
            v.encoder = _tag(tags, "ENCODER")
            _apply_side_data(v, s.get("side_data_list"))
            if v.codec_id.lower() in ("dvhe", "dvh1", "dvav", "dva1") and v.dv_profile is None:
                v.dv_profile = -1
            v.hdr10 = v.hdr10 or v.transfer == "PQ"
            v.hlg = v.transfer == "HLG"
            rep.videos.append(v)
        elif ctype == "audio":
            n_a += 1
            a = AudioTrack(index=n_a, stream_index=s.get("index"), format_raw=s.get("codec_long_name", ""),
                           commercial_name=s.get("profile", ""))
            # Solo codec_name + profile: el título es texto libre y engañaría (p.ej. "convertido de TrueHD").
            a.codec, a.atmos = norm_audio_codec(s.get("codec_name", ""), a.commercial_name)
            a.channels, a.channel_layout = s.get("channels"), s.get("channel_layout", "")
            a.bitrate_kbps = _bitrate_kbps(s)
            a.title, a.language_raw = _tag(tags, "title"), _tag(tags, "language")
            a.language = classify_language(a.language_raw, a.title)
            a.default, a.forced = bool(disp.get("default")), bool(disp.get("forced"))
            nbytes = _tag(tags, "NUMBER_OF_BYTES", "NUMBER_OF_BYTES-eng")
            a.size_bytes = int(nbytes) if nbytes.isdigit() else None
            rep.audios.append(a)
        elif ctype == "subtitle":
            n_t += 1
            t = TextTrack(index=n_t, stream_index=s.get("index"), format_raw=s.get("codec_long_name", ""),
                          codec_id=s.get("codec_name", ""))
            t.codec = norm_sub_codec(s.get("codec_name", ""))
            t.title, t.language_raw = _tag(tags, "title"), _tag(tags, "language")
            t.language = classify_language(t.language_raw, t.title)
            t.default = bool(disp.get("default"))
            tl = t.title.lower()
            t.forced = bool(disp.get("forced")) or any(w in tl for w in ("forced", "forzad", "signs", "carteles"))
            t.sdh = bool(disp.get("hearing_impaired")) or any(w in f" {tl} " for w in (" sdh ", " cc ", "sordos"))
            cnt = _tag(tags, "NUMBER_OF_FRAMES", "NUMBER_OF_FRAMES-eng")
            t.element_count = int(cnt) if cnt.isdigit() else None
            rep.texts.append(t)

    if rep.videos:   # HDR10+ y RPU Dolby Vision viajan en los primeros frames
        try:
            frames = _run_json(["-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#2",
                                "-show_frames", "-of", "json", str(path)], timeout=40)
            for fr in frames.get("frames", []):
                _apply_side_data(rep.videos[0], fr.get("side_data_list"))
        except MediaEngineError:
            rep.notes.append("No se pudieron leer los metadatos HDR por frame (HDR10+ podría no detectarse).")
    return rep


def find_external_subs(video: Path) -> list[str]:
    """.srt junto al video: exacto (Pelicula.srt) primero, luego con sufijo (Pelicula.es.srt)."""
    exact = video.with_suffix(".srt")
    out = [str(exact)] if exact.is_file() else []
    try:
        for f in sorted(video.parent.glob(f"{glob_escape(video.stem)}.*.srt")):
            out.append(str(f))
    except OSError:
        pass
    return out


def glob_escape(s: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", s)


def collect_media_files(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        pth = Path(p)
        if pth.is_dir():
            out += sorted(f for f in pth.rglob("*") if f.is_file() and f.suffix.lower() in VIDEO_EXTS)
        elif pth.is_file() and pth.suffix.lower() in VIDEO_EXTS:
            out.append(pth)
    seen: set[str] = set()
    uniq: list[Path] = []
    for f in out:
        if str(f).lower() not in seen:
            seen.add(str(f).lower())
            uniq.append(f)
    return uniq


# --------------------------------------------------------------------------- #
#  ffmpeg: conversión SOLO del audio (video y subtítulos intactos)
# --------------------------------------------------------------------------- #
def output_path_for(rep: MediaReport, codec: str, tag: Optional[str] = None) -> Path:
    src = Path(rep.path)
    tag = tag or ("AC3 5.1" if codec == "ac3" else "EAC3 5.1")
    out, n = src.with_name(f"{src.stem} [{tag}].mkv"), 2
    while out.exists():
        out = src.with_name(f"{src.stem} [{tag}] ({n}).mkv")
        n += 1
    return out


def build_ffmpeg_args(rep: MediaReport, track: AudioTrack, out_path: Path, codec: str = "eac3",
                      bitrate: str = "768k", keep_original_audio: bool = False) -> list[str]:
    """ffmpeg -i in -map 0:V? -map 0:<audio> [-map 0:a] -map 0:s? -map 0:t? -c copy
              -c:a:0 eac3|ac3 -b:a:0 768k|640k -ac:a:0 6 ... out.mkv"""
    if track.stream_index is None:
        raise ValueError("La pista de audio no tiene índice de stream (solo se puede convertir un archivo real).")
    out_ch = 6 if (track.channels or 6) >= 6 else 2
    if out_ch == 2:
        bitrate = "224k" if codec == "eac3" else "192k"
    lang = track.language_raw or LANG_ISO.get(track.language, "und")
    pretty = "Dolby Digital" if codec == "ac3" else "Dolby Digital Plus"
    title = f"{pretty} {'5.1' if out_ch == 6 else '2.0'} (convertido de {audio_label(track.codec)})"
    args = ["-hide_banner", "-nostdin", "-y", "-i", rep.path,
            "-map", "0:V?", "-map", f"0:{track.stream_index}"]
    if keep_original_audio:
        args += ["-map", "0:a"]
    args += ["-map", "0:s?", "-map", "0:t?", "-map_metadata", "0", "-map_chapters", "0",
             "-c", "copy",
             "-c:a:0", codec, "-b:a:0", bitrate, "-ac:a:0", str(out_ch),
             "-metadata:s:a:0", f"title={title}", "-metadata:s:a:0", f"language={lang}",
             "-disposition:a", "0", "-disposition:a:0", "default"]
    for i, t in enumerate(rep.texts):
        if t.codec == "TX3G":                       # mov_text no cabe en MKV → SRT
            args += [f"-c:s:{i}", "srt"]
    args += ["-max_muxing_queue_size", "9999", "-progress", "pipe:1", "-nostats", str(out_path)]
    return args


# --------------------------------------------------------------------------- #
#  Gestor multi-pista: plan (convertir / copiar / eliminar por pista) → argumentos de ffmpeg
# --------------------------------------------------------------------------- #
EAC3_BITRATES = ("640k", "768k", "1024k", "1536k")
AC3_BITRATES = ("640k",)
STEREO_BITRATE = {"eac3": "224k", "ac3": "192k"}
# Bitrate típico cuando ffprobe no trae ni NUMBER_OF_BYTES ni BPS (TrueHD casi nunca lo declara)
TYPICAL_KBPS = {"TRUEHD": 3800, "DTSHD_MA": 3500, "DTSX": 4000, "DTSHD_HRA": 2000, "DTS": 1509, "DTS_ES": 1509,
                "FLAC": 1800, "EAC3": 768, "AC3": 640, "AAC": 256, "OPUS": 192, "MP3": 192, "VORBIS": 192,
                "DTS_EXPRESS": 256}


@dataclass
class AudioPlan:
    """Qué hacer con cada pista: Audio #N → convert | copy | drop, y cuál queda por defecto."""
    actions: dict[int, str] = field(default_factory=dict)
    default: Optional[int] = None
    codec: str = "eac3"
    bitrate: str = "768k"

    def kept(self, rep: MediaReport) -> list[AudioTrack]:
        return [a for a in rep.audios if self.actions.get(a.index, ACTION_COPY) != ACTION_DROP]

    def converts(self) -> bool:
        return any(a in CONVERTING_ACTIONS for a in self.actions.values())

    def output_count(self, rep: MediaReport) -> int:
        """Pistas de audio del archivo nuevo (convertir + conservar original cuenta como dos)."""
        return sum(2 if self.actions.get(a.index) == ACTION_CONVERT_KEEP else 1 for a in self.kept(rep))


def out_channels(a: AudioTrack) -> int:
    return 6 if (a.channels or 6) >= 6 else 2


def converted_bitrate(a: AudioTrack, codec: str, bitrate: str) -> str:
    return bitrate if out_channels(a) == 6 else STEREO_BITRATE.get(codec, "192k")


def _kbps(b: str) -> float:
    try:
        return float(b.lower().rstrip("k"))
    except (ValueError, AttributeError):
        return 0.0


def track_bytes(a: AudioTrack, duration_s: Optional[float]) -> tuple[Optional[int], bool]:
    """(peso de la pista, exacto?) — NUMBER_OF_BYTES de mkvmerge, o bitrate × duración / 8."""
    if a.size_bytes:
        return a.size_bytes, True
    if not duration_s:
        return None, False
    kbps = a.bitrate_kbps
    exact = bool(kbps)
    if not kbps:
        kbps = TYPICAL_KBPS.get(a.codec)
        if a.codec == "PCM":
            kbps = (a.channels or 2) * 48 * 24
        if a.codec == "TRUEHD" and a.atmos:
            kbps = 4500
    if not kbps:
        return None, False
    return int(kbps * 1000 * duration_s / 8), exact


def track_sizes(rep: MediaReport) -> dict[int, tuple[Optional[int], bool]]:
    """Peso de cada pista (Audio #N → (bytes, exacto)). Si las estimaciones suman más que el archivo
    (bitrates típicos en un archivo corto o muy comprimido), las estimadas se escalan para que el audio
    nunca pese más del 90% del archivo."""
    sizes = {a.index: track_bytes(a, rep.duration_s) for a in rep.audios}
    cur = rep.size_bytes or 0
    exact = sum(s or 0 for s, ex in sizes.values() if ex)
    guess = sum(s or 0 for s, ex in sizes.values() if not ex)
    room = cur * 0.9 - exact
    if cur and guess and guess > room:
        f = max(room, 0) / guess
        sizes = {i: (s if ex or s is None else int(s * f), ex) for i, (s, ex) in sizes.items()}
    return sizes


def estimate_plan_bytes(rep: MediaReport, plan: AudioPlan) -> tuple[Optional[int], Optional[int]]:
    """(peso actual, peso estimado del archivo nuevo). El video y los subtítulos se copian tal cual."""
    cur = rep.size_bytes
    if not cur:
        return None, None
    new = cur
    sizes = track_sizes(rep)
    for a in rep.audios:
        act = plan.actions.get(a.index, ACTION_COPY)
        if act == ACTION_COPY:
            continue
        size, _ = sizes[a.index]
        if act != ACTION_CONVERT_KEEP:              # con «+ conservar original» la original sigue ahí
            new -= size or 0
        if act in CONVERTING_ACTIONS and rep.duration_s:
            new += int(_kbps(converted_bitrate(a, plan.codec, plan.bitrate)) * 1000 * rep.duration_s / 8)
    return cur, max(new, 0)


def plan_output_tag(plan: AudioPlan) -> str:
    if plan.converts():
        return f"{'AC3' if plan.codec == 'ac3' else 'EAC3'} 5.1"
    return "Audio optimizado"


def build_plan_args(rep: MediaReport, plan: AudioPlan, out_path: Path) -> list[str]:
    """ffmpeg -i in -map 0:V:0 -map 0:a:<i>… -map 0:s? -map 0:t? -c:v copy -c:s copy
       -c:a:<o> eac3 -b:a:<o> 768k -ac:a:<o> 6 | -c:a:<o> copy … -disposition:a 0 -disposition:a:<d> default"""
    if rep.source != "file" or not rep.path:
        raise ValueError("Solo se pueden gestionar pistas de un archivo real.")
    kept = plan.kept(rep)
    if not kept:
        raise ValueError("Marca al menos una pista para conservar o convertir: el archivo quedaría sin audio.")
    # Salidas: (pista de entrada, convertir?) — «convertir + conservar» mapea el mismo stream dos veces:
    # primero la convertida (la que puede ir por defecto) y justo después la original copiada.
    outs: list[tuple[AudioTrack, bool]] = []
    for a in kept:
        act = plan.actions.get(a.index, ACTION_COPY)
        outs.append((a, act in CONVERTING_ACTIONS))
        if act == ACTION_CONVERT_KEEP:
            outs.append((a, False))
    args = ["-hide_banner", "-nostdin", "-y", "-i", rep.path, "-map", "0:V:0?"]
    for a, _conv in outs:
        args += ["-map", f"0:a:{a.index - 1}"]
    args += ["-map", "0:s?", "-map", "0:t?", "-map_metadata", "0", "-map_chapters", "0",
             "-c:v", "copy", "-c:s", "copy", "-c:t", "copy"]
    pretty = "Dolby Digital" if plan.codec == "ac3" else "Dolby Digital Plus"
    default_out = None
    for o, (a, conv) in enumerate(outs):
        if a.index == plan.default and default_out is None:
            default_out = o                         # la primera salida de esa pista (la convertida)
        if conv:
            ch = out_channels(a)
            lang = a.language_raw or LANG_ISO.get(a.language, "und")
            title = f"{pretty} {'5.1' if ch == 6 else '2.0'} (convertido de {audio_label(a.codec)})"
            args += [f"-c:a:{o}", plan.codec, f"-b:a:{o}", converted_bitrate(a, plan.codec, plan.bitrate),
                     f"-ac:a:{o}", str(ch), f"-metadata:s:a:{o}", f"title={title}",
                     f"-metadata:s:a:{o}", f"language={lang}"]
        else:
            args += [f"-c:a:{o}", "copy"]
    args += ["-disposition:a", "0", f"-disposition:a:{default_out or 0}", "default"]
    for i, t in enumerate(rep.texts):
        if t.codec == "TX3G":                       # mov_text no cabe en MKV → SRT
            args += [f"-c:s:{i}", "srt"]
    args += ["-max_muxing_queue_size", "9999", "-progress", "pipe:1", "-nostats", str(out_path)]
    return args


def parse_progress_line(line: str, duration_s: Optional[float]) -> Optional[float]:
    line = line.strip()
    if not duration_s:
        return None
    for key in ("out_time_us=", "out_time_ms="):      # ambos en microsegundos
        if line.startswith(key):
            try:
                return max(0.0, min(100.0, int(line.split("=", 1)[1]) / 1_000_000 / duration_s * 100))
            except ValueError:
                return None
    return None


# --------------------------------------------------------------------------- #
#  Tareas en segundo plano (threading.Thread daemon=True)
# --------------------------------------------------------------------------- #
class ProbeJob:
    """Analiza una lista de archivos en un hilo; los callbacks se llaman desde ese hilo
    (la UI los re-emite como señales Qt para volver al hilo principal)."""

    def __init__(self, files: list[Path], on_done: Callable[[str, MediaReport], None],
                 on_error: Callable[[str, str], None], on_finished: Callable[[], None]):
        self.files = files
        self.on_done, self.on_error, self.on_finished = on_done, on_error, on_finished
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="ffprobe", daemon=True)

    def start(self) -> "ProbeJob":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        for f in self.files:
            if self._stop.is_set():
                break
            try:
                self.on_done(str(f), probe_file(f))
            except Exception as e:  # noqa: BLE001
                self.on_error(str(f), str(e))
        self.on_finished()


class BatchProbeJob:
    """Escáner en lote: ffprobe en un ThreadPoolExecutor (4 hilos) coordinado desde un hilo daemon.

    Cada archivo va en su propio try/except: un video dañado reporta on_error y el resto sigue.
    Los callbacks se llaman desde hilos de trabajo; la UI los re-emite como señales Qt."""

    def __init__(self, files: list[Path], on_done: Callable[[str, MediaReport], None],
                 on_error: Callable[[str, str], None], on_finished: Callable[[], None], workers: int = 4):
        self.files = list(files)
        self.on_done, self.on_error, self.on_finished = on_done, on_error, on_finished
        self.workers = workers
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="ffprobe-lote", daemon=True)

    def start(self) -> "BatchProbeJob":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def _one(self, f: Path) -> None:
        if self._stop.is_set():
            return
        try:
            rep = probe_file(f)
        except Exception as e:  # noqa: BLE001 - un archivo dañado no detiene el lote
            if not self._stop.is_set():
                self.on_error(str(f), str(e) or e.__class__.__name__)
            return
        if not self._stop.is_set():
            self.on_done(str(f), rep)

    def _run(self) -> None:
        from concurrent.futures import ThreadPoolExecutor, wait
        try:
            with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="ffprobe") as pool:
                wait([pool.submit(self._one, f) for f in self.files])
        finally:
            self.on_finished()


class ConvertJob:
    """Ejecuta ffmpeg en un hilo y reporta progreso (0-100), velocidad y resultado."""

    def __init__(self, args: list[str], duration_s: Optional[float], out_path: Path,
                 on_progress: Callable[[float, str], None], on_finished: Callable[[bool, str], None]):
        self.args, self.duration_s, self.out_path = args, duration_s, out_path
        self.on_progress, self.on_finished = on_progress, on_finished
        self._proc = None
        self._cancelled = False
        self.thread = threading.Thread(target=self._run, name="ffmpeg", daemon=True)

    def start(self) -> "ConvertJob":
        self.thread.start()
        return self

    def cancel(self) -> None:
        self._cancelled = True
        if self._proc and self._proc.poll() is None:
            self._proc.kill()

    def _run(self) -> None:
        import subprocess
        from collections import deque
        exe = ffmpeg_path()
        if not exe:
            self.on_finished(False, "No se encontró ffmpeg.exe.")
            return
        tail: deque[str] = deque(maxlen=8)
        try:
            self._proc = subprocess.Popen([exe, *self.args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
                                          text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError as e:
            self.on_finished(False, f"No se pudo iniciar ffmpeg: {e}")
            return
        err_reader = threading.Thread(target=lambda: [tail.append(l.rstrip()) for l in self._proc.stderr
                                                      if l.strip()], daemon=True)
        err_reader.start()
        pct, speed = 0.0, ""
        for line in self._proc.stdout:
            p = parse_progress_line(line, self.duration_s)
            if p is not None:
                pct = p
            elif line.startswith("speed="):
                speed = line.split("=", 1)[1].strip()
            elif line.startswith("progress="):
                self.on_progress(pct, speed)
        code = self._proc.wait()
        err_reader.join(timeout=2)
        if code == 0 and not self._cancelled:
            self.on_finished(True, str(self.out_path))
            return
        try:
            if self.out_path.exists():
                self.out_path.unlink()
        except OSError:
            pass
        self.on_finished(False, "Conversión cancelada." if self._cancelled
                         else with_pack_hint("\n".join(list(tail)[-5:])))
