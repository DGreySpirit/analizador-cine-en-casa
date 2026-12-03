"""subtitles_client.py — Cliente de la API REST v1 de OpenSubtitles.com (estilo VLSub).

Desacoplado de la UI: solo usa la biblioteca estándar (urllib) y se importa de forma diferida,
así que no afecta al arranque. Todas las funciones de red son bloqueantes: la UI las ejecuta en
`threading.Thread(daemon=True)`.

Endpoints usados:
  GET  /subtitles   búsqueda (query, imdb_id, moviehash, languages, hearing_impaired)
  POST /download    enlace temporal al .srt (consume cuota diaria)
  POST /login       token JWT (opcional: más descargas diarias)
"""
from __future__ import annotations

import json
import os
import re
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from .models import clean_release_name, find_imdb_id  # noqa: F401  (re-exportados)

API_BASE = "https://api.opensubtitles.com/api/v1"


def _bundled_api_key() -> str:
    """La API Key NO está en el repositorio. Se toma, en orden, de:
    1) la variable de entorno OPENSUBTITLES_API_KEY;
    2) cine/_secrets.py (ignorado por git; se empaqueta en el .exe al compilar);
    3) vacía → el usuario la escribe en el engranaje «Configurar OpenSubtitles API»."""
    env = os.environ.get("OPENSUBTITLES_API_KEY", "").strip()
    if env:
        return env
    try:
        from ._secrets import OPENSUBTITLES_API_KEY  # type: ignore[import-not-found]
        return OPENSUBTITLES_API_KEY.strip()
    except ImportError:
        return ""


DEFAULT_API_KEY = _bundled_api_key()
DEFAULT_USER_AGENT = "DarAnalizadorCine v1.0"
TIMEOUT = 20

# Etiqueta visible -> códigos de OpenSubtitles.com (no usa es-419: Latino = "ea", España = "sp")
LANGUAGES: list[tuple[str, str]] = [
    ("Español (Latinoamérica) · es-419", "ea"),
    ("Español (todos: Latino + España) · es", "es,ea,sp"),
    ("Inglés · en", "en"),
    ("Francés · fr", "fr"),
    ("Japonés · ja", "ja"),
]
LATINO_FALLBACK = "es,ea"        # si "ea" no devuelve nada (muchos latinos están etiquetados "es")
LANG_LABEL = {"ea": "Español (Latino)", "sp": "Español (España)", "es": "Español", "en": "Inglés",
              "fr": "Francés", "ja": "Japonés"}
SUFFIX = {"ea": "es", "sp": "es", "es": "es", "en": "en", "fr": "fr", "ja": "ja"}


class SubtitleError(RuntimeError):
    """Error con mensaje ya traducido para mostrar al usuario."""


# --------------------------------------------------------------------------- #
#  Configuración (config.json en %APPDATA%\AnalizadorCine)
# --------------------------------------------------------------------------- #
@dataclass
class OSConfig:
    api_key: str = DEFAULT_API_KEY
    user_agent: str = DEFAULT_USER_AGENT
    username: str = ""
    password_dpapi: str = ""     # contraseña cifrada con DPAPI de Windows (solo tu usuario la descifra)
    token: str = ""
    base_url: str = API_BASE
    language: str = "ea"
    hearing_impaired: bool = False
    lang_suffix: bool = False
    extra: dict = field(default_factory=dict)


def config_path() -> Path:
    from .config import config_path as _p
    return _p()


def load_config() -> OSConfig:
    """Lee la parte de OpenSubtitles de config.json; si no existe la crea con la API Key y User-Agent por defecto."""
    from .config import read_all
    data = read_all()
    if data:
        try:
            known = {k: v for k, v in data.items() if k in OSConfig.__dataclass_fields__}
            cfg = OSConfig(**known)
            cfg.api_key = cfg.api_key or DEFAULT_API_KEY
            cfg.user_agent = cfg.user_agent or DEFAULT_USER_AGENT
            return cfg
        except TypeError:
            pass
    cfg = OSConfig()
    save_config(cfg)
    return cfg


def save_config(cfg: OSConfig) -> None:
    """Escribe solo los campos de OpenSubtitles: conserva la sección "app" (preferencias de la interfaz)."""
    from .config import read_all, write_all
    data = read_all()
    data.update(asdict(cfg))
    write_all(data)


# --- DPAPI (CryptProtectData): la contraseña nunca se guarda en texto plano ---
def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("DPAPI falló")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def encrypt_password(pw: str) -> str:
    if not pw:
        return ""
    import base64
    return base64.b64encode(_dpapi(pw.encode("utf-8"), True)).decode("ascii")


def decrypt_password(enc: str) -> str:
    if not enc:
        return ""
    import base64
    try:
        return _dpapi(base64.b64decode(enc), False).decode("utf-8")
    except (OSError, ValueError):
        return ""


# --------------------------------------------------------------------------- #
#  Sugerencias de búsqueda
# --------------------------------------------------------------------------- #
def opensubtitles_hash(path: str | Path) -> tuple[str, int]:
    """Hash estándar de OpenSubtitles (64 bits): tamaño + suma de palabras de 64 bits
    little-endian de los primeros y últimos 64 KB. Devuelve (hash_hex16, tamaño)."""
    block = 65536
    size = os.path.getsize(path)
    if size < block * 2:
        raise SubtitleError("El archivo es demasiado pequeño para calcular el hash de OpenSubtitles.")
    h = size
    with open(path, "rb") as f:
        for offset in (0, size - block):
            f.seek(offset)
            buf = f.read(block)
            for (q,) in struct.iter_unpack("<Q", buf):
                h = (h + q) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}", size


# --------------------------------------------------------------------------- #
#  Cliente HTTP
# --------------------------------------------------------------------------- #
@dataclass
class SubtitleResult:
    file_id: int
    file_name: str
    release: str
    language: str
    downloads: int
    hash_match: bool
    release_match: bool
    fps: Optional[float]
    hearing_impaired: bool
    ai_translated: bool
    from_trusted: bool
    title: str = ""
    year: Optional[int] = None

    @property
    def synced(self) -> bool:
        return self.hash_match or self.release_match


class OpenSubtitlesClient:
    def __init__(self, cfg: Optional[OSConfig] = None):
        self.cfg = cfg or load_config()

    # ---- bajo nivel ----
    def _headers(self) -> dict[str, str]:
        h = {"Api-Key": self.cfg.api_key, "User-Agent": self.cfg.user_agent,
             "Content-Type": "application/json", "Accept": "application/json"}
        if self.cfg.token:
            h["Authorization"] = f"Bearer {self.cfg.token}"
        return h

    def _request(self, method: str, path: str, params: Optional[dict] = None, body: Optional[dict] = None,
                 base: Optional[str] = None) -> dict:
        import urllib.error
        import urllib.parse
        import urllib.request
        if not (self.cfg.api_key or "").strip():
            raise SubtitleError("Falta la API Key de OpenSubtitles. Créala gratis en opensubtitles.com "
                                "(Consumers) y pégala en el engranaje «Configurar OpenSubtitles API».")
        url = (base or self.cfg.base_url or API_BASE).rstrip("/") + path
        if params:
            # La API pide parámetros en minúsculas y ordenados alfabéticamente (si no, redirige).
            clean = {k.lower(): (str(v).lower() if isinstance(v, str) and k != "query" else v)
                     for k, v in params.items() if v not in (None, "")}
            url += "?" + urllib.parse.urlencode(sorted(clean.items()))
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            raise SubtitleError(_friendly_http(e)) from e
        except urllib.error.URLError as e:
            raise SubtitleError("Sin conexión a internet (o OpenSubtitles no responde). Revisa tu red e "
                                "inténtalo de nuevo.") from e
        except TimeoutError as e:
            raise SubtitleError("OpenSubtitles tardó demasiado en responder. Inténtalo de nuevo.") from e
        except ValueError as e:
            raise SubtitleError("OpenSubtitles devolvió una respuesta no válida.") from e

    # ---- API pública ----
    def login(self, username: str, password: str) -> dict:
        """POST /login → guarda token JWT y base_url (VIP si aplica). Devuelve info del usuario."""
        res = self._request("POST", "/login", body={"username": username, "password": password}, base=API_BASE)
        token = res.get("token")
        if not token:
            raise SubtitleError("Inicio de sesión rechazado: revisa usuario y contraseña.")
        self.cfg.token = token
        self.cfg.username = username
        bu = res.get("base_url")
        self.cfg.base_url = f"https://{bu}/api/v1" if bu and not bu.startswith("http") else (bu or API_BASE)
        return res.get("user", {})

    def search(self, query: str = "", imdb_id: str = "", languages: str = "ea",
               hearing_impaired: bool = False, moviehash: str = "", release_hint: str = "") -> list[SubtitleResult]:
        params: dict = {"languages": languages, "order_by": "download_count", "order_direction": "desc",
                        "hearing_impaired": "include" if hearing_impaired else "exclude"}
        imdb_num = re.sub(r"\D", "", imdb_id or "")
        if imdb_num:
            params["imdb_id"] = str(int(imdb_num))     # la API lo quiere sin "tt" ni ceros a la izquierda
        elif query:
            params.update(_split_query(query))
        if moviehash:
            params["moviehash"] = moviehash
        if not imdb_num and not query and not moviehash:
            raise SubtitleError("Escribe un título o un IMDb ID para buscar.")
        data = self._request("GET", "/subtitles", params=params)
        if not data.get("data") and "year" in params:       # el filtro de año a veces falla: sin año
            params.pop("year")
            params["query"] = query.strip()
            data = self._request("GET", "/subtitles", params=params)
        results = [_to_result(item, release_hint) for item in data.get("data", [])]
        results = [r for r in results if r.file_id]
        # Prioriza sincronizados (hash / release igual) y luego descargas
        results.sort(key=lambda r: (r.hash_match, r.release_match, not r.ai_translated, r.downloads), reverse=True)
        return results

    def download(self, file_id: int, dest: Path) -> dict:
        """POST /download → enlace temporal → guarda el .srt en `dest`. Devuelve cuota restante."""
        import urllib.error
        import urllib.request
        info = self._request("POST", "/download", body={"file_id": int(file_id), "sub_format": "srt"})
        link = info.get("link")
        if not link:
            raise SubtitleError(info.get("message") or "OpenSubtitles no entregó el enlace de descarga.")
        try:
            req = urllib.request.Request(link, headers={"User-Agent": self.cfg.user_agent})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                raw = r.read()
        except urllib.error.URLError as e:
            raise SubtitleError("Se perdió la conexión al descargar el archivo .srt.") from e
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(_to_utf8(raw))
        return {"remaining": info.get("remaining"), "requests": info.get("requests"),
                "reset_time": info.get("reset_time"), "path": str(dest)}


def _split_query(query: str) -> dict:
    """'Dune Part One 2021' → query + year; 'The Last of Us S01E03' → query + season/episode.
    Dejar el año dentro del texto hace que la API mezcle otras películas de ese año."""
    q = query.strip()
    out: dict = {}
    m = re.search(r"\bS(\d{1,2})E(\d{1,3})\b", q, re.I)
    if m:
        out["season_number"], out["episode_number"] = int(m.group(1)), int(m.group(2))
        q = (q[:m.start()] + q[m.end():]).strip()
    m = re.search(r"\s(19\d{2}|20\d{2})$", q)
    if m and len(q[:m.start()].strip()) > 0:
        out["year"] = int(m.group(1))
        q = q[:m.start()].strip()
    out["query"] = q or query.strip()
    return out


def _to_utf8(raw: bytes) -> bytes:
    """El reproductor USB de Samsung lee mejor UTF-8: convierte desde cp1252/latin-1 si hace falta."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw
    try:
        raw.decode("utf-8")
        return raw
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace").encode("utf-8")


def _norm_rel(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _to_result(item: dict, release_hint: str) -> SubtitleResult:
    a = item.get("attributes", {})
    files = a.get("files") or [{}]
    fd = a.get("feature_details") or {}
    rel = a.get("release") or files[0].get("file_name") or ""
    hint = _norm_rel(re.sub(r"\.(mkv|mp4|m4v)$", "", release_hint or "", flags=re.I))
    rel_match = bool(hint) and len(hint) > 10 and _norm_rel(rel) == hint
    try:
        fps = float(a["fps"]) if a.get("fps") else None
    except (TypeError, ValueError):
        fps = None
    return SubtitleResult(
        file_id=int(files[0].get("file_id") or 0), file_name=files[0].get("file_name") or rel,
        release=rel, language=a.get("language") or "", downloads=int(a.get("download_count") or 0),
        hash_match=bool(a.get("moviehash_match")), release_match=rel_match, fps=fps,
        hearing_impaired=bool(a.get("hearing_impaired")),
        ai_translated=bool(a.get("ai_translated") or a.get("machine_translated")),
        from_trusted=bool(a.get("from_trusted")), title=fd.get("title") or "", year=fd.get("year"))


def _friendly_http(e) -> str:
    code = getattr(e, "code", 0)
    detail = ""
    try:
        body = json.loads(e.read().decode("utf-8") or "{}")
        detail = body.get("message") or body.get("errors", [""])[0] if isinstance(body, dict) else ""
        reset = body.get("reset_time") if isinstance(body, dict) else None
    except Exception:  # noqa: BLE001
        reset = None
    if code == 401:
        return "API Key o sesión no válida. Revisa la configuración de OpenSubtitles (engranaje)."
    if code == 403:
        return "OpenSubtitles rechazó la petición (User-Agent o API Key no autorizados)."
    if code == 406:
        when = f" Se reinicia en {reset}." if reset else ""
        return ("Límite diario de descargas alcanzado." + when +
                " Inicia sesión con tu cuenta de OpenSubtitles.com (engranaje) para tener más descargas.")
    if code == 429:
        return "Demasiadas peticiones seguidas: espera unos segundos e inténtalo de nuevo."
    if code >= 500:
        return "OpenSubtitles tiene problemas en este momento (error del servidor). Prueba más tarde."
    return f"Error de OpenSubtitles ({code}). {detail}".strip()


def srt_destination(video_path: str | Path, lang_code: str = "", with_suffix: bool = False) -> Path:
    """Mismo directorio y nombre base que el video: Pelicula.mkv -> Pelicula.srt (o Pelicula.es.srt)."""
    v = Path(video_path)
    suffix = f".{SUFFIX.get(lang_code, lang_code)}" if with_suffix and lang_code else ""
    return v.with_name(f"{v.stem}{suffix}.srt")
