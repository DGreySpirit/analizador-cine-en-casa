"""widgets.py — Componentes reutilizables de la interfaz (sin lógica de negocio).

Todo color sale de theme.tokens() en el momento de pintar, así un cambio de tema se refleja al
volver a llamar a set_verdict / set_tracks / refresh.
"""
from __future__ import annotations

import threading
from typing import Callable, Optional

from PySide6.QtCore import (QEasingCurve, QObject, QPoint, QPropertyAnimation, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QGraphicsDropShadowEffect,
                               QGraphicsOpacityEffect, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QSizePolicy, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .analyzer import LEVEL_TEXT, Diagnosis, Level, TrackStatus, Verdict
from .theme import GREY, INK_DARK, PRIMARY, level_hex, level_ink, level_text, tokens

VIDEO_FILTER = "Video (*.mkv *.mp4 *.m4v *.ts *.m2ts *.mov);;Todos (*.*)"


# --------------------------------------------------------------------------- #
#  Utilidades
# --------------------------------------------------------------------------- #
def level_colors(level: Level) -> tuple[str, str]:
    """(fondo, texto) de una pastilla: color activo del nivel + texto con contraste WCAG."""
    if level == Level.GREY:
        return GREY, INK_DARK
    return level_hex(level), level_ink(level)


def level_text_color(level: Level, on: Optional[str] = None, min_ratio: float = 4.5) -> str:
    """Color del nivel legible como texto sobre `on` (superficie de tarjeta por defecto)."""
    return level_text(level, on, min_ratio)


def esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def label(text: str = "", obj: str = "", wrap: bool = True, select: bool = True) -> QLabel:
    lb = QLabel(text)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    if select:
        lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return lb


def button(text: str, kind: str = "", slot: Optional[Callable] = None, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def shadow(w: QWidget) -> None:
    """Relieve sutil (papel sobre papel). En el tema oscuro la sombra es más densa."""
    eff = QGraphicsDropShadowEffect(w)
    eff.setBlurRadius(22)
    eff.setOffset(0, 3)
    eff.setColor(QColor(0, 0, 0, tokens().shadow_alpha))
    w.setGraphicsEffect(eff)


def gold_glow(w: QWidget, blur: int = 26) -> None:
    """Aura dorada de «Máxima Calidad» (sombra sin desplazamiento, visible en tema claro y oscuro)."""
    eff = QGraphicsDropShadowEffect(w)
    eff.setBlurRadius(blur)
    eff.setOffset(0, 0)
    col = QColor(level_hex(Level.MAX))
    col.setAlpha(tokens().gold_glow_alpha)
    eff.setColor(col)
    w.setGraphicsEffect(eff)


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


def set_banner(lb: QLabel, level: Level, text: str) -> None:
    if level == Level.GREY:
        t = tokens()
        lb.setStyleSheet(f"background:{t.surface_alt}; color:{t.text}; border:1px solid {t.border};"
                         "border-radius:8px; padding:9px 12px; font-weight:600;")
    else:
        bg, ink = level_colors(level)
        lb.setStyleSheet(f"background:{bg}; color:{ink}; border-radius:8px; padding:9px 12px; font-weight:600;")
    lb.setText(text)
    lb.setVisible(bool(text))


def soft_banner(lb: QLabel, level: Level, text: str) -> None:
    """Aviso suave: fondo del tema con franja izquierda del color del nivel (texto normal del tema)."""
    t = tokens()
    lb.setStyleSheet(f"background:{t.surface_alt}; color:{t.text}; border-left:4px solid {level_colors(level)[0]};"
                     "border-radius:6px; padding:9px 12px;")
    lb.setText(text)
    lb.setVisible(bool(text))


class _BgTask(QObject):
    ok = Signal(object)
    err = Signal(str)


def run_bg(parent: QObject, fn: Callable, on_ok: Callable, on_err: Callable) -> _BgTask:
    """Ejecuta fn() en threading.Thread(daemon=True); el resultado vuelve al hilo de UI por señal."""
    task = _BgTask(parent)
    task.ok.connect(on_ok)
    task.err.connect(on_err)

    def work() -> None:
        try:
            task.ok.emit(fn())
        except Exception as e:  # noqa: BLE001 - los mensajes ya vienen traducidos
            task.err.emit(str(e))
    threading.Thread(target=work, name="bg-task", daemon=True).start()
    return task


# --------------------------------------------------------------------------- #
#  Íconos SVG de trazo (se recolorean con el tema; usan el plugin qsvg ya incluido)
# --------------------------------------------------------------------------- #
_ICONS = {
    "diagnosis": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/><path d="M8 11h1.5l1-2.5 1.5 5 1-2.5H14"/>',
    "scanner": '<rect x="3.5" y="4" width="17" height="5" rx="1.5"/><rect x="3.5" y="10.5" width="17" height="5" rx="1.5"/>'
               '<rect x="3.5" y="17" width="17" height="3.5" rx="1.2"/><path d="M7 6.5h.01M7 13h.01"/>',
    "guide": '<path d="M5 4.5h9.5a3 3 0 0 1 3 3V20H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h9.5"/><path d="M9 8.5h5"/>',
    "prefs": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "chevron_down": '<path d="M6 9l6 6 6-6"/>',
    "chevron_right": '<path d="M9 6l6 6-6 6"/>',
    "folder": '<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "file": '<path d="M7 3.5h7l4 4v13H7z"/><path d="M14 3.5v4h4"/>',
    "paste": '<rect x="6" y="4.5" width="12" height="16" rx="2"/><path d="M9.5 4.5V3.5h5v1"/><path d="M9 10h6M9 14h6"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
    "moon": '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/>',
}


# Laurel de festival (Nivel 1 · Máxima Calidad): dos ramas con hojas rellenas, monocromo
_LAUREL_BRANCH = ('<path d="M11.4 21.4C6.2 19.8 3.6 15.6 3.9 10.4C4.0 8.2 4.6 6.2 5.6 4.4" fill="none" stroke-width="1.1" stroke-linecap="round"/>'
                  '<path d="M0 -2.6C1.05 -1.3 1.05 1.3 0 2.6C-1.05 1.3 -1.05 -1.3 0 -2.6Z" transform="translate(4.6 5.2) rotate(-8) scale(1.0)" stroke="none"/>'
                  '<path d="M0 -2.6C1.05 -1.3 1.05 1.3 0 2.6C-1.05 1.3 -1.05 -1.3 0 -2.6Z" transform="translate(3.3 9.3) rotate(-24) scale(1.0)" stroke="none"/>'
                  '<path d="M0 -2.6C1.05 -1.3 1.05 1.3 0 2.6C-1.05 1.3 -1.05 -1.3 0 -2.6Z" transform="translate(3.6 13.6) rotate(-44) scale(1.0)" stroke="none"/>'
                  '<path d="M0 -2.6C1.05 -1.3 1.05 1.3 0 2.6C-1.05 1.3 -1.05 -1.3 0 -2.6Z" transform="translate(5.6 17.4) rotate(-64) scale(1.0)" stroke="none"/>'
                  '<path d="M0 -2.6C1.05 -1.3 1.05 1.3 0 2.6C-1.05 1.3 -1.05 -1.3 0 -2.6Z" transform="translate(8.9 20.0) rotate(-84) scale(1.0)" stroke="none"/>'
                  '<path d="M0 -2.6C1.05 -1.3 1.05 1.3 0 2.6C-1.05 1.3 -1.05 -1.3 0 -2.6Z" transform="translate(7.0 8.0) rotate(30) scale(0.78)" stroke="none"/>'
                  '<path d="M0 -2.6C1.05 -1.3 1.05 1.3 0 2.6C-1.05 1.3 -1.05 -1.3 0 -2.6Z" transform="translate(6.6 12.0) rotate(18) scale(0.78)" stroke="none"/>')
LAUREL_TEXT = "★"          # donde solo se puede mostrar texto plano (celdas de tablas)


def laurel_svg(color: str) -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            f'<g fill="{color}" stroke="{color}">{_LAUREL_BRANCH}</g>'
            f'<g fill="{color}" stroke="{color}" transform="translate(24 0) scale(-1 1)">{_LAUREL_BRANCH}</g>'
            '</svg>')


_laurel_cache: dict[tuple[str, int], QPixmap] = {}


def laurel_pixmap(color: str, size: int = 14) -> QPixmap:
    """Laurel del color pedido (el de la tinta de la pastilla), a 2× para pantallas HiDPI."""
    key = (color.upper(), size)
    if key not in _laurel_cache:
        pm = QPixmap()
        svg = laurel_svg(color).replace("<svg ", f'<svg width="{size * 2}" height="{size * 2}" ', 1)
        pm.loadFromData(svg.encode("utf-8"), "SVG")
        pm.setDevicePixelRatio(2)
        _laurel_cache[key] = pm
    return _laurel_cache[key]


def max_pill_border(bg: str) -> str:
    """Modo oscuro: borde de 1 px un poco más claro que la pastilla de Nivel 1 para recortarla del carbón."""
    if tokens().key != "dark":
        return "none"
    return f"1px solid {QColor(bg).lighter(150).name()}"


class KeepColorDelegate(QStyledItemDelegate):
    """Las filas seleccionadas conservan su color de texto (el del veredicto) en vez del de selección."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        fg = index.data(Qt.ForegroundRole)
        if fg is not None:
            brush = fg if isinstance(fg, QBrush) else QBrush(QColor(fg))
            for group in (QPalette.Active, QPalette.Inactive):
                option.palette.setBrush(group, QPalette.HighlightedText, brush)
                option.palette.setBrush(group, QPalette.Text, brush)


def icon(name: str, color: Optional[str] = None, size: int = 20) -> QIcon:
    col = color or tokens().muted
    body = _ICONS.get(name, "")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size * 2}" height="{size * 2}" viewBox="0 0 24 24" '
           f'fill="none" stroke="{col}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
           f'{body}</svg>')
    pm = QPixmap()
    pm.loadFromData(svg.encode("utf-8"), "SVG")
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


# --------------------------------------------------------------------------- #
#  Semáforo
# --------------------------------------------------------------------------- #
class Pill(QLabel):
    _ink: str = INK_DARK
    _laurel = False

    def set_level(self, level: Level, text: Optional[str] = None) -> None:
        bg, ink = level_colors(level)
        self._ink, self._laurel = ink, level == Level.MAX
        self.setText((text or LEVEL_TEXT[level]).upper())
        pad = "4px 12px 4px 32px" if self._laurel else "4px 12px"
        border = max_pill_border(bg) if self._laurel else "none"
        self.setStyleSheet(f"color:{ink}; background:{bg}; border-radius:10px; padding:{pad}; border:{border};"
                           "font-size:11px; font-weight:700; letter-spacing:0.8px;")
        if self._laurel:
            gold_glow(self, 18)
        else:
            self.setGraphicsEffect(None)
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._laurel:                       # laurel SVG con la tinta de contraste de la pastilla
            p = QPainter(self)
            pm = laurel_pixmap(self._ink, 16)
            p.drawPixmap(11, (self.height() - 16) // 2, pm)
            p.end()


class Dot(QLabel):
    """Punto de color del semáforo (para tablas y listas)."""
    def __init__(self, level: Level = Level.GREY, parent=None):
        super().__init__(parent)
        self.setFixedSize(12, 12)
        self.set_level(level)

    def set_level(self, level: Level) -> None:
        self.setStyleSheet(f"background:{level_colors(level)[0]}; border-radius:6px;")
        self.setToolTip(LEVEL_TEXT[level])


class VerdictCard(QFrame):
    """Tarjeta del veredicto: franja de color + titular + qué hacer. El detalle técnico va aparte."""

    def __init__(self, component: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        shadow(self)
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
        self.title = label(component.upper(), "eyebrow", wrap=False)
        self.pill = Pill()
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(self.pill)
        body.addLayout(top)
        self.headline = label("", "h2")
        self.action = label("")
        body.addWidget(self.headline)
        body.addWidget(self.action)
        self.note = label("")
        self.note.setVisible(False)
        body.addWidget(self.note)
        self.buttons = QHBoxLayout()
        self.buttons.setContentsMargins(0, 6, 0, 0)
        self.buttons.addStretch(1)
        body.addLayout(self.buttons)
        outer.addLayout(body, 1)
        self.set_verdict(Verdict(component))

    def set_note(self, text: str, level: Level = Level.GREY) -> None:
        """Aviso extra dentro de la tarjeta (p. ej. el comparador de calidad del audio)."""
        soft_banner(self.note, level, text)

    def add_button(self, btn: QPushButton) -> None:
        self.buttons.insertWidget(self.buttons.count() - 1, btn)

    def set_verdict(self, v: Verdict, component: Optional[str] = None) -> None:
        bg, _ = level_colors(v.level)
        if component:
            self.title.setText(component.upper())
        self.stripe.setStyleSheet(f"background:{bg}; border-top-left-radius:12px; border-bottom-left-radius:12px;")
        self.pill.set_level(v.level, v.label)
        if v.level == Level.MAX:
            gold_glow(self)            # la tarjeta entera brilla
        else:
            shadow(self)
        self.headline.setText(v.headline or "—")
        self.action.setText(v.action)
        self.action.setVisible(bool(v.action))


class CineCard(QFrame):
    """Easter egg: veredicto perfecto con la foto embebida en base64 (carga diferida)."""
    _pixmap: Optional[QPixmap] = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("cine")
        shadow(self)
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
        self.eb = eb = label("VEREDICTO PERFECTO", "eyebrow", wrap=False)
        quote = QLabel("Me atrapaste,\nes cine")
        quote.setObjectName("quote")
        self.sub = label("", "muted")
        rule = QFrame()
        rule.setFixedSize(48, 3)
        rule.setStyleSheet(f"background:{PRIMARY}; border-radius:1px;")
        for w in (eb, quote, rule, self.sub):
            col.addWidget(w)
        col.addStretch(1)
        lay.addLayout(col, 1)

    def show_for(self, d: Diagnosis) -> None:
        if CineCard._pixmap is None:
            import base64
            from .scorsese_b64 import SCORSESE_JPEG_B64
            pm = QPixmap()
            pm.loadFromData(base64.b64decode(SCORSESE_JPEG_B64), "JPG")
            CineCard._pixmap = pm
        self.photo.setPixmap(CineCard._pixmap.scaled(self.photo.size(), Qt.KeepAspectRatioByExpanding,
                                                     Qt.SmoothTransformation))
        bar = "" if d.audio_system.is_none else f" + {d.audio_system.name.split('(')[0].strip()}"
        self.setStyleSheet(f"QFrame#cine {{ border: 2px solid {level_hex(Level.MAX)}; }}")
        self.eb.setText("VEREDICTO PERFECTO · MÁXIMA CALIDAD")
        self.eb.setStyleSheet(f"color:{level_text_color(Level.MAX)}; font-size:11px; font-weight:700;"
                              "letter-spacing:2px;")
        gold_glow(self, 34)
        self.sub.setText(f"Todo óptimo y con Máxima Calidad en {d.display.name}{bar}.")
        self.show()


class TrackTable(QTableWidget):
    """Tabla compacta que crece con su contenido (sin scroll propio)."""

    def __init__(self, headers: list[str], stretch: tuple[int, ...] = (), parent=None):
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels([h.upper() for h in headers])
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
        for i in range(len(headers)):
            h.setSectionResizeMode(i, QHeaderView.Stretch if i in stretch else QHeaderView.ResizeToContents)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)

    def set_rows(self, rows: list[list[str]], levels: Optional[list[Level]] = None) -> None:
        t = tokens()
        self.setRowCount(len(rows))
        for r, cells in enumerate(rows):
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c == 0 and levels:
                    it.setText(f"●  {text}")
                    it.setForeground(QColor(level_text_color(levels[r])))
                elif c == 2:
                    it.setForeground(QColor(t.muted))
                self.setItem(r, c, it)
        self._fit()

    def set_tracks(self, rows: list[TrackStatus]) -> None:
        """Columnas: Pista · Nivel · Formato · Detalles · Veredicto (el nivel va con su color)."""
        t = tokens()
        self.setRowCount(len(rows))
        for r, tr in enumerate(rows):
            color = QColor(level_text_color(tr.level))
            name = tr.level_label
            cells = [f"●  {tr.label}", f"{LAUREL_TEXT} {name}" if tr.level == Level.MAX else name, tr.codec, tr.info,
                     tr.verdict]
            for c, text in enumerate(cells[:self.columnCount()]):
                it = QTableWidgetItem(text)
                if c in (0, 1):
                    it.setForeground(color)
                    if c == 1:
                        f = it.font()
                        f.setBold(True)
                        it.setFont(f)
                elif c == 3:
                    it.setForeground(QColor(t.muted))
                self.setItem(r, c, it)
        self._fit()

    def _fit(self) -> None:
        self.resizeRowsToContents()
        h = self.horizontalHeader().height() + 4 + sum(self.rowHeight(r) for r in range(self.rowCount()))
        self.setFixedHeight(max(h, 40))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()


class Accordion(QWidget):
    """Divulgación progresiva: un botón «Ver …» que despliega un bloque oculto."""
    toggled = Signal(bool)

    def __init__(self, closed_text: str, open_text: str, parent=None):
        super().__init__(parent)
        self._texts = (closed_text, open_text)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.header = QPushButton(closed_text)
        self.header.setObjectName("link")
        self.header.setCheckable(True)
        self.header.setCursor(Qt.PointingHandCursor)
        self.header.toggled.connect(self._on_toggle)
        lay.addWidget(self.header, 0, Qt.AlignLeft)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(10)
        self.body.setVisible(False)
        lay.addWidget(self.body)
        self._paint_icon(False)

    def _paint_icon(self, opened: bool) -> None:
        self.header.setIcon(icon("chevron_down" if opened else "chevron_right", PRIMARY, 16))
        self.header.setIconSize(QSize(16, 16))

    def _on_toggle(self, on: bool) -> None:
        self.body.setVisible(on)
        self.header.setText(self._texts[1 if on else 0])
        self._paint_icon(on)
        self.toggled.emit(on)

    def retheme(self) -> None:
        self._paint_icon(self.header.isChecked())

    def set_open(self, on: bool) -> None:
        self.header.setChecked(on)


class DropZone(QFrame):
    pathsDropped = Signal(list)

    def __init__(self, title: str = "Arrastra aquí un .mkv / .mp4",
                 subtitle: str = "o haz clic para elegirlo", folders: bool = False, parent=None):
        super().__init__(parent)
        self.folders = folders
        self.setObjectName("dropzone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.addStretch(1)
        ic = QLabel("⤓")
        ic.setObjectName("dropicon")
        ic.setAlignment(Qt.AlignCenter)
        t1 = QLabel(title)
        t1.setAlignment(Qt.AlignCenter)
        t1.setStyleSheet("font-size:14px; font-weight:600;")
        t2 = label(subtitle, "muted", select=False)
        t2.setAlignment(Qt.AlignCenter)
        for w in (ic, t1, t2):
            lay.addWidget(w)
        lay.addStretch(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def _hover(self, on: bool) -> None:
        self.setProperty("hover", "true" if on else "false")
        repolish(self)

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
        self.pick()

    def pick(self) -> None:
        if self.folders:
            d = QFileDialog.getExistingDirectory(self, "Elegir carpeta del SSD")
            if d:
                self.pathsDropped.emit([d])
            return
        f, _ = QFileDialog.getOpenFileName(self, "Elegir video", "", VIDEO_FILTER)
        if f:
            self.pathsDropped.emit([f])


# --------------------------------------------------------------------------- #
#  Notificaciones toast (esquina inferior derecha, se van solas)
# --------------------------------------------------------------------------- #
class Toast(QFrame):
    closed = Signal(object)

    def __init__(self, parent: QWidget, text: str, level: Level, ms: int):
        super().__init__(parent)
        t = tokens()
        accent = level_hex(level) if level != Level.GREY else PRIMARY
        self.setStyleSheet(f"QFrame#toast {{ background:{t.surface}; border:1px solid {t.border};"
                           f" border-left:4px solid {accent}; border-radius:10px; }}")
        self.setObjectName("toast")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(10)
        msg = QLabel(text)
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        msg.setMaximumWidth(380)
        msg.setMinimumWidth(min(380, max(200, msg.fontMetrics().horizontalAdvance(text) + 4)))
        lay.addWidget(msg, 1)
        x = QPushButton("✕")
        x.setObjectName("ghost")
        x.setFixedSize(26, 26)
        x.setStyleSheet("padding:0; border:0;")
        x.setCursor(Qt.PointingHandCursor)
        x.clicked.connect(self.dismiss)
        lay.addWidget(x, 0, Qt.AlignTop)
        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(0.0)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._timer = QTimer(self, singleShot=True, interval=ms, timeout=self.dismiss)
        self._closing = False

    def popup(self) -> None:
        self.adjustSize()
        self.show()
        self.raise_()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start()

    def enterEvent(self, e):                 # el puntero encima pausa el cierre automático
        self._timer.stop()

    def leaveEvent(self, e):
        if not self._closing:
            self._timer.start(1500)

    def dismiss(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._anim.stop()
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(0.0)
        self._anim.finished.connect(lambda: (self.closed.emit(self), self.deleteLater()))
        self._anim.start()


class ToastHost(QObject):
    """Apila toasts en la esquina inferior derecha de `window` y los recoloca al redimensionar."""
    MARGIN = 18

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.window = window
        self.toasts: list[Toast] = []
        window.installEventFilter(self)

    def show(self, text: str, level: Level = Level.GREY, ms: int = 3000) -> None:
        t = Toast(self.window, text, level, ms)
        t.closed.connect(self._remove)
        self.toasts.append(t)
        t.popup()
        self._layout()

    def _remove(self, t: Toast) -> None:
        if t in self.toasts:
            self.toasts.remove(t)
        self._layout()

    def _layout(self) -> None:
        y = self.window.height() - self.MARGIN
        for t in reversed(self.toasts):
            t.adjustSize()
            y -= t.height()
            t.move(QPoint(self.window.width() - t.width() - self.MARGIN, y))
            y -= 8

    def eventFilter(self, obj, ev):
        if obj is self.window and ev.type() == ev.Type.Resize:
            self._layout()
        return False
