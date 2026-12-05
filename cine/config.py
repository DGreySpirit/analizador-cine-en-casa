"""config.py — Preferencias de la app en %APPDATA%\\AnalizadorCine\\config.json.

El mismo archivo guarda la configuración de OpenSubtitles (subtitles_client.OSConfig, en la raíz del JSON)
y las preferencias de la interfaz en la sección "app". Cada módulo escribe solo su parte: `update_section`
lee el JSON completo, reemplaza su sección y lo vuelve a escribir, así nadie borra los datos del otro.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

THEMES = ("light", "dark")
BITRATES = ("auto", "640k", "768k", "1024k", "1536k")
LANGUAGE_CODES = ("en", "es-419", "es-ES", "fr", "de", "it", "pt", "ja", "ko", "zh", "ru")
DEFAULT_AUDIO_LANGUAGES = ["en", "es-419", "es-ES"]
DEFAULT_LEVEL_PRESET = "cinematografico"
DEFAULT_LEVEL_COLORS = ["#D9A420", "#84A98C", "#3A5A40", "#E09F5A", "#D17A45", "#D65A4A", "#B53D32"]
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "AnalizadorCine" / "config.json"


def read_all() -> dict:
    p = config_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_all(data: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)                      # escritura atómica: nunca queda un JSON a medias


@dataclass
class AppPrefs:
    theme: str = "light"                    # light = Claro Editorial · dark = Oscuro Sala de Cine
    display: str = ""                       # equipo predeterminado ("" = el de profiles.DEFAULT_*)
    audio: str = ""
    convert_bitrate: str = "auto"           # auto (según la barra) | 640k | 768k
    sidebar_view: str = "diagnosis"
    level_preset: str = DEFAULT_LEVEL_PRESET         # preset del semáforo ("custom" si se editó a mano)
    level_colors: list = field(default_factory=lambda: list(DEFAULT_LEVEL_COLORS))   # niveles 1→7
    audio_languages: list = field(default_factory=lambda: list(DEFAULT_AUDIO_LANGUAGES))  # idiomas a conservar
    check_updates: bool = True              # buscar versiones nuevas en GitHub al abrir


def load_prefs() -> AppPrefs:
    raw = read_all().get("app") or {}
    text_fields = {f.name for f in fields(AppPrefs) if isinstance(getattr(AppPrefs, f.name, None), str)}
    prefs = AppPrefs(**{k: v for k, v in raw.items() if k in text_fields and isinstance(v, str)})
    langs = raw.get("audio_languages")
    if isinstance(langs, list):
        langs = [c for c in langs if c in LANGUAGE_CODES]
        if langs:
            prefs.audio_languages = list(dict.fromkeys(langs))
    if isinstance(raw.get("check_updates"), bool):
        prefs.check_updates = raw["check_updates"]
    cols = raw.get("level_colors")
    if isinstance(cols, list) and len(cols) == 7 and all(isinstance(c, str) and _HEX.match(c) for c in cols):
        prefs.level_colors = [c.upper() for c in cols]
    if prefs.theme not in THEMES:
        prefs.theme = "light"
    if prefs.convert_bitrate not in BITRATES:
        prefs.convert_bitrate = "auto"
    return prefs


def save_prefs(prefs: AppPrefs) -> None:
    data = read_all()
    data["app"] = asdict(prefs)
    write_all(data)


def effective_bitrate(codec: str, suggested: str, pref: str) -> str:
    """Bitrate final de la conversión: la preferencia manda, pero AC-3 no pasa de 640k (límite del formato)."""
    if pref not in BITRATES or pref == "auto":
        return suggested
    if codec == "ac3":
        return "640k"
    return pref
