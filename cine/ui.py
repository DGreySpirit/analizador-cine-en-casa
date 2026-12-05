"""ui.py — Ventana principal: barra superior con el equipo, barra lateral y vistas.

Tres zonas:
  · Barra superior fija con los dos selectores (pantalla/reproductor y sistema de audio); la elección se
    guarda sola en config.json como equipo predeterminado.
  · Barra lateral con Diagnóstico, Escáner SSD, Guía y Glosario y Preferencias.
  · Área de contenido (QStackedWidget) donde cada vista se crea la primera vez que se abre y entra con
    un fundido corto.

Las vistas viven en cine/views/ y hablan con la ventana a través de AppContext (toasts, navegación,
subtítulos y tema), así que no se importan entre sí.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSettings, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFrame, QGraphicsOpacityEffect,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPlainTextEdit, QPushButton,
                               QStackedWidget, QTextEdit, QVBoxLayout, QWidget)

from . import APP_NAME, GITHUB_URL, GITHUB_USER, __version__
from .analyzer import Level
from .config import AppPrefs, load_prefs
from .media_engine import resource_path
from .models import MediaReport
from .profiles import (AUDIO_BY_KEY, AUDIO_SYSTEMS, DEFAULT_AUDIO, DEFAULT_DISPLAY, DISPLAY_BY_KEY,
                       DISPLAYS)
from .theme import PRIMARY, Palette, ThemeManager, tokens
from .views.base import AppContext
from .widgets import ToastHost, icon, label, run_bg, shadow

ICON_FILE = "assets/cine_icon.ico"
# (clave, texto, icono, atajo)
NAV = [("diagnosis", "Diagnóstico", "diagnosis", "Ctrl+1"),
       ("scanner", "Escáner SSD (Lote)", "scanner", "Ctrl+2"),
       ("guide", "Guía y Glosario", "guide", "Ctrl+3"),
       ("prefs", "Preferencias", "prefs", "Ctrl+,")]


def _make_view(key: str, ctx: AppContext) -> QWidget:
    """Importa y crea la vista solo cuando hace falta (el arranque no paga por las demás)."""
    if key == "diagnosis":
        from .views.diagnosis import DiagnosisView
        return DiagnosisView(ctx)
    if key == "scanner":
        from .views.scanner import ScannerView
        return ScannerView(ctx)
    if key == "guide":
        from .views.guide_view import GuideView
        return GuideView(ctx)
    from .views.preferences import PreferencesView
    return PreferencesView(ctx)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, theme: ThemeManager):
        super().__init__()
        self.ctx = ctx
        self.theme = theme
        self.views: dict[str, QWidget] = {}
        self._closing_armed = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path(ICON_FILE)))
        self.resize(1400, 900)
        self.setMinimumSize(1080, 680)

        central = QWidget()
        central.setObjectName("page")
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())
        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        content.addWidget(self._build_topbar())
        self.stack = QStackedWidget()
        content.addWidget(self.stack, 1)
        outer.addLayout(content, 1)
        self.setCentralWidget(central)

        self.toasts = ToastHost(self)
        ctx.toast = self.toast
        ctx.navigate = self.navigate
        ctx.open_in_diagnosis = self.open_in_diagnosis
        ctx.open_subtitles = self.open_subtitles
        ctx.set_theme = self.set_theme
        ctx.set_level_colors = self.set_level_colors
        ctx.check_updates = self.check_updates
        theme.changed.connect(self._on_theme)

        self._shortcuts()
        self.setAcceptDrops(True)
        start = ctx.prefs.sidebar_view if ctx.prefs.sidebar_view in {k for k, *_ in NAV} else "diagnosis"
        self.navigate(start, animate=False)
        QTimer.singleShot(400, self._show_ffmpeg_edition)
        self._update_task = None
        if ctx.prefs.check_updates:
            QTimer.singleShot(3000, lambda: self.check_updates(False))

    # ------------------------------------------------------------------ #
    #  Construcción
    # ------------------------------------------------------------------ #
    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(232)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(4)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(QIcon(resource_path(ICON_FILE)).pixmap(34, 34))
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label("Analizador", "brand", wrap=False, select=False))
        names.addWidget(label("Cine en Casa", "sidefoot", wrap=False, select=False))
        brand.addLayout(names, 1)
        lay.addLayout(brand)
        lay.addSpacing(22)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for key, text, ic, sc in NAV:
            b = QPushButton(f"  {text}")
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{text}  ({sc.replace('Ctrl', 'Ctrl')})")
            b.setIconSize(b.iconSize().scaled(18, 18, Qt.KeepAspectRatio))
            b.clicked.connect(lambda _=False, k=key: self.navigate(k))
            self.nav_group.addButton(b)
            self.nav_buttons[key] = b
            lay.addWidget(b)
        lay.addStretch(1)

        self.foot = label(f"v{__version__} · análisis 100% local", "sidefoot", select=False)
        lay.addWidget(self.foot)
        self.edition = label("", "sidefoot", select=False)
        self.edition.setVisible(False)
        lay.addWidget(self.edition)
        self.update_link = QLabel("")               # «⬆ Versión X disponible» (se muestra si hay una nueva)
        self.update_link.setObjectName("sidefoot")
        self.update_link.setOpenExternalLinks(True)
        self.update_link.setWordWrap(True)
        self.update_link.setVisible(False)
        lay.addWidget(self.update_link)
        credit = QLabel(f'Creado por <a href="https://github.com/{GITHUB_USER}" style="color:{PRIMARY};'
                        f'text-decoration:none;">@{GITHUB_USER}</a><br>'
                        f'<a href="{GITHUB_URL}" style="color:{PRIMARY}; text-decoration:none;">'
                        f'Código en GitHub ↗</a>')
        credit.setObjectName("sidefoot")
        credit.setOpenExternalLinks(True)
        credit.setToolTip(GITHUB_URL)
        lay.addWidget(credit)
        self._paint_nav_icons()
        return side

    def _build_topbar(self) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("page")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(28, 18, 28, 0)
        top = QFrame()
        top.setObjectName("topbar")
        shadow(top)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(20, 12, 20, 12)
        tl.setSpacing(18)
        self.cb_display = QComboBox()
        for p in DISPLAYS:
            self.cb_display.addItem(p.name, p.key)
        self.cb_audio = QComboBox()
        for a in AUDIO_SYSTEMS:
            self.cb_audio.addItem(a.name, a.key)
        for cb, key in ((self.cb_display, self.ctx.display_key), (self.cb_audio, self.ctx.audio_key)):
            cb.setCurrentIndex(max(0, cb.findData(key)))
            cb.setMinimumWidth(300)
            cb.currentIndexChanged.connect(self._on_profile)
        for text, cb in (("PANTALLA / REPRODUCTOR DE VIDEO", self.cb_display),
                         ("SISTEMA DE AUDIO / SOUNDBAR", self.cb_audio)):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(label(text, "eyebrow", wrap=False, select=False))
            col.addWidget(cb)
            tl.addLayout(col)
        tl.addStretch(1)
        hint = label("Se guarda como tu equipo predeterminado", "small", wrap=False, select=False)
        tl.addWidget(hint, 0, Qt.AlignBottom)
        wl.addWidget(top)
        return wrap

    def _shortcuts(self) -> None:
        def sc(seq, fn) -> None:
            s = QShortcut(QKeySequence(seq), self)
            s.setContext(Qt.ApplicationShortcut)
            s.activated.connect(fn)
        sc(QKeySequence.Open, self._open_file)
        sc(QKeySequence.Paste, self._paste)
        for key, _t, _i, seq in NAV:
            sc(seq, lambda k=key: self.navigate(k))
        sc("Ctrl+4", lambda: self.navigate("prefs"))

    # ------------------------------------------------------------------ #
    #  Navegación
    # ------------------------------------------------------------------ #
    def view(self, key: str) -> QWidget:
        if key not in self.views:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                v = _make_view(key, self.ctx)
            finally:
                QApplication.restoreOverrideCursor()
            if key == "diagnosis":
                v.multipleDropped.connect(self._to_scanner)
            self.views[key] = v
            self.stack.addWidget(v)
        return self.views[key]

    def navigate(self, key: str, animate: bool = True) -> None:
        v = self.view(key)
        self.nav_buttons[key].setChecked(True)
        self._paint_nav_icons()
        if self.stack.currentWidget() is v:
            return
        self.stack.setCurrentWidget(v)
        if animate:
            self._fade_in(v)
        if self.ctx.prefs.sidebar_view != key:
            self.ctx.prefs.sidebar_view = key
            self.ctx.save()

    def _fade_in(self, w: QWidget) -> None:
        eff = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", w)
        anim.setDuration(170)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        # Se quita el efecto al terminar: dejarlo puesto vuelve lento el repintado de tablas grandes
        anim.finished.connect(lambda: w.setGraphicsEffect(None))
        anim.start(QPropertyAnimation.DeleteWhenStopped)

    def _paint_nav_icons(self) -> None:
        t = tokens()
        for key, _t, ic, _s in NAV:
            b = self.nav_buttons.get(key)
            if b:
                b.setIcon(icon(ic, PRIMARY if b.isChecked() else t.muted, 18))

    @property
    def diagnosis(self):
        return self.view("diagnosis")

    # ------------------------------------------------------------------ #
    #  Callbacks del contexto
    # ------------------------------------------------------------------ #
    def toast(self, text: str, level: Level = Level.GREY) -> None:
        ms = 5000 if level == Level.BLOCKED or len(text) > 90 else 3000
        self.toasts.show(text, level, ms)

    def open_in_diagnosis(self, path: str, rep: Optional[MediaReport] = None) -> None:
        self.navigate("diagnosis")
        self.diagnosis.open_file(path, rep)

    def open_subtitles(self, rep: MediaReport, cb: Optional[Callable[[], None]] = None) -> None:
        from .subtitles_ui import SubtitleSearchDialog          # diferido: solo cuando se usa
        dlg = SubtitleSearchDialog(self, rep, bool(getattr(self.ctx.display, "samsung_usb", False)))

        def saved(path: str) -> None:
            same_folder = rep.source != "file" or not rep.path or Path(path).parent == Path(rep.path).parent
            if same_folder and path not in rep.external_subs:
                rep.external_subs.insert(0, path)
            self.toast(f"Subtítulo guardado: {Path(path).name}", Level.OPTIMAL)
            if cb:
                cb()
        dlg.subtitleSaved.connect(saved)
        dlg.exec()

    def set_theme(self, key: str) -> None:
        self.ctx.prefs.theme = key
        self.ctx.save()
        self.theme.apply(QApplication.instance(), key)

    def set_level_colors(self, preset: str, colors: list) -> None:
        """Nueva paleta del semáforo: se guarda y se repinta toda la app (mismo aviso que el tema)."""
        self.ctx.prefs.level_preset = preset
        self.ctx.prefs.level_colors = list(colors)
        self.ctx.save()
        self.theme.apply(QApplication.instance(), level_colors=colors)

    def _on_theme(self, p: Palette) -> None:
        self._paint_nav_icons()
        self.ctx.themeChanged.emit(p)

    # ------------------------------------------------------------------ #
    #  Equipo, atajos y arrastrar
    # ------------------------------------------------------------------ #
    def _on_profile(self) -> None:
        self.ctx.set_profile(self.cb_display.currentData(), self.cb_audio.currentData())

    def _to_scanner(self, paths: list) -> None:
        self.navigate("scanner")
        self.view("scanner").scan(paths)

    def _open_file(self) -> None:
        self.navigate("diagnosis")
        self.diagnosis.set_mode("file")
        self.diagnosis.pick_file()

    def _paste(self) -> None:
        # En un campo de texto, Ctrl+V pega normal; en cualquier otro lugar pega y analiza.
        fw = QApplication.focusWidget()
        if isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit)) and not fw.isReadOnly():
            fw.paste()
            return
        if isinstance(fw, QComboBox) and fw.isEditable():
            fw.lineEdit().paste()
            return
        if QApplication.activeModalWidget():
            return
        self.navigate("diagnosis")
        self.diagnosis.paste_and_analyze()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            if self.stack.currentWidget() is self.views.get("scanner"):
                self.views["scanner"].scan(paths)
                return
            self.navigate("diagnosis")
            self.diagnosis.add_paths(paths)
        elif e.mimeData().hasText():
            self.navigate("diagnosis")
            d = self.diagnosis
            d.set_mode("text")
            d.editor.setPlainText(e.mimeData().text())
            d.analyze_text()

    # ---------- actualizaciones ----------
    def check_updates(self, manual: bool = False) -> None:
        """Consulta GitHub en segundo plano. Automática: solo avisa si hay algo nuevo y no omitido."""
        if self._update_task is not None:
            return
        from .updater import check_for_update

        def done(info) -> None:
            self._update_task = None
            if info is None:
                if manual:
                    self.toast(f"Tienes la última versión (v{__version__}).", Level.OPTIMAL)
                return
            self.update_link.setText(f'<a href="{info.url}" style="color:{PRIMARY}; text-decoration:none; '
                                     f'font-weight:600;">⬆ Versión {info.version} disponible</a>')
            self.update_link.setToolTip(info.notes or info.url)
            self.update_link.setVisible(True)
            self.toast(f"Hay una versión nueva: v{info.version} (tienes v{__version__}). "
                       "Descárgala desde el enlace de la barra lateral.", Level.MAX)

        def fail(msg: str) -> None:
            self._update_task = None
            if manual:
                self.toast(f"No se pudo consultar GitHub: {msg or 'sin conexión'}", Level.FIXABLE)
        self._update_task = run_bg(self, check_for_update, done, fail)
        if manual:
            self.toast("Buscando actualizaciones en GitHub…", Level.GREY)

    def _show_ffmpeg_edition(self) -> None:
        from .media_engine import PACK_HINT, ffmpeg_edition, ffmpeg_path, ffprobe_path
        if not ffprobe_path():
            self.edition.setText("ffprobe no encontrado")
        else:
            ed = ffmpeg_edition()
            if not ffmpeg_path():
                self.edition.setText("Sin FFmpeg: no se puede convertir audio")
            elif ed:
                self.edition.setText("FFmpeg completo" if ed == "completo" else "FFmpeg lite · códecs esenciales")
                self.edition.setToolTip("" if ed == "completo" else PACK_HINT)
            else:
                return
        self.edition.setVisible(True)

    def closeEvent(self, e):
        busy = any(hasattr(v, "busy") and v.busy() for v in self.views.values())
        if busy and not self._closing_armed:
            # Confirmación sin ventana emergente: segundo intento de cierre en 4 s = salir
            self._closing_armed = True
            QTimer.singleShot(4000, lambda: setattr(self, "_closing_armed", False))
            self.toast("Hay una conversión en curso. Cierra otra vez para cancelarla y salir.", Level.FIXABLE)
            e.ignore()
            return
        for v in self.views.values():
            if hasattr(v, "shutdown"):
                v.shutdown()
        super().closeEvent(e)


# ---------------------------------------------------------------------- #
#  Arranque
# ---------------------------------------------------------------------- #
def _resolve_profile(prefs: AppPrefs) -> None:
    """Equipo guardado → el de la versión anterior (QSettings) → el predeterminado de profiles.py."""
    old = None
    if not prefs.display or not prefs.audio:
        old = QSettings("AnalizadorCine", "AnalizadorCine")
    if prefs.display not in DISPLAY_BY_KEY:
        v = old.value("display", DEFAULT_DISPLAY) if old else DEFAULT_DISPLAY
        prefs.display = v if v in DISPLAY_BY_KEY else DEFAULT_DISPLAY
    if prefs.audio not in AUDIO_BY_KEY:
        v = old.value("audio", DEFAULT_AUDIO) if old else DEFAULT_AUDIO
        prefs.audio = v if v in AUDIO_BY_KEY else DEFAULT_AUDIO


def _sync_preset_colors(prefs: AppPrefs) -> None:
    """Un preset con nombre siempre usa sus colores actuales (si la app los actualiza, se adoptan);
    solo «custom» conserva los colores escritos a mano."""
    from .theme import LEVEL_PRESETS
    if prefs.level_preset in LEVEL_PRESETS:
        prefs.level_colors = list(LEVEL_PRESETS[prefs.level_preset][1])
    elif prefs.level_preset != "custom":
        prefs.level_preset = "custom"


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(resource_path(ICON_FILE)))
    prefs = load_prefs()
    _resolve_profile(prefs)
    _sync_preset_colors(prefs)
    theme = ThemeManager(prefs.theme)
    theme.apply(app, level_colors=prefs.level_colors)
    ctx = AppContext(prefs)
    win = MainWindow(ctx, theme)
    win.show()
    if len(argv) > 1:
        win.navigate("diagnosis", animate=False)
        win.diagnosis.add_paths(argv[1:])
    return app.exec()
