"""Vista «Preferencias»: apariencia, comportamiento (subtítulos y conversión) y la API de OpenSubtitles.

Todo se guarda al momento en config.json (las preferencias de la app bajo "app", lo de OpenSubtitles en la
raíz, como siempre), así que no hay botón «Aplicar» salvo en el formulario de la API.
"""
from __future__ import annotations

from PySide6.QtCore import QRegularExpression, Qt, Signal
from PySide6.QtGui import QColor, QRegularExpressionValidator
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QLineEdit, QPushButton, QRadioButton, QVBoxLayout, QWidget)

from .. import __version__
from .. import subtitles_client as sc
from ..analyzer import LEVEL_NAME, LEVELS, Level
from ..models import AUDIO_LANGUAGE_CHOICES
from ..theme import FEATURED_PRESETS, LEVEL_PRESETS, PALETTES, PRIMARY, LevelColors, Palette, is_hex, level_hex
from ..widgets import Pill, button, label, repolish, shadow
from .base import AppContext, scroll_page

THEME_TEXT = {"light": ("Modo Claro Editorial", "Fondo crema y tarjetas blancas. Ideal de día."),
              "dark": ("Modo Oscuro Sala de Cine", "Tonos carbón que no encandilan con la luz apagada.")}
BITRATE_TEXT = [("auto", "Automático (según tu barra de sonido)"),
                ("640k", "640 kbps · máximo de AC-3, compatible con todo"),
                ("768k", "768 kbps · más calidad en E-AC-3 (Dolby Digital Plus)"),
                ("1024k", "1024 kbps · E-AC-3 de alta tasa (barras Samsung Q)"),
                ("1536k", "1536 kbps · máximo de E-AC-3 (archivo más pesado)")]


class ThemeTile(QFrame):
    """Tarjeta clicable con una miniatura del tema."""
    clicked = Signal(str)

    def __init__(self, p: Palette):
        super().__init__()
        self.key = p.key
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(240)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        # Miniatura: barra lateral + tarjeta con el semáforo
        mini = QFrame()
        mini.setFixedHeight(92)
        mini.setStyleSheet(f"QFrame {{ background:{p.bg}; border:1px solid {p.border}; border-radius:8px; }}")
        ml = QHBoxLayout(mini)
        ml.setContentsMargins(0, 0, 8, 0)
        ml.setSpacing(8)
        side = QFrame()
        side.setFixedWidth(34)
        side.setStyleSheet(f"QFrame {{ background:{p.sidebar}; border:0; border-right:1px solid {p.border};"
                           "border-top-right-radius:0; border-bottom-right-radius:0; }")
        ml.addWidget(side)
        card = QFrame()
        card.setFixedHeight(56)
        card.setStyleSheet(f"QFrame {{ background:{p.surface}; border:1px solid {p.border}; border-radius:6px; }}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(8, 6, 8, 6)
        cl.setSpacing(5)
        line = QFrame()
        line.setFixedSize(70, 6)
        line.setStyleSheet(f"background:{p.text}; border:0; border-radius:3px;")
        cl.addWidget(line)
        dots = QHBoxLayout()
        dots.setSpacing(5)
        for c in (level_hex(Level.OPTIMAL), level_hex(Level.FIXABLE), level_hex(Level.BLOCKED), PRIMARY):
            d = QFrame()
            d.setFixedSize(16, 8)
            d.setStyleSheet(f"background:{c}; border:0; border-radius:4px;")
            dots.addWidget(d)
        dots.addStretch(1)
        cl.addLayout(dots)
        ml.addWidget(card, 1, Qt.AlignVCenter)
        lay.addWidget(mini)
        title, sub = THEME_TEXT.get(p.key, (p.label, ""))
        lay.addWidget(label(title, "h2", wrap=False, select=False))
        lay.addWidget(label(sub, "small", select=False))

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", "true" if on else "false")
        repolish(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.key)
        super().mousePressEvent(e)


LEVEL_EXAMPLE = {
    Level.MAX: "4K HDR10 nativo en OLED, Atmos completo",
    Level.OPTIMAL: "Formato nativo sin bloqueos, SRT listo",
    Level.ACCEPTABLE: "1080p en panel 4K, pista sin techo",
    Level.FIXABLE: "Cambiar a Audio #2, convertir o bajar un .srt",
    Level.SUBOPTIMAL: "720p en TV 4K, voces cruzadas (AAC 5.1)",
    Level.BLOCKED: "AV1 sin hardware, DV Perfil 5, TrueHD sin respaldo",
    Level.MISSING: "Sin pistas de audio o sin subtítulos",
}


class PresetTile(QFrame):
    """Preset del semáforo: nombre + las 7 muestras de color."""
    clicked = Signal(str)

    def __init__(self, key: str, name: str, colors: tuple[str, ...]):
        super().__init__()
        self.key = key
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(label(name, "h2", wrap=False, select=False))
        sw = QHBoxLayout()
        sw.setSpacing(4)
        for c in colors:
            f = QFrame()
            f.setFixedHeight(16)
            f.setStyleSheet(f"background:{c}; border:0; border-radius:4px;")
            sw.addWidget(f, 1)
        lay.addLayout(sw)
        if key == "cinematografico":
            lay.addWidget(label("Predeterminado", "small", wrap=False, select=False))

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", "true" if on else "false")
        repolish(self)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.key)
        super().mousePressEvent(e)


def _section(lay: QVBoxLayout, eyebrow: str, title: str) -> QVBoxLayout:
    card = QFrame()
    card.setObjectName("card")
    shadow(card)
    cl = QVBoxLayout(card)
    cl.setContentsMargins(22, 18, 22, 20)
    cl.setSpacing(10)
    cl.addWidget(label(eyebrow, "eyebrow", wrap=False))
    cl.addWidget(label(title, "h2"))
    lay.addWidget(card)
    return cl


def _field(parent: QVBoxLayout, title: str, hint: str, widget: QWidget) -> None:
    row = QHBoxLayout()
    row.setSpacing(18)
    col = QVBoxLayout()
    col.setSpacing(2)
    col.addWidget(label(title, "", select=False))
    col.addWidget(label(hint, "small", select=False))
    row.addLayout(col, 1)
    row.addWidget(widget, 0, Qt.AlignVCenter)
    parent.addLayout(row)


class PreferencesView(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        sa, lay = scroll_page()
        root.addWidget(sa)
        lay.addWidget(label("Preferencias", "title", wrap=False))
        lay.addWidget(label("Los cambios se guardan solos en config.json.", "muted"))

        # ---- Apariencia ----
        ap = _section(lay, "APARIENCIA", "Tema de la ventana")
        tiles = QHBoxLayout()
        tiles.setSpacing(14)
        self.tiles = {}
        for key, p in PALETTES.items():
            t = ThemeTile(p)
            t.clicked.connect(self._pick_theme)
            tiles.addWidget(t, 1)
            self.tiles[key] = t
        tiles.addStretch(0)
        ap.addLayout(tiles)

        # ---- Colores del semáforo ----
        lv = _section(lay, "COLORES DEL SEMÁFORO", "Los 7 niveles de calificación")
        lv.addWidget(label("Elige un preset o escribe tus propios colores #RRGGBB. El texto de cada pastilla "
                           "cambia solo a negro o blanco para leerse bien (contraste WCAG).", "small"))
        # Los 4 presets principales en una fila; los otros 7 en una cuadrícula desplegable
        prow = QHBoxLayout()
        prow.setSpacing(12)
        self.presets: dict[str, PresetTile] = {}
        for key in FEATURED_PRESETS:
            prow.addWidget(self._preset_tile(key), 1)
        lv.addLayout(prow)
        more_row = QHBoxLayout()
        self.b_more = button("Ver más presets", "link", self._toggle_more)
        self.more_hint = label("", "small", wrap=False, select=False)
        more_row.addWidget(self.b_more)
        more_row.addSpacing(10)
        more_row.addWidget(self.more_hint)
        more_row.addStretch(1)
        lv.addLayout(more_row)
        self.more_box = QWidget()
        mg = QGridLayout(self.more_box)
        mg.setContentsMargins(0, 0, 0, 0)
        mg.setHorizontalSpacing(12)
        mg.setVerticalSpacing(12)
        extra = [k for k in LEVEL_PRESETS if k not in FEATURED_PRESETS]
        for i, key in enumerate(extra):
            mg.addWidget(self._preset_tile(key), i // 4, i % 4)
        for c in range(4):
            mg.setColumnStretch(c, 1)
        lv.addWidget(self.more_box)
        # Si el preset activo está entre los ocultos, el desplegable arranca abierto
        self._set_more(ctx.prefs.level_preset in extra)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        hex_re = QRegularExpressionValidator(QRegularExpression(r"#?[0-9A-Fa-f]{0,6}"))
        self.level_pills: dict[Level, Pill] = {}
        self.level_swatch: dict[Level, QPushButton] = {}
        self.level_edit: dict[Level, QLineEdit] = {}
        for r, level in enumerate(LEVELS):
            pill = Pill()
            self.level_pills[level] = pill
            grid.addWidget(label(f"Nivel {int(level)}", "small", wrap=False, select=False), r, 0)
            grid.addWidget(pill, r, 1, Qt.AlignLeft)
            grid.addWidget(label(LEVEL_EXAMPLE[level], "small", select=False), r, 2)
            sw = QPushButton()
            sw.setFixedSize(30, 30)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip("Elegir color")
            sw.clicked.connect(lambda _=False, lv_=level: self._pick_color(lv_))
            self.level_swatch[level] = sw
            grid.addWidget(sw, r, 3)
            ed = QLineEdit()
            ed.setValidator(hex_re)
            ed.setFixedWidth(110)
            ed.setPlaceholderText("#RRGGBB")
            ed.editingFinished.connect(lambda lv_=level: self._edit_hex(lv_))
            self.level_edit[level] = ed
            grid.addWidget(ed, r, 4)
        grid.setColumnStretch(2, 1)
        lv.addLayout(grid)

        # ---- Comportamiento ----
        cfg = sc.load_config()
        bh = _section(lay, "COMPORTAMIENTO", "Subtítulos y conversión de audio")
        self.lang = QComboBox()
        for text, code in sc.LANGUAGES:
            self.lang.addItem(text, code)
        i = self.lang.findData(cfg.language)
        self.lang.setCurrentIndex(i if i >= 0 else 0)
        self.lang.setMinimumWidth(300)
        self.lang.currentIndexChanged.connect(self._save_subs)
        _field(bh, "Idioma de subtítulos por defecto",
               "El buscador de OpenSubtitles arranca con este idioma.", self.lang)

        names = QWidget()
        nl = QVBoxLayout(names)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(4)
        self.r_plain = QRadioButton("pelicula.srt")
        self.r_suffix = QRadioButton("pelicula.es.srt")
        self.names = QButtonGroup(self)
        for b in (self.r_plain, self.r_suffix):
            self.names.addButton(b)
            nl.addWidget(b)
        (self.r_suffix if cfg.lang_suffix else self.r_plain).setChecked(True)
        self.names.buttonToggled.connect(lambda _b, on: on and self._save_subs())
        _field(bh, "Nombre del .srt descargado",
               "Sin sufijo, el televisor Samsung lo carga solo. Con sufijo, Plex/Jellyfin detectan el idioma.",
               names)

        self.bitrate = QComboBox()
        for code, text in BITRATE_TEXT:
            self.bitrate.addItem(text, code)
        i = self.bitrate.findData(ctx.prefs.convert_bitrate)
        self.bitrate.setCurrentIndex(i if i >= 0 else 0)
        self.bitrate.setMinimumWidth(300)
        self.bitrate.currentIndexChanged.connect(self._save_bitrate)
        _field(bh, "Bitrate de conversión con FFmpeg",
               "Se usa en el Gestor de pistas de audio. AC-3 nunca supera 640 kbps aunque elijas más.",
               self.bitrate)

        # ---- Idiomas de audio ----
        il = _section(lay, "IDIOMAS DE AUDIO", "Idiomas que conservas")
        il.addWidget(label("El Gestor de pistas de audio conserva estos idiomas (y el idioma original de la "
                           "película) y propone eliminar los demás para ahorrar espacio. También dan nombre al "
                           "botón de selección rápida.", "small"))
        lg = QGridLayout()
        lg.setHorizontalSpacing(18)
        lg.setVerticalSpacing(6)
        self.lang_checks: dict[str, QCheckBox] = {}
        for i, (code, name) in enumerate(AUDIO_LANGUAGE_CHOICES):
            cb = QCheckBox(name)
            cb.setChecked(code in ctx.prefs.audio_languages)
            cb.toggled.connect(lambda on, c=code: self._toggle_language(c, on))
            self.lang_checks[code] = cb
            lg.addWidget(cb, i // 4, i % 4)
        il.addLayout(lg)

        # ---- Actualizaciones ----
        ul = _section(lay, "ACTUALIZACIONES", f"Versión instalada: v{__version__}")
        urow = QHBoxLayout()
        self.auto_update = QCheckBox("Buscar versiones nuevas en GitHub al abrir el programa")
        self.auto_update.setChecked(ctx.prefs.check_updates)
        self.auto_update.toggled.connect(self._save_auto_update)
        urow.addWidget(self.auto_update)
        urow.addStretch(1)
        urow.addWidget(button("Buscar actualizaciones ahora", "", lambda: self.ctx.check_updates(True)))
        ul.addLayout(urow)
        ul.addWidget(label("Solo consulta la página pública del proyecto; no envía datos tuyos.", "small"))

        # ---- OpenSubtitles ----
        osl = _section(lay, "OPENSUBTITLES.COM · API REST v1", "Credenciales de la API")
        osl.addWidget(label("La API Key incluida funciona de inmediato; puedes poner la tuya de "
                            "opensubtitles.com/consumers. Con usuario y contraseña subes el límite diario "
                            "de descargas.", "small"))
        from ..subtitles_ui import OSApiForm          # diferido: solo al abrir Preferencias
        self.api = OSApiForm(self)
        self.api.saved.connect(lambda m: self.ctx.toast(m, Level.OPTIMAL))
        osl.addWidget(self.api)
        lay.addStretch(1)

        ctx.themeChanged.connect(lambda _p: self._mark_theme())
        self._mark_theme()

    # ---------- acciones ----------
    def _mark_theme(self) -> None:
        for key, t in self.tiles.items():
            t.set_selected(key == self.ctx.prefs.theme)
        for key, t in self.presets.items():
            t.set_selected(key == self.ctx.prefs.level_preset)
        if hasattr(self, "more_hint"):
            self._update_more_hint()
        for i, level in enumerate(LEVELS):
            c = LevelColors.colors[i]
            self.level_pills[level].set_level(level, LEVEL_NAME[level])
            self.level_swatch[level].setStyleSheet(f"QPushButton {{ background:{c}; border:1px solid "
                                                   f"{self.palette().mid().color().name()}; border-radius:8px; padding:0; }}")
            ed = self.level_edit[level]
            if not ed.hasFocus():
                ed.setText(c)

    # ---------- semáforo ----------
    def _preset_tile(self, key: str) -> "PresetTile":
        name, cols = LEVEL_PRESETS[key]
        t = PresetTile(key, name, cols)
        t.clicked.connect(self._pick_preset)
        self.presets[key] = t
        return t

    def _set_more(self, on: bool) -> None:
        self.more_box.setVisible(on)
        self.b_more.setText("Ocultar presets  ▴" if on else "Ver más presets  ▾")
        self._update_more_hint()

    def _toggle_more(self) -> None:
        self._set_more(not self.more_box.isVisible())

    def _update_more_hint(self) -> None:
        key = self.ctx.prefs.level_preset
        hidden = key in LEVEL_PRESETS and key not in FEATURED_PRESETS and not self.more_box.isVisible()
        self.more_hint.setText(f"Activo: {LEVEL_PRESETS[key][0]}" if hidden else
                               "Activo: colores personalizados" if key == "custom" else "")

    def _pick_preset(self, key: str) -> None:
        name, cols = LEVEL_PRESETS[key]
        self.ctx.set_level_colors(key, list(cols))
        self.ctx.toast(f"Paleta «{name}» aplicada.", Level.OPTIMAL)

    def _set_level_color(self, level: Level, color: str) -> None:
        cols = list(LevelColors.colors)
        color = color.upper()
        if cols[int(level) - 1] == color:
            return
        cols[int(level) - 1] = color
        match = next((k for k, (_n, c) in LEVEL_PRESETS.items() if list(c) == cols), "custom")
        self.ctx.set_level_colors(match, cols)

    def _edit_hex(self, level: Level) -> None:
        ed = self.level_edit[level]
        txt = ed.text().strip()
        if txt and not txt.startswith("#"):
            txt = "#" + txt
        if is_hex(txt):
            self._set_level_color(level, txt)
        else:
            ed.setText(LevelColors.colors[int(level) - 1])
            self.ctx.toast("Escribe el color como #RRGGBB (6 dígitos hexadecimales).", Level.FIXABLE)

    def _pick_color(self, level: Level) -> None:
        c = QColorDialog.getColor(QColor(LevelColors.colors[int(level) - 1]), self,
                                  f"Color del nivel {int(level)} · {LEVEL_NAME[level]}")
        if c.isValid():
            self._set_level_color(level, c.name())

    def _pick_theme(self, key: str) -> None:
        if key != self.ctx.prefs.theme:
            self.ctx.set_theme(key)

    def _save_subs(self) -> None:
        cfg = sc.load_config()
        cfg.language = self.lang.currentData()
        cfg.lang_suffix = self.r_suffix.isChecked()
        try:
            sc.save_config(cfg)
        except OSError as e:
            self.ctx.toast(f"No se pudo guardar: {e}", Level.BLOCKED)
            return
        self.ctx.toast("Preferencias de subtítulos guardadas.", Level.OPTIMAL)

    def _toggle_language(self, code: str, on: bool) -> None:
        langs = [c for c, _n in AUDIO_LANGUAGE_CHOICES
                 if (c == code and on) or (c != code and c in self.ctx.prefs.audio_languages)]
        if not langs:                               # al menos un idioma
            cb = self.lang_checks[code]
            cb.blockSignals(True)
            cb.setChecked(True)
            cb.blockSignals(False)
            self.ctx.toast("Deja al menos un idioma marcado.", Level.FIXABLE)
            return
        self.ctx.prefs.audio_languages = langs
        self.ctx.save()
        self.ctx.prefsChanged.emit()

    def _save_auto_update(self, on: bool) -> None:
        self.ctx.prefs.check_updates = on
        self.ctx.save()
        self.ctx.toast("Buscará actualizaciones al abrir." if on else "Búsqueda automática desactivada.",
                       Level.OPTIMAL)

    def _save_bitrate(self) -> None:
        self.ctx.prefs.convert_bitrate = self.bitrate.currentData()
        self.ctx.save()
        self.ctx.prefsChanged.emit()
        self.ctx.toast(f"Bitrate de conversión: {self.bitrate.currentText().split(' ·')[0]}.", Level.OPTIMAL)
