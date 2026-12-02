"""ui.py — Interfaz PySide6 · Styleguide claro y cálido (editorial / Dieter Rams).

Fondo #F3EFEA · superficies #FFFFFF con borde #DCD7CE · acción #DF5830 · texto #1C1917 / #57534E.
Semáforo estricto: Sage #8FA68F · Mustard #D4A72C · Terracotta #E07A47.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QKeySequence, QPalette, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
                               QDockWidget, QFileDialog, QFormLayout, QFrame, QGraphicsDropShadowEffect,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget,
                               QTextBrowser, QVBoxLayout, QWidget)

from . import APP_NAME, GITHUB_URL, GITHUB_USER, __version__
from .analyzer import LEVEL_TEXT, Diagnosis, Level, TrackStatus, Verdict, diagnose, parse_text
from .glossary import glossary_html
from .media_engine import (ConvertJob, ProbeJob, build_ffmpeg_args, collect_media_files,
                           ffmpeg_path, ffprobe_path, output_path_for, resource_path)
from .models import MediaReport, human_duration, human_size
from .profiles import AUDIO_SYSTEMS, DEFAULT_AUDIO, DEFAULT_DISPLAY, DISPLAY_BY_KEY, DISPLAYS

# --------------------------------------------------------------------------- #
#  Tokens de diseño
# --------------------------------------------------------------------------- #
BG = "#F3EFEA"
SURFACE = "#FFFFFF"
SURFACE_ALT = "#FAF8F5"
BORDER = "#DCD7CE"
PRIMARY = "#DF5830"
PRIMARY_HOVER = "#F56A3F"
DISABLED = "#A8A29E"
TEXT = "#1C1917"
MUTED = "#57534E"

SAGE, SAGE_INK = "#8FA68F", "#1E2B1E"
MUSTARD, MUSTARD_INK = "#D4A72C", "#1C1917"
TERRA, TERRA_INK = "#E07A47", "#FFFFFF"
GREY, GREY_INK = "#A8A29E", "#1C1917"

FONT = '"Segoe UI Variable Text", "Segoe UI", sans-serif'
DISPLAY_FONT = '"Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", sans-serif'
SERIF = '"Georgia", "Cambria", serif'
MONO = '"Cascadia Mono", "Consolas", monospace'


def level_colors(level: Level) -> tuple[str, str]:
    return {Level.SAGE: (SAGE, SAGE_INK), Level.MUSTARD: (MUSTARD, MUSTARD_INK),
            Level.TERRACOTTA: (TERRA, TERRA_INK)}.get(level, (GREY, GREY_INK))


QSS = f"""
* {{ font-family: {FONT}; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; }}

QTabWidget::pane {{ border: 0; background: {BG}; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 18px; margin: 0 6px 0 0;
               border: 1px solid {BORDER}; border-radius: 16px; font-weight: 600; }}
QTabBar::tab:selected {{ background: {PRIMARY}; color: #FFFFFF; border-color: {PRIMARY}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; border-color: {PRIMARY}; }}

QPushButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 8px 16px;
              font-weight: 600; }}
QPushButton:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
QPushButton:pressed {{ background: {SURFACE_ALT}; }}
QPushButton:disabled {{ color: {DISABLED}; border-color: {BORDER}; }}
QPushButton#primary {{ background: {PRIMARY}; color: #FFFFFF; border: 0; }}
QPushButton#primary:hover {{ background: {PRIMARY_HOVER}; color: #FFFFFF; }}
QPushButton#primary:disabled {{ background: {DISABLED}; color: #FFFFFF; }}
QPushButton#ghost {{ background: transparent; color: {MUTED}; font-weight: 500; }}
QPushButton#ghost:hover {{ color: {PRIMARY}; border-color: {PRIMARY}; }}
QPushButton#ghost:checked {{ color: {PRIMARY}; border-color: {PRIMARY}; background: #FBEAE4; }}

QComboBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 12px;
            min-width: 260px; font-weight: 600; }}
QComboBox:hover {{ border-color: {PRIMARY}; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QComboBox::down-arrow {{ image: url(__CHEVRON__); width: 12px; height: 8px; margin-right: 10px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px;
                              selection-background-color: #FBEAE4; selection-color: {TEXT}; outline: 0; }}

QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px;
    selection-background-color: #FBEAE4; selection-color: {TEXT}; }}
QPlainTextEdit {{ font-family: {MONO}; font-size: 12px; }}
QListWidget::item {{ padding: 8px 6px; border-radius: 6px; }}
QListWidget::item:selected {{ background: #FBEAE4; color: {TEXT}; }}
QListWidget::item:hover {{ background: {SURFACE_ALT}; }}
QTableWidget {{ gridline-color: transparent; padding: 0; }}
QTableWidget::item {{ padding: 6px; border-bottom: 1px solid #EEEAE4; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: 0; border-bottom: 1px solid {BORDER};
                       padding: 8px 6px; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}

QScrollArea {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #CFC9BF; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {DISABLED}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #CFC9BF; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QProgressBar {{ background: #EEEAE4; border: 0; border-radius: 4px; color: transparent; }}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 4px; }}
QCheckBox {{ spacing: 8px; color: {MUTED}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {BORDER}; border-radius: 4px; background: {SURFACE}; }}
QCheckBox::indicator:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; }}

QSplitter::handle {{ background: {BG}; }}
QSplitter::handle:horizontal {{ width: 12px; }}
QDockWidget {{ color: {MUTED}; }}
QDockWidget::title {{ background: {SURFACE}; padding: 10px; border-bottom: 1px solid {BORDER}; }}

QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#topbar {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
QFrame#dropzone {{ background: {SURFACE}; border: 1.5px dashed #C9C2B6; border-radius: 14px; }}
QFrame#dropzone[hover="true"] {{ border: 1.5px dashed {PRIMARY}; background: #FDF5F1; }}
QFrame#convert {{ background: #FDF5F1; border: 1px solid #F0C9B8; border-radius: 12px; }}
QFrame#cine {{ background: {SURFACE}; border: 1px solid {SAGE}; border-radius: 14px; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#eyebrow {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1.6px; }}
QLabel#h1 {{ font-family: {DISPLAY_FONT}; font-size: 21px; font-weight: 600; }}
QLabel#h2 {{ font-family: {DISPLAY_FONT}; font-size: 15px; font-weight: 600; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, SURFACE),
                      (QPalette.AlternateBase, SURFACE_ALT), (QPalette.Text, TEXT), (QPalette.Button, SURFACE),
                      (QPalette.ButtonText, TEXT), (QPalette.Highlight, PRIMARY),
                      (QPalette.HighlightedText, "#FFFFFF"), (QPalette.ToolTipBase, SURFACE),
                      (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, DISABLED)):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    chevron = resource_path("assets/chevron.svg").replace("\\", "/")
    app.setStyleSheet(QSS.replace("__CHEVRON__", chevron))


def _shadow(w: QWidget) -> None:
    """Relieve sutil (papel sobre papel)."""
    eff = QGraphicsDropShadowEffect(w)
    eff.setBlurRadius(22)
    eff.setOffset(0, 3)
    eff.setColor(QColor(28, 25, 23, 22))
    w.setGraphicsEffect(eff)


def _label(text: str = "", obj: str = "", wrap: bool = True) -> QLabel:
    lb = QLabel(text)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lb


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------- #
#  Componentes
# --------------------------------------------------------------------------- #
class Pill(QLabel):
    def set_level(self, level: Level, text: Optional[str] = None) -> None:
        bg, ink = level_colors(level)
        self.setText((text or LEVEL_TEXT[level]).upper())
        self.setStyleSheet(f"color:{ink}; background:{bg}; border-radius:10px; padding:4px 12px;"
                           "font-size:11px; font-weight:700; letter-spacing:0.8px;")


class VerdictCard(QFrame):
    def __init__(self, component: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        _shadow(self)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.stripe = QFrame()
        self.stripe.setFixedWidth(5)
        outer.addWidget(self.stripe)
        body = QVBoxLayout()
        body.setContentsMargins(18, 14, 18, 16)
        body.setSpacing(6)
        top = QHBoxLayout()
        self.title = _label(component.upper(), "eyebrow", wrap=False)
        self.pill = Pill()
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(self.pill)
        body.addLayout(top)
        self.headline = _label("", "h2")
        self.action = _label("")
        self.details = _label("", "muted")
        self.details.setStyleSheet(f"color:{MUTED}; font-size:12px;")
        for w in (self.headline, self.action, self.details):
            body.addWidget(w)
        self._body = body
        outer.addLayout(body, 1)
        self.set_verdict(Verdict(component))

    def add_button(self, btn: QPushButton) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 0)
        row.addWidget(btn)
        row.addStretch(1)
        self._body.addLayout(row)

    def set_verdict(self, v: Verdict, component: Optional[str] = None) -> None:
        bg, _ = level_colors(v.level)
        if component:
            self.title.setText(component.upper())
        self.stripe.setStyleSheet(f"background:{bg}; border-top-left-radius:12px; border-bottom-left-radius:12px;")
        self.pill.set_level(v.level)
        self.headline.setText(v.headline or "—")
        self.action.setText(v.action)
        self.action.setVisible(bool(v.action))
        self.details.setText("<br>".join(_esc(d) for d in v.details))
        self.details.setVisible(bool(v.details))


class CineCard(QFrame):
    """Easter egg: tarjeta de veredicto perfecto con la foto embebida en base64."""
    _pixmap: Optional[QPixmap] = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("cine")
        _shadow(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 22, 0)
        lay.setSpacing(22)
        self.photo = QLabel()
        self.photo.setFixedSize(220, 188)
        self.photo.setStyleSheet("border-top-left-radius:14px; border-bottom-left-radius:14px; background:#111;")
        lay.addWidget(self.photo)
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addStretch(1)
        eb = _label("VEREDICTO PERFECTO", "eyebrow", wrap=False)
        eb.setStyleSheet(f"color:{SAGE}; font-size:11px; font-weight:700; letter-spacing:2px;")
        quote = QLabel("Me atrapaste,\nes cine")
        quote.setStyleSheet(f"font-family:{SERIF}; font-size:34px; font-style:italic; color:{TEXT};")
        self.sub = _label("", "muted")
        rule = QFrame()
        rule.setFixedSize(48, 3)
        rule.setStyleSheet(f"background:{PRIMARY}; border-radius:1px;")
        for w in (eb, quote, rule, self.sub):
            col.addWidget(w)
        col.addStretch(1)
        lay.addLayout(col, 1)

    def show_for(self, d: Diagnosis) -> None:
        if CineCard._pixmap is None:            # carga diferida: base64 + foto solo la primera vez
            import base64
            from .scorsese_b64 import SCORSESE_JPEG_B64
            pm = QPixmap()
            pm.loadFromData(base64.b64decode(SCORSESE_JPEG_B64), "JPG")
            CineCard._pixmap = pm
        self.photo.setPixmap(CineCard._pixmap.scaled(self.photo.size(), Qt.KeepAspectRatioByExpanding,
                                                     Qt.SmoothTransformation))
        bar = "" if d.audio_system.is_none else f" + {d.audio_system.name.split('(')[0].strip()}"
        self.sub.setText(f"Video, audio y subtítulos al máximo en {d.display.name}{bar}.")
        self.show()


class TrackTable(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(0, 4, parent)
        self.setHorizontalHeaderLabels(["PISTA", "FORMATO", "DETALLES", "VEREDICTO"])
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.ElideNone)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        h = self.horizontalHeader()
        for i, mode in enumerate((QHeaderView.ResizeToContents, QHeaderView.ResizeToContents,
                                  QHeaderView.Stretch, QHeaderView.Stretch)):
            h.setSectionResizeMode(i, mode)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)

    def set_tracks(self, rows: list[TrackStatus]) -> None:
        self.setRowCount(len(rows))
        for r, t in enumerate(rows):
            bg, ink = level_colors(t.level)
            dot = QTableWidgetItem(f"●  {t.label}")
            dot.setForeground(QColor(bg if t.level != Level.SAGE else "#5E7A5E"))
            self.setItem(r, 0, dot)
            self.setItem(r, 1, QTableWidgetItem(t.codec))
            det = QTableWidgetItem(t.info)
            det.setForeground(QColor(MUTED))
            self.setItem(r, 2, det)
            self.setItem(r, 3, QTableWidgetItem(t.verdict))
        self._fit()

    def _fit(self) -> None:
        self.resizeRowsToContents()
        h = self.horizontalHeader().height() + 4 + sum(self.rowHeight(r) for r in range(self.rowCount()))
        self.setFixedHeight(max(h, 40))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()


class ResultsView(QScrollArea):
    glossaryRequested = Signal()
    subtitlesRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self.setWidget(inner)
        self.viewport().setAutoFillBackground(False)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(6, 4, 14, 18)
        lay.setSpacing(12)
        self._diag: Optional[Diagnosis] = None

        self.eyebrow = _label("RESULTADO", "eyebrow", wrap=False)
        self.name = _label("Aún no hay análisis", "h1")
        self.meta = _label("", "muted")
        btns = QHBoxLayout()
        self.btn_subs = QPushButton("Buscar Subtítulos (OpenSubtitles)")
        self.btn_subs.setObjectName("primary")
        self.btn_subs.clicked.connect(self.subtitlesRequested.emit)
        btns.addWidget(self.btn_subs)
        self.btn_srt = QPushButton("Copiar nombre .srt")
        self.btn_title = QPushButton("Copiar título para buscar")
        self.btn_gloss = QPushButton("Glosario de siglas")
        for b in (self.btn_srt, self.btn_title, self.btn_gloss):
            b.setObjectName("ghost")
            btns.addWidget(b)
        btns.addStretch(1)
        self.copied = _label("", "muted", wrap=False)
        btns.addWidget(self.copied)
        self.btn_srt.clicked.connect(lambda: self._copy(self._diag.srt_filename if self._diag else ""))
        self.btn_title.clicked.connect(lambda: self._copy(self._diag.search_title if self._diag else ""))
        self.btn_gloss.clicked.connect(self.glossaryRequested.emit)
        for w in (self.eyebrow, self.name, self.meta):
            lay.addWidget(w)
        lay.addLayout(btns)

        self.notes = _label("")
        self.notes.setStyleSheet(f"background:#FBF3DF; border:1px solid #EBD69A; border-radius:10px; "
                                 f"padding:10px 14px; color:{TEXT}; font-size:12px;")
        lay.addWidget(self.notes)

        ov = QHBoxLayout()
        ov.addWidget(_label("VEREDICTO EJECUTIVO", "eyebrow", wrap=False))
        ov.addStretch(1)
        self.overall = Pill()
        ov.addWidget(self.overall)
        lay.addLayout(ov)

        self.cine = CineCard()
        lay.addWidget(self.cine)
        self.card_tv = VerdictCard("Pantalla")
        self.card_bar = VerdictCard("Audio")
        self.card_subs = VerdictCard("Subtítulos")
        card_btn = QPushButton("Buscar Subtítulos (OpenSubtitles)")
        card_btn.clicked.connect(self.subtitlesRequested.emit)
        self.card_subs.add_button(card_btn)
        for c in (self.card_tv, self.card_bar, self.card_subs):
            lay.addWidget(c)

        self.lang_box = QFrame()
        self.lang_box.setObjectName("card")
        lb = QVBoxLayout(self.lang_box)
        lb.setContentsMargins(18, 14, 18, 14)
        lb.addWidget(_label("IDIOMAS DE AUDIO", "eyebrow", wrap=False))
        self.lang_text = _label("")
        lb.addWidget(self.lang_text)
        lay.addWidget(self.lang_box)

        self.lbl_audio = _label("PISTAS DE AUDIO", "eyebrow", wrap=False)
        self.audio_table = TrackTable()
        self.lbl_text = _label("PISTAS DE SUBTÍTULOS", "eyebrow", wrap=False)
        self.text_table = TrackTable()
        self.no_text = _label("Sin pistas de subtítulos internas.", "muted")
        for w in (self.lbl_audio, self.audio_table, self.lbl_text, self.text_table, self.no_text):
            lay.addWidget(w)
        lay.addStretch(1)
        self._content = [self.notes, self.overall, self.cine, self.card_tv, self.card_bar, self.card_subs,
                         self.lang_box, self.lbl_audio, self.audio_table, self.lbl_text, self.text_table,
                         self.no_text]
        self.clear()

    def _copy(self, text: str) -> None:
        if text:
            QGuiApplication.clipboard().setText(text)
            self.copied.setText(f"Copiado: {text}")

    def clear(self, message: str = "Aún no hay análisis", sub: str = "Los resultados aparecerán aquí.") -> None:
        self._diag = None
        self.eyebrow.setText("RESULTADO")
        self.name.setText(message)
        self.meta.setText(sub)
        self.copied.setText("")
        for w in self._content:
            w.setVisible(False)
        self.btn_subs.setEnabled(False)
        self.btn_srt.setEnabled(False)
        self.btn_title.setEnabled(False)

    def show_diagnosis(self, d: Diagnosis, keep_scroll: bool = False) -> None:
        self._diag = d
        r = d.report
        for w in self._content:
            w.setVisible(True)
        src = {"file": "Archivo local", "text": "Texto MediaInfo", "nfo": "Texto NFO (aproximado)"}[r.source]
        self.eyebrow.setText(f"RESULTADO · {src.upper()}")
        shown = re.sub(r"([._\-])", "\\1\u200b", r.name) if r.name else ""
        self.name.setText(shown or "Archivo sin nombre (no venía «Complete name»)")
        meta = [x for x in [r.release_type, human_size(r.size_bytes), human_duration(r.duration_s),
                            f"{r.overall_bitrate_kbps / 1000:.1f} Mb/s" if r.overall_bitrate_kbps else "",
                            r.container, f"Disco {r.filesystem}" if r.filesystem else ""] if x]
        self.meta.setText("  ·  ".join(meta))
        self.copied.setText("")
        self.btn_subs.setEnabled(True)
        self.btn_srt.setEnabled(bool(d.srt_filename))
        self.btn_title.setEnabled(bool(d.search_title))
        self.btn_srt.setToolTip(d.srt_filename)
        self.btn_title.setToolTip(d.search_title)

        self.notes.setText("<br>".join("⚠ " + _esc(n) for n in r.notes))
        self.notes.setVisible(bool(r.notes))
        self.overall.set_level(d.overall, {Level.SAGE: "Máximo provecho", Level.MUSTARD: "Revisa los avisos",
                                           Level.TERRACOTTA: "No recomendado", Level.GREY: "Datos incompletos"}[d.overall])
        if d.perfect:
            self.cine.show_for(d)
        else:
            self.cine.hide()
        self.card_tv.set_verdict(d.tv, d.display.name)
        self.card_bar.set_verdict(d.audio, d.audio.component)
        self.card_subs.set_verdict(d.subs)

        self.lang_text.setText("<br>".join(
            f"<span style='color:{level_colors(l)[0] if l != Level.SAGE else '#5E7A5E'}'>{_esc(t)}</span>"
            for l, t in d.language_notes))
        self.lang_box.setVisible(bool(d.language_notes))
        self.audio_table.set_tracks(d.audio_tracks)
        self.audio_table.setVisible(bool(d.audio_tracks))
        self.lbl_audio.setVisible(bool(d.audio_tracks))
        self.text_table.set_tracks(d.text_tracks)
        self.text_table.setVisible(bool(d.text_tracks))
        self.no_text.setVisible(not d.text_tracks)
        if not keep_scroll:
            self.verticalScrollBar().setValue(0)


class DropZone(QFrame):
    pathsDropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dropzone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(170)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.addStretch(1)
        icon = QLabel("⤓")
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet(f"font-size:30px; color:{PRIMARY};")
        t1 = QLabel("Arrastra aquí tus .mkv / .mp4")
        t1.setAlignment(Qt.AlignCenter)
        t1.setStyleSheet("font-size:14px; font-weight:600;")
        t2 = QLabel("o una carpeta completa del SSD · clic para elegir")
        t2.setAlignment(Qt.AlignCenter)
        t2.setObjectName("muted")
        t2.setWordWrap(True)
        for w in (icon, t1, t2):
            lay.addWidget(w)
        lay.addStretch(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def _hover(self, on: bool) -> None:
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.pathsDropped.emit(paths)

    def mousePressEvent(self, e):
        self.pick_files()

    def pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Elegir videos", "",
                                                "Video (*.mkv *.mp4 *.m4v *.ts *.m2ts *.mov);;Todos (*.*)")
        if files:
            self.pathsDropped.emit(files)


class Bridge(QObject):
    """Puente hilo → UI: los hilos daemon emiten estas señales; Qt las entrega en el hilo principal."""
    probeDone = Signal(str, object)
    probeError = Signal(str, str)
    probeFinished = Signal()
    convProgress = Signal(float, str)
    convFinished = Signal(bool, str)


# --------------------------------------------------------------------------- #
#  Subtítulos OpenSubtitles (estilo VLSub) — red siempre en hilos daemon
# --------------------------------------------------------------------------- #
class _BgTask(QObject):
    ok = Signal(object)
    err = Signal(str)


def run_bg(parent: QObject, fn, on_ok, on_err) -> _BgTask:
    """Ejecuta fn() en threading.Thread(daemon=True); el resultado vuelve al hilo de UI por señal."""
    import threading
    task = _BgTask(parent)
    task.ok.connect(on_ok)
    task.err.connect(on_err)

    def work() -> None:
        try:
            task.ok.emit(fn())
        except Exception as e:  # noqa: BLE001 - mensajes ya traducidos en SubtitleError
            task.err.emit(str(e))
    threading.Thread(target=work, name="opensubtitles", daemon=True).start()
    return task


def _banner(label: QLabel, level: Level, text: str) -> None:
    bg, ink = level_colors(level)
    label.setText(text)
    label.setStyleSheet(f"background:{bg}; color:{ink}; border-radius:8px; padding:9px 12px; font-weight:600;")
    label.setVisible(bool(text))


class OSConfigDialog(QDialog):
    """Engranaje: API Key / User-Agent pre-cargados + inicio de sesión opcional (token JWT)."""

    def __init__(self, parent, cfg):
        super().__init__(parent)
        from . import subtitles_client as sc
        self.sc, self.cfg = sc, cfg
        self.setWindowTitle("Configurar OpenSubtitles API")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(8)
        lay.addWidget(_label("OPENSUBTITLES.COM · API REST v1", "eyebrow", wrap=False))
        form = QFormLayout()
        form.setSpacing(8)
        self.api_key = QLineEdit(cfg.api_key)
        self.ua = QLineEdit(cfg.user_agent)
        self.user = QLineEdit(cfg.username)
        self.pw = QLineEdit(sc.decrypt_password(cfg.password_dpapi))
        self.pw.setEchoMode(QLineEdit.Password)
        self.user.setPlaceholderText("opcional: aumenta el límite diario de descargas")
        form.addRow("API Key", self.api_key)
        form.addRow("User-Agent", self.ua)
        form.addRow("Usuario", self.user)
        form.addRow("Contraseña", self.pw)
        lay.addLayout(form)
        lay.addWidget(_label(f"Se guarda en {sc.config_path()} · la contraseña va cifrada con DPAPI de Windows.",
                             "muted"))
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setVisible(False)
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        b_def = QPushButton("Valores por defecto")
        b_def.setObjectName("ghost")
        b_def.clicked.connect(self._defaults)
        self.b_login = QPushButton("Iniciar sesión")
        self.b_login.clicked.connect(self._login)
        b_save = QPushButton("Guardar")
        b_save.setObjectName("primary")
        b_save.clicked.connect(self._save_and_close)
        row.addWidget(b_def)
        row.addStretch(1)
        row.addWidget(self.b_login)
        row.addWidget(b_save)
        lay.addLayout(row)

    def _apply(self) -> None:
        self.cfg.api_key = self.api_key.text().strip() or self.sc.DEFAULT_API_KEY
        self.cfg.user_agent = self.ua.text().strip() or self.sc.DEFAULT_USER_AGENT
        if self.user.text().strip() != self.cfg.username:
            self.cfg.token, self.cfg.base_url = "", self.sc.API_BASE
        self.cfg.username = self.user.text().strip()
        self.cfg.password_dpapi = self.sc.encrypt_password(self.pw.text())

    def _defaults(self) -> None:
        self.api_key.setText(self.sc.DEFAULT_API_KEY)
        self.ua.setText(self.sc.DEFAULT_USER_AGENT)

    def _login(self) -> None:
        self._apply()
        if not self.cfg.username or not self.pw.text():
            _banner(self.msg, Level.MUSTARD, "Escribe usuario y contraseña de OpenSubtitles.com.")
            return
        self.b_login.setEnabled(False)
        _banner(self.msg, Level.GREY, "Conectando con OpenSubtitles…")
        client = self.sc.OpenSubtitlesClient(self.cfg)
        pw = self.pw.text()

        def ok(user: dict) -> None:
            self.b_login.setEnabled(True)
            self.sc.save_config(self.cfg)
            n = user.get("allowed_downloads")
            vip = " (VIP)" if user.get("vip") else ""
            _banner(self.msg, Level.SAGE, f"Sesión iniciada{vip}. Descargas diarias permitidas: {n}.")

        def err(m: str) -> None:
            self.b_login.setEnabled(True)
            _banner(self.msg, Level.TERRACOTTA, m)
        self._task = run_bg(self, lambda: client.login(self.cfg.username, pw), ok, err)

    def _save_and_close(self) -> None:
        self._apply()
        self.sc.save_config(self.cfg)
        self.accept()


class SubtitleSearchDialog(QDialog):
    """Ventana modal tipo VLSub: título/IMDb sugeridos, idioma, resultados y descarga junto al MKV."""
    subtitleSaved = Signal(str)

    def __init__(self, parent, rep: MediaReport, display_samsung: bool):
        super().__init__(parent)
        from . import subtitles_client as sc          # import diferido (red solo bajo demanda)
        self.sc, self.rep = sc, rep
        self.cfg = sc.load_config()                   # crea config.json con la API Key si no existe
        self.results: list = []
        self.moviehash = ""
        self._busy = 0
        self.setWindowTitle("Buscar Subtítulos · OpenSubtitles.com")
        self.resize(980, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)

        head = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(0)
        tcol.addWidget(_label("SUBTÍTULOS · OPENSUBTITLES.COM", "eyebrow", wrap=False))
        tcol.addWidget(_label(rep.name or "Sin archivo de video", "h2"))
        head.addLayout(tcol, 1)
        gear = QPushButton("⚙  Configurar OpenSubtitles API")
        gear.setObjectName("ghost")
        gear.clicked.connect(self._open_config)
        head.addWidget(gear, 0, Qt.AlignTop)
        lay.addLayout(head)

        box = QFrame()
        box.setObjectName("card")
        grid = QGridLayout(box)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.query = QLineEdit(sc.clean_release_name(rep.name) if rep.name else "")
        self.imdb = QLineEdit(rep.imdb_id)
        self.imdb.setPlaceholderText("tt1234567")
        self.lang = QComboBox()
        for label, code in sc.LANGUAGES:
            self.lang.addItem(label, code)
        i = self.lang.findData(self.cfg.language)
        self.lang.setCurrentIndex(i if i >= 0 else 0)
        self.hi = QCheckBox("Incluir subtítulos para sordos (HI / SDH)")
        self.hi.setChecked(self.cfg.hearing_impaired)
        self.suffix = QCheckBox("Añadir sufijo de idioma (.es.srt)")
        self.suffix.setChecked(self.cfg.lang_suffix)
        self.suffix.setToolTip("Desmarcado = nombre idéntico al video (máxima compatibilidad con TV Samsung).")
        if display_samsung:
            self.suffix.setText("Añadir sufijo de idioma (.es.srt) — tu TV Samsung necesita el nombre exacto")
        self.b_search = QPushButton("Buscar")
        self.b_search.setObjectName("primary")
        self.b_search.clicked.connect(self.search)
        grid.addWidget(_label("TEXTO / TÍTULO SUGERIDO", "eyebrow", wrap=False), 0, 0)
        grid.addWidget(_label("IMDb ID (OPCIONAL)", "eyebrow", wrap=False), 0, 1)
        grid.addWidget(_label("IDIOMA", "eyebrow", wrap=False), 0, 2)
        grid.addWidget(self.query, 1, 0)
        grid.addWidget(self.imdb, 1, 1)
        grid.addWidget(self.lang, 1, 2)
        grid.addWidget(self.b_search, 1, 3)
        grid.addWidget(self.hi, 2, 0)
        grid.addWidget(self.suffix, 2, 1, 1, 3)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 1)
        self.imdb.setMaximumWidth(150)
        self.lang.setMinimumWidth(240)
        lay.addWidget(box)
        self.query.returnPressed.connect(self.search)
        self.imdb.returnPressed.connect(self.search)

        self.hash_lbl = _label("", "muted")
        self.hash_lbl.setVisible(False)
        lay.addWidget(self.hash_lbl)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["NOMBRE DEL RELEASE / ARCHIVO", "IDIOMA", "DESCARGAS",
                                              "SINCRONIZADO", "FPS"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in range(1, 5):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.itemSelectionChanged.connect(self._sel_changed)
        self.table.doubleClicked.connect(lambda _i: self.download())
        lay.addWidget(self.table, 1)

        self.busy = QProgressBar()
        self.busy.setRange(0, 0)                       # indicador de carga indeterminado
        self.busy.setFixedHeight(4)
        self.busy.setVisible(False)
        lay.addWidget(self.busy)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.msg.setVisible(False)
        lay.addWidget(self.msg)

        row = QHBoxLayout()
        self.status = _label("", "muted")
        row.addWidget(self.status, 1)
        b_close = QPushButton("Cerrar")
        b_close.setObjectName("ghost")
        b_close.clicked.connect(self.reject)
        has_video = bool(rep.path) and rep.source == "file"
        self.b_dl = QPushButton("Descargar y Guardar junto al MKV" if has_video else "Descargar y Guardar como…")
        self.b_dl.setObjectName("primary")
        self.b_dl.setEnabled(False)
        self.b_dl.clicked.connect(self.download)
        row.addWidget(b_close)
        row.addWidget(self.b_dl)
        lay.addLayout(row)
        if not has_video:
            _banner(self.msg, Level.MUSTARD, "No hay un .mkv seleccionado (vienes del texto pegado): puedes buscar y "
                                             "descargar, y elegirás dónde guardar el .srt.")

        self._start_hash_then_search(has_video)

    # ---------- estado ----------
    def _set_busy(self, delta: int, text: str = "") -> None:
        self._busy = max(0, self._busy + delta)
        self.busy.setVisible(self._busy > 0)
        self.b_search.setEnabled(self._busy == 0)
        self.b_dl.setEnabled(self._busy == 0 and bool(self.table.selectedItems()))
        if text:
            self.status.setText(text)

    def _sel_changed(self) -> None:
        self.b_dl.setEnabled(self._busy == 0 and bool(self.table.selectedItems()))

    def _open_config(self) -> None:
        if OSConfigDialog(self, self.cfg).exec():
            self.cfg = self.sc.load_config()

    def _remember(self) -> None:
        self.cfg.language = self.lang.currentData()
        self.cfg.hearing_impaired = self.hi.isChecked()
        self.cfg.lang_suffix = self.suffix.isChecked()
        try:
            self.sc.save_config(self.cfg)
        except OSError:
            pass

    # ---------- hash + búsqueda ----------
    def _start_hash_then_search(self, has_video: bool) -> None:
        if not has_video:
            self.search()
            return
        self._set_busy(+1, "Calculando hash de OpenSubtitles (primeros y últimos 64 KB)…")
        self.hash_lbl.setVisible(True)

        def ok(res) -> None:
            self.moviehash = res[0]
            self.hash_lbl.setText(f"Hash del video: {self.moviehash} · los resultados con «✓ Hash exacto» "
                                  "están sincronizados con esta versión exacta.")
            self._set_busy(-1)
            self.search()

        def err(m: str) -> None:
            self.hash_lbl.setText(f"Sin hash ({m}); se busca por título / IMDb.")
            self._set_busy(-1)
            self.search()
        path = self.rep.path
        self._hash_task = run_bg(self, lambda: self.sc.opensubtitles_hash(path), ok, err)

    def search(self) -> None:
        if self._busy:
            return
        q, imdb, lang = self.query.text().strip(), self.imdb.text().strip(), self.lang.currentData()
        if imdb and not re.fullmatch(r"(tt)?\d{7,8}", imdb):
            _banner(self.msg, Level.MUSTARD, "El IMDb ID debe tener la forma tt1234567.")
            return
        self._remember()
        self.msg.setVisible(False)
        self._set_busy(+1, "Buscando en OpenSubtitles…")
        client = self.sc.OpenSubtitlesClient(self.cfg)
        hi, mh, hint = self.hi.isChecked(), self.moviehash, self.rep.name

        def work():
            res = client.search(q, imdb, lang, hi, mh, hint)
            note = ""
            if not res and lang == "ea":
                res = client.search(q, imdb, self.sc.LATINO_FALLBACK, hi, mh, hint)
                note = "Sin resultados etiquetados como Latino: se muestran también los de «Español» genérico."
            return res, note
        self._search_task = run_bg(self, work, self._on_results, self._on_error)

    def _on_results(self, payload) -> None:
        results, note = payload
        self._set_busy(-1)
        self.results = results
        self.table.setRowCount(len(results))
        for r, s in enumerate(results):
            tags = "".join(t for t, on in ((" [SDH]", s.hearing_impaired), (" [IA]", s.ai_translated),
                                           (" ★", s.from_trusted)) if on)
            name = QTableWidgetItem(f"{s.release}{tags}")
            name.setToolTip(s.file_name)
            lang = QTableWidgetItem(self.sc.LANG_LABEL.get(s.language, s.language))
            dls = QTableWidgetItem(f"{s.downloads:,}".replace(",", "."))
            dls.setData(Qt.UserRole, s.downloads)
            sync_txt = "✓ Hash exacto" if s.hash_match else "✓ Mismo release" if s.release_match else "—"
            sync = QTableWidgetItem(sync_txt)
            if s.synced:
                sync.setForeground(QColor("#4F6B4F"))
                f = sync.font()
                f.setBold(True)
                sync.setFont(f)
            fps = QTableWidgetItem(f"{s.fps:g}" if s.fps else "—")
            for c, it in enumerate((name, lang, dls, sync, fps)):
                self.table.setItem(r, c, it)
        if results:
            self.table.selectRow(0)
            synced = sum(1 for s in results if s.synced)
            self.status.setText(f"{len(results)} subtítulos" + (f" · {synced} sincronizados con tu versión" if synced
                                                                 else ""))
            if note:
                _banner(self.msg, Level.MUSTARD, note)
        else:
            self.status.setText("Sin resultados.")
            _banner(self.msg, Level.MUSTARD, "No se encontraron subtítulos. Prueba otro idioma, quita el año del "
                                             "título o escribe el IMDb ID (tt…).")

    def _on_error(self, m: str) -> None:
        self._set_busy(-1, "")
        self.status.setText("")
        _banner(self.msg, Level.TERRACOTTA, m)

    # ---------- descarga ----------
    def download(self) -> None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows or self._busy:
            return
        s = self.results[rows[0].row()]
        self._remember()
        lang_code = s.language or self.lang.currentData().split(",")[0]
        if self.rep.source == "file" and self.rep.path:
            dest = self.sc.srt_destination(self.rep.path, lang_code, self.suffix.isChecked())
        else:
            base = (self.rep.stem or self.sc.clean_release_name(s.release) or "subtitulo")
            suffix = f".{self.sc.SUFFIX.get(lang_code, lang_code)}" if self.suffix.isChecked() else ""
            start = str(Path.home() / "Downloads" / f"{base}{suffix}.srt")
            path, _ = QFileDialog.getSaveFileName(self, "Guardar subtítulo", start, "Subtítulos (*.srt)")
            if not path:
                return
            dest = Path(path)
        if dest.exists() and QMessageBox.question(
                self, "Reemplazar subtítulo", f"Ya existe «{dest.name}». ¿Reemplazarlo?") != QMessageBox.Yes:
            return
        self._set_busy(+1, "Descargando subtítulo…")
        client = self.sc.OpenSubtitlesClient(self.cfg)
        cfg, sc = self.cfg, self.sc

        def work():
            try:
                return client.download(s.file_id, dest)
            except sc.SubtitleError as e:
                pw = sc.decrypt_password(cfg.password_dpapi)
                if "sesión no válida" in str(e) and cfg.username and pw:   # token vencido → re-login 1 vez
                    client.login(cfg.username, pw)
                    sc.save_config(cfg)
                    return client.download(s.file_id, dest)
                raise
        self._dl_task = run_bg(self, work, self._on_downloaded, self._on_error)

    def _on_downloaded(self, info: dict) -> None:
        self._set_busy(-1)
        left = info.get("remaining")
        quota = f"  ·  Te quedan {left} descargas hoy." if left is not None else ""
        _banner(self.msg, Level.SAGE, f"✓ Subtítulo guardado en:\n{info['path']}{quota}")
        self.status.setText("Listo.")
        self.subtitleSaved.emit(info["path"])


# --------------------------------------------------------------------------- #
#  Pestaña 1 — Archivo local
# --------------------------------------------------------------------------- #
class LocalTab(QWidget):
    diagnosisShown = Signal(object)

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.reports: dict[str, MediaReport] = {}
        self.errors: dict[str, str] = {}
        self.current: Optional[Diagnosis] = None
        self.probe: Optional[ProbeJob] = None
        self.job: Optional[ConvertJob] = None
        self.bridge = Bridge()
        self.bridge.probeDone.connect(self._on_done)
        self.bridge.probeError.connect(self._on_error)
        self.bridge.probeFinished.connect(lambda: self.status.setText(f"{self.list.count()} archivo(s)"))
        self.bridge.convProgress.connect(self._on_progress)
        self.bridge.convFinished.connect(self._on_conv_finished)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 14, 0, 0)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(10)
        self.drop = DropZone()
        self.drop.pathsDropped.connect(self.add_paths)
        ll.addWidget(self.drop)
        row = QHBoxLayout()
        b_files = QPushButton("Elegir archivos…")
        b_dir = QPushButton("Elegir carpeta…")
        b_files.clicked.connect(self.drop.pick_files)
        b_dir.clicked.connect(self._pick_dir)
        row.addWidget(b_files)
        row.addWidget(b_dir)
        ll.addLayout(row)
        hdr = QHBoxLayout()
        hdr.addWidget(_label("ARCHIVOS ANALIZADOS", "eyebrow", wrap=False))
        hdr.addStretch(1)
        self.status = _label("", "muted", wrap=False)
        hdr.addWidget(self.status)
        ll.addLayout(hdr)
        self.list = QListWidget()
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(lambda cur, _p: cur and self._show(cur.data(Qt.UserRole)))
        ll.addWidget(self.list, 1)
        b_clear = QPushButton("Limpiar lista")
        b_clear.setObjectName("ghost")
        b_clear.clicked.connect(self.clear_list)
        ll.addWidget(b_clear)
        if not ffprobe_path():
            warn = _label("No se encontró ffprobe.exe. Ponlo en la carpeta «bin» junto al programa.")
            warn.setStyleSheet(f"color:{TERRA}; font-weight:600;")
            ll.addWidget(warn)
        left.setMinimumWidth(300)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 0, 0, 0)
        rl.setSpacing(10)
        self.view = ResultsView()
        rl.addWidget(self.view, 1)
        rl.addWidget(self._build_convert_panel())
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([330, 900])

    # ---------- conversión ----------
    def _build_convert_panel(self) -> QFrame:
        self.conv = QFrame()
        self.conv.setObjectName("convert")
        lay = QVBoxLayout(self.conv)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        lay.addWidget(_label("CONVERSIÓN DE AUDIO EN 1 CLIC", "eyebrow", wrap=False))
        self.conv_reason = _label("")
        lay.addWidget(self.conv_reason)
        self.conv_detail = _label("El video y los subtítulos se copian intactos (sin pérdida). Solo se recodifica el "
                                  "audio. Se crea un archivo nuevo junto al original.", "muted")
        lay.addWidget(self.conv_detail)
        row = QHBoxLayout()
        self.keep_orig = QCheckBox("Conservar también las pistas originales (más peso)")
        row.addWidget(self.keep_orig)
        row.addStretch(1)
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setObjectName("ghost")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(lambda: self.job and self.job.cancel())
        self.btn_convert = QPushButton("Convertir audio")
        self.btn_convert.setObjectName("primary")
        self.btn_convert.clicked.connect(self.start_conversion)
        row.addWidget(self.btn_cancel)
        row.addWidget(self.btn_convert)
        lay.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFixedHeight(8)
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.conv_status = _label("", "muted")
        lay.addWidget(self.conv_status)
        self.conv.setVisible(False)
        return self.conv

    def _update_convert_panel(self) -> None:
        d = self.current
        busy = self.job is not None
        self.conv.setVisible(busy or bool(d and d.can_convert and d.convert_track and d.report.source == "file"))
        if d and d.can_convert and not busy:
            target = "AC-3 5.1" if d.convert_codec == "ac3" else "E-AC-3 5.1"
            self.btn_convert.setText(f"Convertir audio a {target}")
            self.conv_reason.setText(d.convert_reason)
            self.btn_convert.setEnabled(bool(ffmpeg_path()))
            self.conv_status.setText("" if ffmpeg_path() else "No se encontró ffmpeg.exe en la carpeta «bin».")
            self.progress.setVisible(False)

    def start_conversion(self) -> None:
        d = self.current
        if not d or not d.convert_track or self.job:
            return
        rep = d.report
        out = output_path_for(rep, d.convert_codec)
        try:
            args = build_ffmpeg_args(rep, d.convert_track, out, d.convert_codec, d.convert_bitrate,
                                     self.keep_orig.isChecked())
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self._out = out
        self.job = ConvertJob(args, rep.duration_s, out, self.bridge.convProgress.emit,
                              self.bridge.convFinished.emit).start()
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.btn_convert.setEnabled(False)
        self.btn_cancel.setVisible(True)
        self.keep_orig.setEnabled(False)
        self.conv_status.setText(f"Convirtiendo → {out.name}")

    def _on_progress(self, pct: float, speed: str) -> None:
        self.progress.setValue(int(pct * 10))
        self.conv_status.setText(f"Convirtiendo → {self._out.name}   ·   {pct:.1f}%"
                                 + (f"   ·   velocidad {speed}" if speed else ""))

    def _on_conv_finished(self, ok: bool, msg: str) -> None:
        self.job = None
        self.btn_cancel.setVisible(False)
        self.btn_convert.setEnabled(True)
        self.keep_orig.setEnabled(True)
        if ok:
            self.progress.setValue(1000)
            self.conv_status.setText(f"Listo: {Path(msg).name}. Analizando el archivo nuevo…")
            self.add_paths([msg], select=msg)
        else:
            self.conv_status.setText(msg if msg == "Conversión cancelada." else "FFmpeg falló:\n" + msg)

    # ---------- análisis ----------
    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Elegir carpeta del SSD")
        if d:
            self.add_paths([d])

    def add_paths(self, paths: list, select: Optional[str] = None) -> None:
        files = collect_media_files(paths)
        if not files:
            self.view.clear("No hay videos", "No se encontraron archivos .mkv / .mp4 en lo seleccionado.")
            return
        if self.probe:
            self.probe.stop()
        self._select = select or (str(files[0]) if self.list.count() == 0 or len(files) == 1 else None)
        for f in files:
            if self._item(str(f)) is None:
                it = QListWidgetItem(f"◌  {f.name}")
                it.setData(Qt.UserRole, str(f))
                it.setToolTip(str(f))
                self.list.addItem(it)
        self.status.setText(f"Analizando {len(files)}…")
        b = self.bridge
        self.probe = ProbeJob(files, b.probeDone.emit, b.probeError.emit, b.probeFinished.emit).start()

    def _item(self, key: str) -> Optional[QListWidgetItem]:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == key:
                return self.list.item(i)
        return None

    def _paint_item(self, path: str) -> None:
        it = self._item(path)
        if not it:
            return
        if path in self.reports:
            d = self.win.diagnose(self.reports[path])
            it.setText(f"●  {Path(path).name}")
            bg, _ = level_colors(d.overall)
            it.setForeground(QColor(bg if d.overall != Level.SAGE else "#5E7A5E"))
        elif path in self.errors:
            it.setText(f"✗  {Path(path).name}")
            it.setForeground(QColor(TERRA))

    def _on_done(self, path: str, rep: MediaReport) -> None:
        self.reports[path] = rep
        self.errors.pop(path, None)
        self._after(path)

    def _on_error(self, path: str, msg: str) -> None:
        self.errors[path] = msg
        self._after(path)

    def _after(self, path: str) -> None:
        self._paint_item(path)
        it = self._item(path)
        if it and (self._select == path or self.list.currentItem() is it):
            self.list.setCurrentItem(it)
            self._show(path)

    def _show(self, path: str, keep_scroll: bool = False) -> None:
        if path in self.reports:
            self.current = self.win.diagnose(self.reports[path])
            self.view.show_diagnosis(self.current, keep_scroll)
            self.diagnosisShown.emit(self.current)
        elif path in self.errors:
            self.current = None
            self.view.clear("No se pudo analizar", f"{Path(path).name}\n\n{self.errors[path]}")
        else:
            self.current = None
            self.view.clear("Analizando…", Path(path).name)
        self._update_convert_panel()

    def refresh(self) -> None:
        """Recalcula todo al cambiar los selectores de equipo."""
        for p in self.reports:
            self._paint_item(p)
        cur = self.list.currentItem()
        if cur:
            self._show(cur.data(Qt.UserRole), keep_scroll=True)

    def clear_list(self) -> None:
        if self.probe:
            self.probe.stop()
        self.list.clear()
        self.reports.clear()
        self.errors.clear()
        self.current = None
        self.view.clear()
        self.status.setText("")
        self._update_convert_panel()


# --------------------------------------------------------------------------- #
#  Pestaña 2 — Texto MediaInfo / NFO
# --------------------------------------------------------------------------- #
PLACEHOLDER = """Pega aquí el reporte de MediaInfo (completo o parcial) o el texto .nfo del release…

General
Complete name    : Pelicula.2023.2160p.UHD.BluRay.REMUX.DV.HDR10.HEVC.TrueHD.Atmos-GRUPO.mkv

Video
Format           : HEVC
HDR format       : Dolby Vision, Version 1.0, dvhe.08.06, BL+RPU, HDR10 compatible

Audio #1
Format           : MLP FBA 16-ch
Language         : English
…"""


class TextTab(QWidget):
    diagnosisShown = Signal(object)

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.report: Optional[MediaReport] = None
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 14, 0, 0)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(10)
        ll.addWidget(_label("MEDIAINFO / NFO — EVALÚA ANTES DE DESCARGAR", "eyebrow", wrap=False))
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(PLACEHOLDER)
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        ll.addWidget(self.editor, 1)
        row = QHBoxLayout()
        b_paste = QPushButton("Pegar y Analizar")
        b_paste.setObjectName("primary")
        b_an = QPushButton("Analizar")
        b_clear = QPushButton("Limpiar")
        b_clear.setObjectName("ghost")
        b_paste.clicked.connect(self.paste_and_analyze)
        b_an.clicked.connect(self.analyze)
        b_clear.clicked.connect(self.clear)
        row.addWidget(b_paste)
        row.addWidget(b_an)
        row.addStretch(1)
        row.addWidget(b_clear)
        ll.addLayout(row)
        ll.addWidget(_label("Atajo: Ctrl+Enter analiza el texto del cuadro.", "muted"))
        QShortcut(QKeySequence("Ctrl+Return"), self.editor, activated=self.analyze)
        left.setMinimumWidth(360)
        split.addWidget(left)
        self.view = ResultsView()
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(6, 0, 0, 0)
        wl.addWidget(self.view)
        split.addWidget(wrap)
        split.setSizes([460, 780])

    def paste_and_analyze(self) -> None:
        clip = QGuiApplication.clipboard().text()
        if clip.strip():
            self.editor.setPlainText(clip)
        self.analyze()

    def analyze(self) -> None:
        text = self.editor.toPlainText()
        if not text.strip():
            self.view.clear("No hay texto", "Copia el reporte de MediaInfo o el .nfo y pulsa «Pegar y Analizar».")
            return
        try:
            self.report = parse_text(text)
        except Exception as e:  # noqa: BLE001
            self.view.clear("No se pudo interpretar el texto", str(e))
            return
        self.refresh(keep_scroll=False)

    def refresh(self, keep_scroll: bool = True) -> None:
        if self.report is None:
            return
        d = self.win.diagnose(self.report)
        self.view.show_diagnosis(d, keep_scroll)
        self.diagnosisShown.emit(d)

    def clear(self) -> None:
        self.editor.clear()
        self.report = None
        self.view.clear()


# --------------------------------------------------------------------------- #
#  Ventana principal
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path("assets/cine_icon.ico")))
        self.resize(1400, 900)
        self.setMinimumSize(1080, 700)
        self.settings = QSettings("AnalizadorCine", "AnalizadorCine")

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(24, 20, 24, 14)
        root.setSpacing(12)

        # ---- Barra superior: título + dos selectores ----
        top = QFrame()
        top.setObjectName("topbar")
        _shadow(top)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(20, 14, 20, 14)
        tl.setSpacing(18)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        t = QLabel(APP_NAME)
        t.setObjectName("h1")
        s = QLabel("Compatibilidad real de películas y series · 100% local")
        s.setObjectName("muted")
        titles.addWidget(t)
        titles.addWidget(s)
        tl.addLayout(titles)
        tl.addStretch(1)
        self.cb_display = QComboBox()
        for p in DISPLAYS:
            self.cb_display.addItem(p.name, p.key)
        self.cb_audio = QComboBox()
        for a in AUDIO_SYSTEMS:
            self.cb_audio.addItem(a.name, a.key)
        for label, cb in (("PANTALLA / REPRODUCTOR DE VIDEO", self.cb_display),
                          ("SISTEMA DE AUDIO / SOUNDBAR", self.cb_audio)):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(_label(label, "eyebrow", wrap=False))
            col.addWidget(cb)
            tl.addLayout(col)
        self.btn_gloss = QPushButton("Glosario")
        self.btn_gloss.setObjectName("ghost")
        self.btn_gloss.setCheckable(True)
        tl.addWidget(self.btn_gloss, 0, Qt.AlignBottom)
        root.addWidget(top)

        self._restore_selection()
        self.cb_display.currentIndexChanged.connect(self._on_profile_changed)
        self.cb_audio.currentIndexChanged.connect(self._on_profile_changed)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.local = LocalTab(self)
        self.text = TextTab(self)
        self.tabs.addTab(self.local, "Analizar Archivo Local (SSD)")
        self.tabs.addTab(self.text, "Analizar Texto MediaInfo")
        root.addWidget(self.tabs, 1)

        foot = QLabel(f"v{__version__}  ·  análisis local  ·  subtítulos vía OpenSubtitles.com  ·  ffprobe {'✓' if ffprobe_path() else '✗'}  "
                      f"·  ffmpeg {'✓' if ffmpeg_path() else '✗'}")
        foot.setStyleSheet(f"color:{MUTED}; font-size:11px;")
        credit = QLabel(f'Creado por <a href="https://github.com/{GITHUB_USER}" style="color:{PRIMARY};'
                        f'text-decoration:none;">@{GITHUB_USER}</a> · '
                        f'<a href="{GITHUB_URL}" style="color:{PRIMARY}; text-decoration:none;">'
                        f'código en GitHub</a>')
        credit.setStyleSheet(f"color:{MUTED}; font-size:11px;")
        credit.setOpenExternalLinks(True)
        credit.setToolTip(GITHUB_URL)
        foot_row = QHBoxLayout()
        foot_row.addWidget(foot)
        foot_row.addStretch(1)
        foot_row.addWidget(credit)
        root.addLayout(foot_row)
        self.setCentralWidget(central)

        self.dock = QDockWidget("GLOSARIO TRADUCTOR", self)
        self.dock.setFeatures(QDockWidget.DockWidgetClosable)
        self.gloss = QTextBrowser()
        self.gloss.setHtml(glossary_html([]))
        self.dock.setWidget(self.gloss)
        self.dock.setMinimumWidth(340)
        self.addDockWidget(Qt.RightDockWidgetArea, self.dock)
        self.dock.hide()
        self.btn_gloss.toggled.connect(self.dock.setVisible)
        self.dock.visibilityChanged.connect(self.btn_gloss.setChecked)
        for tab in (self.local, self.text):
            tab.diagnosisShown.connect(lambda d: self.gloss.setHtml(glossary_html(d.glossary_terms)))
            tab.view.glossaryRequested.connect(lambda: self.btn_gloss.setChecked(True))
        self.local.view.subtitlesRequested.connect(lambda: self.open_subtitles(self.local))
        self.text.view.subtitlesRequested.connect(lambda: self.open_subtitles(self.text))
        self.setAcceptDrops(True)

    # ---- subtítulos OpenSubtitles ----
    def open_subtitles(self, tab) -> None:
        rep = getattr(tab, "report", None) if tab is self.text else (tab.current.report if tab.current else None)
        if rep is None:
            QMessageBox.information(self, APP_NAME, "Primero selecciona o analiza un archivo de video.")
            return
        disp = DISPLAY_BY_KEY.get(self.display_key)
        dlg = SubtitleSearchDialog(self, rep, bool(disp and disp.samsung_usb))

        def saved(path: str) -> None:
            if rep.source == "file" and rep.path and Path(path).parent == Path(rep.path).parent:
                if path not in rep.external_subs:
                    rep.external_subs.insert(0, path)
            elif tab is self.text and path not in rep.external_subs:
                rep.external_subs.insert(0, path)
            tab.refresh()                                  # semáforo de subtítulos → verde
        dlg.subtitleSaved.connect(saved)
        dlg.exec()

    # ---- perfiles ----
    @property
    def display_key(self) -> str:
        return self.cb_display.currentData()

    @property
    def audio_key(self) -> str:
        return self.cb_audio.currentData()

    def diagnose(self, rep: MediaReport) -> Diagnosis:
        return diagnose(rep, self.display_key, self.audio_key)

    def _restore_selection(self) -> None:
        for cb, key, default in ((self.cb_display, "display", DEFAULT_DISPLAY), (self.cb_audio, "audio", DEFAULT_AUDIO)):
            i = cb.findData(self.settings.value(key, default))
            cb.setCurrentIndex(i if i >= 0 else cb.findData(default))

    def _on_profile_changed(self) -> None:
        self.settings.setValue("display", self.display_key)
        self.settings.setValue("audio", self.audio_key)
        self.local.refresh()
        self.text.refresh()

    # ---- soltar en cualquier parte ----
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.tabs.setCurrentWidget(self.local)
            self.local.add_paths(paths)
        elif e.mimeData().hasText():
            self.tabs.setCurrentWidget(self.text)
            self.text.editor.setPlainText(e.mimeData().text())
            self.text.analyze()

    def closeEvent(self, e):
        if self.local.job:
            if QMessageBox.question(self, APP_NAME, "Hay una conversión en curso. ¿Cancelarla y salir?") \
                    != QMessageBox.Yes:
                e.ignore()
                return
            self.local.job.cancel()
            self.local.job.thread.join(timeout=3)
        if self.local.probe:
            self.local.probe.stop()
        super().closeEvent(e)


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(resource_path("assets/cine_icon.ico")))
    apply_theme(app)
    win = MainWindow()
    win.show()
    if len(argv) > 1:
        win.local.add_paths(argv[1:])
    return app.exec()
