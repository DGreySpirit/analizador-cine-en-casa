"""audio_dialog.py — «Gestor y Conversor de Pistas de Audio».

Lista todas las pistas de audio del archivo con su idioma, códec, peso estimado y estado en el equipo
elegido. Por cada una se elige Convertir / Conservar intacta / Eliminar y cuál queda por defecto.
La selección inicial la propone el comparador de calidad (analyzer.suggest_audio_plan) y la barra
inferior recalcula el peso del archivo nuevo con cada cambio.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
                               QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from .analyzer import (PLAN_ALL, PLAN_MAIN, PLAN_PREFERRED, PLAN_SMART, Diagnosis, Level, _cname,
                       _convert_target, compare_all, is_commentary, route_track, suggest_audio_plan)
from .config import AppPrefs, effective_bitrate
from .media_engine import (AC3_BITRATES, EAC3_BITRATES, AudioPlan, estimate_plan_bytes, out_channels,
                           track_sizes)
from .models import (ACTION_CONVERT, ACTION_CONVERT_KEEP, ACTION_COPY, ACTION_DROP, AUDIO_LANGUAGE_CHOICES,
                     CONVERTING_ACTIONS, MediaReport,
                     human_size, is_spanish, language_label)
from .theme import level_hex, tokens
from .widgets import Pill, button, esc, label, shadow, soft_banner

CODEC_NAME = {"eac3": "E-AC-3", "ac3": "AC-3"}


def preferred_label(langs: list[str]) -> str:
    """['en', 'es-419', 'es-ES'] → 'Inglés + Español'."""
    names: list[str] = []
    for code in langs:
        name = "Español" if is_spanish(code) else dict(AUDIO_LANGUAGE_CHOICES).get(code, language_label(code))
        if name not in names:
            names.append(name)
    return " + ".join(names) or "mis idiomas"


def _size_text(n: Optional[int], exact: bool = True) -> str:
    if not n:
        return "—"
    return ("" if exact else "~") + human_size(n)


def _rate_text(kbps: Optional[float]) -> str:
    if not kbps:
        return ""
    return f"~{kbps / 1000:.1f} Mb/s" if kbps >= 1000 else f"{kbps:.0f} kb/s"


class AudioTrackDialog(QDialog):
    COLS = ("Pista", "Idioma y título", "Formato", "Peso", "En tu equipo", "Acción", "Por defecto")

    def __init__(self, diag: Diagnosis, prefs: AppPrefs, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.diag = diag
        self.rep: MediaReport = diag.report
        self.disp, self.bar = diag.display, diag.audio_system
        self.prefs = prefs
        self.codec, suggested = _convert_target(self.disp, self.bar)
        self.setWindowTitle("Gestor y Conversor de Pistas de Audio")
        self.setModal(True)
        self.resize(1080, 640)
        t = tokens()
        self.setStyleSheet(f"QDialog {{ background:{t.bg}; }}")
        self.routes = {a.index: route_track(a, self.disp, self.bar) for a in self.rep.audios}
        self.sizes = track_sizes(self.rep)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(12)
        root.addWidget(label("GESTOR Y CONVERSOR DE PISTAS DE AUDIO", "eyebrow", wrap=False))
        root.addWidget(label(esc(self.rep.name), "h2"))
        equipo = self.disp.name + ("" if self.bar.is_none else f"  +  {self.bar.name.split('(')[0].strip()}")
        root.addWidget(label(f"Para {esc(equipo)} · el video y los subtítulos se copian intactos.", "small"))

        # Veredicto comparativo (uno por idioma con pistas problemáticas)
        # Los avisos se crean una sola vez y se reutilizan: un deleteLater() no se ejecuta mientras el
        # diálogo modal está en su exec(), y las copias viejas quedaban flotando sobre la tabla.
        self.banners = QVBoxLayout()
        self.banners.setSpacing(6)
        self.banner_labels: list = []
        root.addLayout(self.banners)

        # Controles: presets de selección + bitrate
        ctl = QHBoxLayout()
        ctl.setSpacing(8)
        ctl.addWidget(label("Selección rápida:", "small", wrap=False))
        self.b_pref = button(f"Solo {preferred_label(prefs.audio_languages)}", "",
                             lambda: self._apply_plan(PLAN_PREFERRED))
        self.b_main = button("Solo idioma principal", "", lambda: self._apply_plan(PLAN_MAIN))
        self.b_all = button("Conservar todas", "", lambda: self._apply_plan(PLAN_ALL))
        for b in (self.b_pref, self.b_main, self.b_all):
            ctl.addWidget(b)
        ctl.addStretch(1)
        ctl.addWidget(label(f"Bitrate {CODEC_NAME[self.codec]}:", "small", wrap=False))
        self.bitrate = QComboBox()
        options = AC3_BITRATES if self.codec == "ac3" else EAC3_BITRATES
        for b in options:
            self.bitrate.addItem(b.replace("k", " kbps"), b)
        start = effective_bitrate(self.codec, suggested, prefs.convert_bitrate)
        i = self.bitrate.findData(start)
        self.bitrate.setCurrentIndex(i if i >= 0 else 0)
        self.bitrate.setEnabled(len(options) > 1)
        self.bitrate.setToolTip("AC-3 llega como máximo a 640 kbps." if self.codec == "ac3" else
                                "Las barras Samsung Q aceptan E-AC-3 hasta 1536 kbps.")
        self.bitrate.currentIndexChanged.connect(self._on_bitrate)
        ctl.addWidget(self.bitrate)
        root.addLayout(ctl)

        # Tabla de pistas
        card = QFrame()
        card.setObjectName("card")
        shadow(card)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("cardInner")
        inner.setStyleSheet("QWidget#cardInner { background: transparent; }")
        self.grid = QGridLayout(inner)
        self.grid.setContentsMargins(18, 12, 18, 12)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(10)
        for c, h in enumerate(self.COLS):
            self.grid.addWidget(label(h.upper(), "eyebrow", wrap=False), 0, c)
        self.grid.setColumnStretch(1, 1)
        self.combos: dict[int, QComboBox] = {}
        self.radios: dict[int, QRadioButton] = {}
        self.defaults = QButtonGroup(self)
        self.defaults.setExclusive(True)
        for r, a in enumerate(self.rep.audios, start=1):
            self._add_row(r, a)
        self.grid.setRowStretch(len(self.rep.audios) + 1, 1)
        sa.setWidget(inner)
        cl.addWidget(sa)
        root.addWidget(card, 1)

        # Ahorro estimado + acciones
        bottom = QHBoxLayout()
        self.savings = label("", "")
        self.savings.setStyleSheet("font-weight:600;")
        bottom.addWidget(self.savings, 1)
        self.b_cancel = button("Cancelar", "ghost", self.reject)
        self.b_start = button("Crear archivo optimizado", "primary", self.accept)
        bottom.addWidget(self.b_cancel)
        bottom.addWidget(self.b_start)
        root.addLayout(bottom)
        self.warning = label("", "small")
        root.addWidget(self.warning)

        self._apply_plan(PLAN_SMART)

    # ---------- filas ----------
    def _add_row(self, r: int, a) -> None:
        route = self.routes[a.index]
        self.grid.addWidget(label(f"Audio #{a.index}", "", wrap=False), r, 0)
        lang = language_label(a.language)
        extra = [x for x in (a.title, "comentario" if is_commentary(a) and not a.title else "") if x]
        self.grid.addWidget(label(esc(" · ".join([lang, *extra])), ""), r, 1)
        fmt = " · ".join(x for x in (_cname(a), _rate_text(a.bitrate_kbps)) if x)
        self.grid.addWidget(label(esc(fmt), "small", wrap=False), r, 2)
        size, exact = self.sizes[a.index]
        sz = label(_size_text(size, exact), "small", wrap=False)
        sz.setToolTip("Peso real (NUMBER_OF_BYTES)" if a.size_bytes else "Estimado con bitrate × duración")
        self.grid.addWidget(sz, r, 3)
        pill = Pill()
        pill.set_level(route.level, route.tag)
        pill.setToolTip(route.msg)
        self.grid.addWidget(pill, r, 4, Qt.AlignLeft)
        combo = QComboBox()
        ch = "5.1" if out_channels(a) == 6 else "2.0"
        combo.addItem(f"Convertir a {CODEC_NAME[self.codec]} {ch}", ACTION_CONVERT)
        combo.addItem(f"Convertir a {CODEC_NAME[self.codec]} {ch} + conservar original", ACTION_CONVERT_KEEP)
        combo.setItemData(1, "Deja la convertida (la que suena en tu equipo) y además la original intacta, "
                             "para un reproductor futuro con passthrough sin pérdida.", Qt.ToolTipRole)
        combo.addItem("Conservar intacta (Copiar)", ACTION_COPY)
        combo.addItem("Eliminar pista", ACTION_DROP)
        combo.setMinimumWidth(300)
        combo.currentIndexChanged.connect(lambda _i, idx=a.index: self._on_action(idx))
        self.combos[a.index] = combo
        self.grid.addWidget(combo, r, 5)
        radio = QRadioButton("")
        radio.setToolTip("Esta pista quedará como principal: el TV la reproduce sola.")
        radio.toggled.connect(lambda on: on and self._refresh())
        self.defaults.addButton(radio, a.index)
        self.radios[a.index] = radio
        self.grid.addWidget(radio, r, 6, Qt.AlignCenter)

    # ---------- lógica ----------
    def _apply_plan(self, mode: str) -> None:
        actions, default = suggest_audio_plan(self.rep, self.disp, self.bar, self.prefs.audio_languages, mode,
                                              self.codec, self.bitrate.currentData())
        for idx, combo in self.combos.items():
            combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(actions.get(idx, ACTION_COPY)))
            combo.blockSignals(False)
        if default in self.radios:
            self.radios[default].setChecked(True)
        self._refresh()

    def _on_action(self, idx: int) -> None:
        self._refresh()

    def _on_bitrate(self) -> None:
        self._refresh()

    def plan(self) -> AudioPlan:
        actions = {idx: c.currentData() for idx, c in self.combos.items()}
        return AudioPlan(actions, self.defaults.checkedId() if self.defaults.checkedId() > 0 else None,
                         self.codec, self.bitrate.currentData())

    def _refresh(self) -> None:
        plan = self.plan()
        kept = plan.kept(self.rep)
        # el radio de una pista eliminada no se puede elegir; si estaba marcado pasa a la primera conservada
        for idx, radio in self.radios.items():
            radio.setEnabled(plan.actions[idx] != ACTION_DROP)
        if kept and (plan.default is None or plan.actions.get(plan.default) == ACTION_DROP):
            self.radios[kept[0].index].setChecked(True)
            return                                     # el toggled vuelve a llamar a _refresh
        self._fill_banners()
        n_conv = sum(1 for a in kept if plan.actions[a.index] in CONVERTING_ACTIONS)
        n_keep = sum(1 for a in kept if plan.actions[a.index] == ACTION_CONVERT_KEEP)
        n_drop = len(self.rep.audios) - len(kept)
        cur, new = estimate_plan_bytes(self.rep, plan)
        if cur and new is not None:
            diff = cur - new
            what = "Ahorro aprox." if diff >= 0 else "Aumento aprox."
            self.savings.setText(f"Peso actual: {human_size(cur)}  →  Estimado nuevo: ~{human_size(new) or '0 B'}  "
                                 f"({what}: {human_size(abs(diff)) or '0 B'})")
        else:
            self.savings.setText("No se pudo estimar el peso (el archivo no informa su duración).")
        if not kept:
            self.savings.setStyleSheet(f"font-weight:600; color:{level_hex(Level.BLOCKED)};")
            self.warning.setText("Todas las pistas están marcadas como «Eliminar»: el archivo quedaría sin audio.")
        else:
            self.savings.setStyleSheet("font-weight:600;")
            parts = [f"{plan.output_count(self.rep)} pista(s) en el archivo nuevo"]
            if n_conv:
                parts.append(f"{n_conv} convertida(s) a {CODEC_NAME[self.codec]} {plan.bitrate}")
            if n_keep:
                parts.append(f"{n_keep} original(es) conservada(s) como pista extra")
            if n_drop:
                parts.append(f"{n_drop} eliminada(s)")
            if plan.default:
                conv = plan.actions.get(plan.default) in CONVERTING_ACTIONS
                parts.append(f"por defecto: Audio #{plan.default}" + (" convertida" if conv else ""))
            self.warning.setText(" · ".join(parts) + ". El original no se modifica.")
        nothing = bool(kept) and n_conv == 0 and n_drop == 0 and \
            plan.default == next((a.index for a in self.rep.audios if a.default), plan.default)
        self.b_start.setEnabled(bool(kept) and not nothing)
        self.b_start.setToolTip("No hay cambios: todas las pistas quedan igual." if nothing else "")

    def _fill_banners(self) -> None:
        cmps = compare_all(self.rep, self.disp, self.bar, self.routes, self.codec, self.bitrate.currentData())
        while len(self.banner_labels) < len(cmps):
            lb = label("", "")
            self.banners.addWidget(lb)              # siempre dentro del layout superior
            self.banner_labels.append(lb)
        for i, lb in enumerate(self.banner_labels):
            if i < len(cmps):
                soft_banner(lb, cmps[i].level, f"<b>{cmps[i].mark}.</b> {esc(cmps[i].message)}")
            else:
                lb.setVisible(False)


def ask_audio_plan(diag: Diagnosis, prefs: AppPrefs, parent: Optional[QWidget] = None) -> Optional[AudioPlan]:
    dlg = AudioTrackDialog(diag, prefs, parent)
    return dlg.plan() if dlg.exec() == QDialog.Accepted else None
