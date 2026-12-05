"""Contexto compartido entre la ventana y las vistas (sin dependencias circulares)."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QScrollArea, QFrame, QVBoxLayout, QWidget

from ..analyzer import Diagnosis, Level, diagnose
from ..config import AppPrefs, save_prefs
from ..models import MediaReport
from ..profiles import AUDIO_BY_KEY, DISPLAY_BY_KEY


class AppContext(QObject):
    """Lo que las vistas necesitan de la ventana: equipo elegido, preferencias, toasts y navegación."""
    profileChanged = Signal()          # cambió pantalla o sistema de audio → recalcular
    themeChanged = Signal(object)      # Palette
    prefsChanged = Signal()

    def __init__(self, prefs: AppPrefs):
        super().__init__()
        self.prefs = prefs
        self.display_key = prefs.display
        self.audio_key = prefs.audio
        # La ventana conecta estos callbacks al crearse
        self.toast: Callable[[str, Level], None] = lambda text, level=Level.GREY: None
        self.navigate: Callable[[str], None] = lambda key: None
        self.open_in_diagnosis: Callable[..., None] = lambda path, rep=None: None
        self.open_subtitles: Callable[[MediaReport, Optional[Callable[[], None]]], None] = lambda rep, cb=None: None
        self.set_theme: Callable[[str], None] = lambda key: None
        self.set_level_colors: Callable[[str, list], None] = lambda preset, colors: None
        self.check_updates: Callable[[bool], None] = lambda manual=False: None
        self.last_terms: list[str] = []          # siglas del último diagnóstico (la Guía las resalta)

    # ---- equipo ----
    def set_profile(self, display_key: str, audio_key: str) -> None:
        if (display_key, audio_key) == (self.display_key, self.audio_key):
            return
        self.display_key, self.audio_key = display_key, audio_key
        self.prefs.display, self.prefs.audio = display_key, audio_key
        self.save()
        self.profileChanged.emit()

    @property
    def display(self):
        return DISPLAY_BY_KEY[self.display_key]

    @property
    def audio_system(self):
        return AUDIO_BY_KEY[self.audio_key]

    def diagnose(self, rep: MediaReport) -> Diagnosis:
        return diagnose(rep, self.display_key, self.audio_key)

    def save(self) -> None:
        try:
            save_prefs(self.prefs)
        except OSError as e:
            self.toast(f"No se pudo guardar la configuración: {e}", Level.BLOCKED)


def scroll_page(margins=(28, 22, 28, 28), spacing: int = 14) -> tuple[QScrollArea, QVBoxLayout]:
    """Página con scroll vertical y fondo del tema; devuelve (scroll, layout interior)."""
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    inner = QWidget()
    inner.setObjectName("page")
    sa.setWidget(inner)
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return sa, lay
