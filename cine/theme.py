"""theme.py — Gestor de temas: «Claro Editorial» (por defecto) y «Oscuro Sala de Cine».

Toda la interfaz sale de los tokens de una `Palette`: el QSS global, la QPalette de Qt y los pocos
estilos dinámicos (franjas del semáforo, banners).

El semáforo tiene 7 niveles (cine.analyzer.Level) con colores editables en Preferencias: tres presets
(«Matiz Cinematográfico» por defecto) o 7 campos #RRGGBB, iguales en los dos temas. El texto dentro de
una pastilla se elige con `get_contrasting_text_color` (contraste WCAG), y el texto coloreado sobre el
fondo (títulos, tablas) se ajusta con `readable_on` hasta llegar al contraste mínimo.
"""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

FONT = '"Segoe UI Variable Text", "Segoe UI", sans-serif'
DISPLAY_FONT = '"Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", sans-serif'
SERIF = '"Georgia", "Cambria", serif'
MONO = '"Cascadia Mono", "Consolas", monospace'

PRIMARY, PRIMARY_HOVER = "#DF5830", "#F56A3F"
GREY = "#A8A29E"                             # «Sin datos»
INK_DARK, INK_LIGHT = "#141413", "#FFFFFF"   # texto sobre una pastilla de color

# ---- Paletas del semáforo: 7 colores, nivel 1 (Máxima Calidad) → nivel 7 (Faltante) ----
LEVEL_PRESETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "cinematografico": ("Matiz Cinematográfico",
                        ("#D9A420", "#84A98C", "#3A5A40", "#E09F5A", "#D17A45", "#D65A4A", "#B53D32")),
    "editorial": ("Armonía Editorial",
                  ("#EAB308", "#7FB069", "#3D6B52", "#E89B4C", "#D97236", "#E05A47", "#C84630")),
    "separacion": ("Alta Separación",
                   ("#F59E0B", "#65A30D", "#2F6F4E", "#F58A3E", "#EA6A2C", "#E14B4B", "#B8332A")),
}
DEFAULT_PRESET = "cinematografico"
_HEX_RE = __import__("re").compile(r"^#[0-9A-Fa-f]{6}$")


def is_hex(value: str) -> bool:
    return bool(_HEX_RE.match(value or ""))


def _channel(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_color: str) -> float:
    """Luminancia relativa WCAG 2.x de un color #RRGGBB."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def get_contrasting_text_color(hex_color: str) -> str:
    """#141413 o #FFFFFF, el que tenga más contraste WCAG sobre `hex_color`."""
    if not is_hex(hex_color):
        return INK_DARK
    return INK_DARK if contrast_ratio(hex_color, INK_DARK) >= contrast_ratio(hex_color, INK_LIGHT) else INK_LIGHT


def _mix(a: str, b: str, t: float) -> str:
    ha, hb = a.lstrip("#"), b.lstrip("#")
    out = (round(int(ha[i:i + 2], 16) * (1 - t) + int(hb[i:i + 2], 16) * t) for i in (0, 2, 4))
    return "#" + "".join(f"{v:02X}" for v in out)


def readable_on(hex_color: str, bg: str, min_ratio: float = 4.5) -> str:
    """El mismo tono, oscurecido (fondo claro) o aclarado (fondo oscuro) lo justo para leerse sobre `bg`.
    4.5:1 para texto normal, 3:1 para texto grande (títulos)."""
    if not is_hex(hex_color) or contrast_ratio(hex_color, bg) >= min_ratio:
        return hex_color
    target = INK_DARK if luminance(bg) > 0.4 else INK_LIGHT
    for step in range(1, 21):
        c = _mix(hex_color, target, step / 20)
        if contrast_ratio(c, bg) >= min_ratio:
            return c
    return target


class LevelColors:
    """Colores activos del semáforo (los 7 niveles). Los fija ThemeManager desde las preferencias."""
    colors: tuple[str, ...] = LEVEL_PRESETS[DEFAULT_PRESET][1]

    @classmethod
    def set(cls, colors) -> None:
        vals = tuple(colors or ())
        default = LEVEL_PRESETS[DEFAULT_PRESET][1]
        cls.colors = tuple(c.upper() if is_hex(c) else default[i] for i, c in
                           enumerate((vals + default)[:7]))


def level_hex(level: int) -> str:
    """Color del nivel 1-7 (0 = sin datos → gris)."""
    return LevelColors.colors[level - 1] if 1 <= int(level) <= 7 else GREY


def level_ink(level: int) -> str:
    return get_contrasting_text_color(level_hex(level))


@dataclass(frozen=True)
class Palette:
    key: str
    label: str
    bg: str
    surface: str
    surface_alt: str        # hover / filas alternas
    border: str
    border_soft: str        # separadores de filas
    text: str
    muted: str
    disabled: str
    accent_soft: str        # selección / hover con tinte del acento
    accent_soft_border: str
    warn_bg: str            # avisos amarillos suaves
    warn_border: str
    scroll: str
    dash: str               # borde de la zona de arrastre
    sidebar: str
    shadow_alpha: int
    gold_glow_alpha: int = 170      # intensidad del aura de «Máxima Calidad»


LIGHT = Palette(
    key="light", label="Modo Claro Editorial",
    bg="#F3EFEA", surface="#FFFFFF", surface_alt="#FAF8F5", border="#DCD7CE", border_soft="#EEEAE4",
    text="#1C1917", muted="#57534E", disabled="#A8A29E",
    accent_soft="#FBEAE4", accent_soft_border="#F0C9B8", warn_bg="#FBF3DF", warn_border="#EBD69A",
    scroll="#CFC9BF", dash="#C9C2B6", sidebar="#EBE6DF", shadow_alpha=22, gold_glow_alpha=190,
)
DARK = Palette(
    key="dark", label="Modo Oscuro Cine",
    bg="#141413", surface="#1E1D1B", surface_alt="#252421", border="#2E2C29", border_soft="#2A2926",
    text="#F5F2EB", muted="#A8A29E", disabled="#6B6660",
    accent_soft="#3A231B", accent_soft_border="#6B3423", warn_bg="#2E2714", warn_border="#5C4B1C",
    scroll="#3D3A36", dash="#4A4641", sidebar="#191817", shadow_alpha=90, gold_glow_alpha=150,
)
PALETTES = {p.key: p for p in (LIGHT, DARK)}


def _chevron_file(color: str, key: str) -> str:
    """El flecha del QComboBox es un SVG: se genera con el color del tema (QSS solo acepta archivos)."""
    p = Path(tempfile.gettempdir()) / f"analizadorcine_chevron_{key}.svg"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="8" viewBox="0 0 12 8">'
           f'<path d="M1 1.5 6 6.5 11 1.5" fill="none" stroke="{color}" stroke-width="1.8" '
           f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    try:
        if not p.exists() or p.read_text(encoding="utf-8") != svg:
            p.write_text(svg, encoding="utf-8")
    except OSError:
        pass
    return str(p).replace("\\", "/")


def build_qss(t: Palette) -> str:
    chevron = _chevron_file(PRIMARY, t.key)
    return f"""
* {{ font-family: {FONT}; font-size: 13px; color: {t.text}; }}
QMainWindow, QDialog, QStackedWidget, QWidget#page {{ background: {t.bg}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border}; padding: 6px; }}

QPushButton {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; padding: 8px 16px;
              font-weight: 600; }}
QPushButton:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
QPushButton:pressed {{ background: {t.surface_alt}; }}
QPushButton:disabled {{ color: {t.disabled}; border-color: {t.border}; }}
QPushButton#primary {{ background: {PRIMARY}; color: #FFFFFF; border: 0; }}
QPushButton#primary:hover {{ background: {PRIMARY_HOVER}; color: #FFFFFF; }}
QPushButton#primary:disabled {{ background: {t.disabled}; color: #FFFFFF; }}
QPushButton#ghost {{ background: transparent; color: {t.muted}; font-weight: 500; }}
QPushButton#ghost:hover {{ color: {PRIMARY}; border-color: {PRIMARY}; }}
QPushButton#ghost:checked {{ color: {PRIMARY}; border-color: {PRIMARY}; background: {t.accent_soft}; }}
QPushButton#link {{ background: transparent; border: 0; padding: 4px 0; color: {PRIMARY}; font-weight: 600;
                   text-align: left; }}
QPushButton#link:hover {{ color: {PRIMARY_HOVER}; }}
QPushButton#segment {{ background: transparent; border: 1px solid {t.border}; border-radius: 16px;
                      padding: 7px 18px; color: {t.muted}; }}
QPushButton#segment:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; color: #FFFFFF; }}
QPushButton#segment:hover:!checked {{ color: {t.text}; border-color: {PRIMARY}; }}

/* Barra lateral */
QFrame#sidebar {{ background: {t.sidebar}; border-right: 1px solid {t.border}; }}
QPushButton#nav {{ background: transparent; border: 0; border-radius: 10px; padding: 10px 14px;
                  text-align: left; color: {t.muted}; font-weight: 600; font-size: 13px; }}
QPushButton#nav:hover {{ background: {t.surface_alt}; color: {t.text}; }}
QPushButton#nav:checked {{ background: {t.surface}; color: {PRIMARY}; border: 1px solid {t.border}; }}
QLabel#brand {{ font-family: {DISPLAY_FONT}; font-size: 15px; font-weight: 700; }}
QLabel#sidefoot {{ color: {t.muted}; font-size: 11px; }}

QComboBox {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; padding: 7px 12px;
            min-width: 200px; font-weight: 600; }}
QComboBox:hover {{ border-color: {PRIMARY}; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QComboBox::down-arrow {{ image: url({chevron}); width: 12px; height: 8px; margin-right: 10px; }}
QComboBox QAbstractItemView {{ background: {t.surface}; border: 1px solid {t.border}; padding: 4px;
                              selection-background-color: {t.accent_soft}; selection-color: {t.text}; outline: 0; }}

QLineEdit {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; padding: 7px 10px; }}
QLineEdit:focus {{ border-color: {PRIMARY}; }}
QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; padding: 6px;
    selection-background-color: {t.accent_soft}; selection-color: {t.text}; }}
QPlainTextEdit {{ font-family: {MONO}; font-size: 12px; }}
QListWidget::item {{ padding: 8px 6px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {t.accent_soft}; color: {t.text}; }}
QListWidget::item:hover {{ background: {t.surface_alt}; }}
QTableWidget {{ gridline-color: transparent; padding: 0; alternate-background-color: {t.surface_alt}; }}
QTableWidget::item {{ padding: 6px; border-bottom: 1px solid {t.border_soft}; }}
QTableWidget::item:selected {{ background: {t.accent_soft}; color: {t.text}; }}
QHeaderView::section {{ background: {t.surface}; color: {t.muted}; border: 0; border-bottom: 1px solid {t.border};
                       padding: 8px 6px; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QTableCornerButton::section {{ background: {t.surface}; border: 0; }}

QScrollArea {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.scroll}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t.disabled}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.scroll}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QProgressBar {{ background: {t.border_soft}; border: 0; border-radius: 4px; color: transparent; }}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 4px; }}
QCheckBox, QRadioButton {{ spacing: 8px; color: {t.muted}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {t.border}; border-radius: 4px; background: {t.surface}; }}
QCheckBox::indicator:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; }}
QRadioButton::indicator {{ width: 16px; height: 16px; border: 1px solid {t.border}; border-radius: 8px; background: {t.surface}; }}
QRadioButton::indicator:checked {{ border: 1px solid {PRIMARY};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 {PRIMARY}, stop:0.48 {PRIMARY},
                                stop:0.55 {t.surface}, stop:1 {t.surface}); }}

QSplitter::handle {{ background: {t.bg}; }}
QSplitter::handle:horizontal {{ width: 12px; }}

QFrame#card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#topbar {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 14px; }}
QFrame#dropzone {{ background: {t.surface}; border: 1.5px dashed {t.dash}; border-radius: 14px; }}
QFrame#dropzone[hover="true"] {{ border: 1.5px dashed {PRIMARY}; background: {t.accent_soft}; }}
QFrame#convert {{ background: {t.accent_soft}; border: 1px solid {t.accent_soft_border}; border-radius: 12px; }}
QFrame#cine {{ background: {t.surface}; border: 2px solid {level_hex(1)}; border-radius: 14px; }}
QFrame#tile {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#tile[selected="true"] {{ border: 2px solid {PRIMARY}; }}
QFrame#rule {{ background: {t.border}; }}
QLabel#notes {{ background: {t.warn_bg}; border: 1px solid {t.warn_border}; border-radius: 10px;
               padding: 10px 14px; font-size: 12px; }}
QLabel#muted {{ color: {t.muted}; }}
QLabel#small {{ color: {t.muted}; font-size: 12px; }}
QLabel#eyebrow {{ color: {t.muted}; font-size: 11px; font-weight: 600; letter-spacing: 1.6px; }}
QLabel#h1 {{ font-family: {DISPLAY_FONT}; font-size: 21px; font-weight: 600; }}
QLabel#h2 {{ font-family: {DISPLAY_FONT}; font-size: 15px; font-weight: 600; }}
QLabel#title {{ font-family: {DISPLAY_FONT}; font-size: 26px; font-weight: 600; }}
QLabel#quote {{ font-family: {SERIF}; font-size: 34px; font-style: italic; }}
QLabel#dropicon {{ font-size: 30px; color: {PRIMARY}; }}
QLabel#tag {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 6px; padding: 3px 9px;
             font-family: {MONO}; font-size: 12px; }}
"""


def _qpalette(t: Palette) -> QPalette:
    pal = QPalette()
    for role, col in ((QPalette.Window, t.bg), (QPalette.WindowText, t.text), (QPalette.Base, t.surface),
                      (QPalette.AlternateBase, t.surface_alt), (QPalette.Text, t.text),
                      (QPalette.Button, t.surface), (QPalette.ButtonText, t.text),
                      (QPalette.Highlight, PRIMARY), (QPalette.HighlightedText, "#FFFFFF"),
                      (QPalette.ToolTipBase, t.surface), (QPalette.ToolTipText, t.text),
                      (QPalette.PlaceholderText, t.disabled), (QPalette.Link, PRIMARY)):
        pal.setColor(role, QColor(col))
    return pal


class ThemeManager(QObject):
    """Aplica el tema a toda la app y avisa a las vistas para que repinten sus estilos dinámicos."""
    changed = Signal(object)         # Palette

    _instance: "ThemeManager | None" = None

    def __init__(self, key: str = "light"):
        super().__init__()
        self.palette: Palette = PALETTES.get(key, LIGHT)
        ThemeManager._instance = self

    @classmethod
    def current(cls) -> Palette:
        return cls._instance.palette if cls._instance else LIGHT

    def apply(self, app: QApplication, key: str | None = None, level_colors=None) -> None:
        if key:
            self.palette = PALETTES.get(key, LIGHT)
        if level_colors is not None:
            LevelColors.set(level_colors)
        app.setStyle("Fusion")
        app.setPalette(_qpalette(self.palette))
        app.setStyleSheet(build_qss(self.palette))
        self.changed.emit(self.palette)


def tokens() -> Palette:
    return ThemeManager.current()


def level_text(level: int, on: str | None = None, min_ratio: float = 4.5) -> str:
    """Color del nivel legible como texto sobre `on` (por defecto, la superficie de las tarjetas)."""
    if not 1 <= int(level) <= 7:
        return tokens().muted
    return readable_on(level_hex(level), on or tokens().surface, min_ratio)
