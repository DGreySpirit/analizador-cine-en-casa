"""updater.py — ¿Hay una versión nueva en GitHub?

Consulta la API pública de GitHub (sin credenciales): primero la última Release publicada y, si el
repositorio todavía no tiene Releases, la etiqueta (tag) de versión más alta. Solo usa urllib y se
importa de forma diferida, así no retrasa el arranque.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Optional

from . import GITHUB_REPO, GITHUB_URL, GITHUB_USER, __version__

API = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}"
TIMEOUT = 8
_VERSION_RE = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")


@dataclass
class UpdateInfo:
    version: str                  # "3.2.0"
    url: str                      # página de la Release (o del tag) en GitHub
    notes: str = ""               # primeras líneas de las notas de la Release
    download_url: str = ""        # .zip adjunto a la Release, si hay uno


def parse_version(text: str) -> tuple[int, int, int]:
    """'v3.1.0' / 'Analizador 3.1' → (3, 1, 0). Sin números → (0, 0, 0)."""
    m = _VERSION_RE.search(text or "")
    if not m:
        return (0, 0, 0)
    return tuple(int(g or 0) for g in m.groups())  # type: ignore[return-value]


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def _get(path: str):
    import urllib.request
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json",
                                                     "User-Agent": f"AnalizadorCine/{__version__}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def info_from_release(rel: dict) -> Optional[UpdateInfo]:
    tag = rel.get("tag_name") or rel.get("name") or ""
    if not tag or rel.get("draft") or rel.get("prerelease"):
        return None
    zips = [a.get("browser_download_url", "") for a in rel.get("assets") or []
            if str(a.get("name", "")).lower().endswith(".zip") and "codecs" not in str(a.get("name", "")).lower()]
    notes = "\n".join((rel.get("body") or "").strip().splitlines()[:6])
    return UpdateInfo(".".join(map(str, parse_version(tag))), rel.get("html_url") or f"{GITHUB_URL}/releases",
                      notes, zips[0] if zips else "")


def info_from_tags(tags: list) -> Optional[UpdateInfo]:
    names = [t.get("name", "") for t in tags or [] if _VERSION_RE.search(t.get("name", ""))]
    if not names:
        return None
    best = max(names, key=parse_version)
    return UpdateInfo(".".join(map(str, parse_version(best))), f"{GITHUB_URL}/releases/tag/{best}")


def fetch_latest() -> Optional[UpdateInfo]:
    """Última versión publicada (Release, o tag si no hay Releases). Lanza OSError/ValueError si no hay red."""
    import urllib.error
    try:
        info = info_from_release(_get("/releases/latest"))
        if info:
            return info
    except urllib.error.HTTPError as e:
        if e.code != 404:                   # 404 = el repositorio aún no tiene Releases
            raise
    return info_from_tags(_get("/tags?per_page=50"))


def check_for_update(current: str = __version__) -> Optional[UpdateInfo]:
    """La versión nueva si la hay; None si ya tienes la última."""
    info = fetch_latest()
    return info if info and is_newer(info.version, current) else None
