"""Vista «Escáner SSD (Lote)»: una carpeta completa → tabla con la calificación de cada archivo.

* ffprobe corre en un ThreadPoolExecutor de 4 hilos (media_engine.BatchProbeJob); cada resultado vuelve
  al hilo de la interfaz por una señal Qt y reemplaza los «…» de su fila apenas termina.
* Un archivo dañado solo marca su fila como «No se pudo leer»: el resto del lote sigue.
* Al cambiar el equipo de la barra superior o la paleta de colores, la tabla se recalcula y se repinta
  sin volver a ejecutar ffprobe.
* Clic en una fila → panel de detalle con el resumen de Video, Audio y Subtítulos y las acciones
  directas (convertir audio, buscar subtítulos, abrir en Diagnóstico).
"""
from __future__ import annotations

import os

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QPushButton,
                               QProgressBar, QScrollArea, QSplitter, QStyle, QStyledItemDelegate, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..analyzer import GOOD_LEVELS, LEVEL_TEXT, NEEDS_SUBS, Diagnosis, Level, Verdict
from ..media_engine import (BatchProbeJob, ConvertJob, build_plan_args, collect_media_files, ffmpeg_path,
                            output_path_for, plan_output_tag, probe_file)
from ..models import MediaReport, human_duration, human_size
from ..theme import level_hex, level_ink, tokens
from ..widgets import (DropZone, KeepColorDelegate, Pill, button, esc, icon, label, laurel_pixmap, level_text_color,
                       max_pill_border, run_bg, shadow)
from .base import AppContext

COLS = ["ARCHIVO", "PANTALLA", "AUDIO", "SUBTÍTULOS", "VEREDICTO", "TAMAÑO"]
LEVEL_COLS = (1, 2, 3, 4)
ROLE_KEY = Qt.UserRole              # clave de orden (nivel o bytes)
ROLE_PATH = Qt.UserRole + 1         # ruta del archivo (columna 0)
ROLE_LEVEL = Qt.UserRole + 2        # nivel a pintar como pastilla


class _Bridge(QObject):
    done = Signal(str, object)
    error = Signal(str, str)
    finished = Signal()
    convProgress = Signal(float, str)
    convFinished = Signal(bool, str)


class _SortItem(QTableWidgetItem):
    """Ordena por la clave de ROLE_KEY (nivel / bytes); sin clave, por el texto (nunca llama a super)."""

    def __lt__(self, other):
        a, b = self.data(ROLE_KEY), other.data(ROLE_KEY)
        if a is not None and b is not None and a != b:
            return a < b
        if a is None and b is not None:
            return False                       # las filas pendientes van al final
        if b is None and a is not None:
            return True
        return self.text().lower() < other.text().lower()


class LevelPillDelegate(QStyledItemDelegate):
    """Pinta la calificación como una pastilla del color del nivel con texto de contraste automático."""

    def paint(self, painter: QPainter, option, index):
        level = index.data(ROLE_LEVEL)
        if level is None:
            super().paint(painter, option, index)
            return
        self.initStyleOption(option, index)
        text = option.text
        option.text = ""
        style = option.widget.style() if option.widget else None
        if style:
            style.drawControl(QStyle.CE_ItemViewItem, option, painter, option.widget)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        f = QFont(option.font)
        f.setPointSizeF(max(7.5, f.pointSizeF() - 1.5))
        f.setBold(True)
        f.setLetterSpacing(QFont.PercentageSpacing, 104)
        painter.setFont(f)
        fm = painter.fontMetrics()
        label_txt = text.upper()
        laurel = level == Level.MAX
        icon_w = 17 if laurel else 0
        w = min(fm.horizontalAdvance(label_txt) + 20 + icon_w, option.rect.width() - 8)
        h = fm.height() + 8
        r = QRectF(option.rect.x() + 6, option.rect.center().y() - h / 2 + 1, w, h)
        path = QPainterPath()
        path.addRoundedRect(r, h / 2, h / 2)
        painter.fillPath(path, QColor(level_hex(level)))
        ink = level_ink(level)
        if laurel:
            border = max_pill_border(level_hex(level))
            if border != "none":                     # modo oscuro: borde sutil más claro
                painter.setPen(QColor(border.split()[-1]))
                painter.drawPath(path)
            painter.drawPixmap(int(r.x() + 7), int(r.center().y() - 7), laurel_pixmap(ink, 14))
            r = r.adjusted(icon_w, 0, 0, 0)
        painter.setPen(QColor(ink))
        painter.drawText(r, Qt.AlignCenter, fm.elidedText(label_txt, Qt.ElideRight, int(r.width() - 12)))
        painter.restore()

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        if index.data(ROLE_LEVEL) is not None:
            fm = option.fontMetrics
            extra = 16 if index.data(ROLE_LEVEL) == Level.MAX else 0
            return QSize(fm.horizontalAdvance((index.data(Qt.DisplayRole) or "").upper()) + 40 + extra,
                         max(s.height(), 34))
        return QSize(s.width(), max(s.height(), 34))


def _verdict_label(v: Verdict) -> str:
    return v.label if v.level != Level.GREY else "Sin datos"


class DetailPanel(QFrame):
    """Detalle rápido de la fila seleccionada + acciones directas."""
    convertRequested = Signal()
    subtitlesRequested = Signal()
    openRequested = Signal()
    cancelRequested = Signal()
    revealRequested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        shadow(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 16)
        lay.setSpacing(8)
        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.eyebrow = label("DETALLE RÁPIDO", "eyebrow", wrap=False)
        self.name = label("", "h2")
        self.meta = label("", "small")
        for w in (self.eyebrow, self.name, self.meta):
            titles.addWidget(w)
        top.addLayout(titles, 1)
        self.overall = Pill()
        top.addWidget(self.overall, 0, Qt.AlignTop)
        lay.addLayout(top)

        self.rows: dict[str, tuple[Pill, object, object]] = {}
        grid = QHBoxLayout()
        grid.setSpacing(14)
        for key, title in (("tv", "VIDEO"), ("audio", "AUDIO"), ("subs", "SUBTÍTULOS")):
            col = QVBoxLayout()
            col.setSpacing(4)
            head = QHBoxLayout()
            head.addWidget(label(title, "eyebrow", wrap=False))
            head.addStretch(1)
            pill = Pill()
            head.addWidget(pill)
            col.addLayout(head)
            headline = label("", "")
            headline.setStyleSheet("font-weight:600;")
            tech = label("", "small")
            col.addWidget(headline)
            col.addWidget(tech)
            col.addStretch(1)
            box = QWidget()
            box.setLayout(col)
            grid.addWidget(box, 1)
            self.rows[key] = (pill, headline, tech)
        lay.addLayout(grid)

        self.conv_box = QWidget()
        cl = QHBoxLayout(self.conv_box)
        cl.setContentsMargins(0, 4, 0, 0)
        self.conv_status = label("", "small", wrap=False)
        self.conv_bar = QProgressBar()
        self.conv_bar.setRange(0, 1000)
        self.conv_bar.setFixedHeight(6)
        cl.addWidget(self.conv_status)
        cl.addWidget(self.conv_bar, 1)
        cl.addWidget(button("Cancelar", "ghost", self.cancelRequested.emit))
        self.conv_box.setVisible(False)
        lay.addWidget(self.conv_box)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.b_convert = button("Convertir / Optimizar pistas de audio (FFmpeg)", "primary",
                                self.convertRequested.emit)
        self.b_subs = button("Buscar Subtítulos (OpenSubtitles)", "primary", self.subtitlesRequested.emit)
        self.b_open = button("Abrir en Diagnóstico Completo", "", self.openRequested.emit)
        for b in (self.b_convert, self.b_subs):
            actions.addWidget(b)
        actions.addStretch(1)
        self.b_reveal = QPushButton()               # solo ícono: abre el Explorador con el archivo marcado
        self.b_reveal.setObjectName("iconButton")
        self.b_reveal.setToolTip("Abrir ubicación del archivo")
        self.b_reveal.setAccessibleName("Abrir ubicación del archivo")
        self.b_reveal.setCursor(Qt.PointingHandCursor)
        self.b_reveal.setFixedSize(38, 38)
        self.b_reveal.setIconSize(QSize(20, 20))
        self.b_reveal.clicked.connect(self.revealRequested.emit)
        self.retheme()
        actions.addWidget(self.b_reveal)
        actions.addWidget(self.b_open)
        lay.addLayout(actions)
        self.error = label("", "small")
        lay.addWidget(self.error)

    def retheme(self) -> None:
        self.b_reveal.setIcon(icon("folder", tokens().text, 20))

    def show_diagnosis(self, d: Diagnosis, converting: bool) -> None:
        self.retheme()
        self.b_reveal.setVisible(True)
        r = d.report
        self.error.setVisible(False)
        self.name.setText(r.name)
        self.name.setStyleSheet(f"color:{level_text_color(d.overall)};")
        self.meta.setText("  ·  ".join(x for x in [human_size(r.size_bytes), human_duration(r.duration_s),
                                                    r.release_type, r.container] if x))
        self.overall.set_level(d.overall, d.overall_text)
        v = r.video
        vid = []
        if v:
            vid = [v.codec, f"{v.width}×{v.height}" if v.width else "",
                   f"{v.bit_depth}-bit" if v.bit_depth else "", v.hdr_format_raw or v.transfer or "SDR"]
        aud = [f"#{t.index} {t.codec}{' Atmos' if t.atmos else ''} {t.channels_label} {t.language}".strip()
               for t in r.audios[:4]]
        subs = [f"#{t.index} {t.codec} {t.language}{' (forzados)' if t.forced else ''}".strip() for t in r.texts[:4]]
        if r.external_subs:
            subs.insert(0, "Externo: " + Path(r.external_subs[0]).name)
        tech = {"tv": " · ".join(x for x in vid if x) or "Sin pista de video",
                "audio": "\n".join(aud) or "Sin pistas de audio",
                "subs": "\n".join(subs) or "Sin subtítulos"}
        for key, vd in (("tv", d.tv), ("audio", d.audio), ("subs", d.subs)):
            pill, headline, t = self.rows[key]
            pill.set_level(vd.level, _verdict_label(vd))
            headline.setText(vd.headline or "—")
            t.setText(esc(tech[key]).replace("\n", "<br>"))
        if d.audio_compare:
            pill, headline, t = self.rows["audio"]
            t.setText(t.text() + "<br><br>" + "<br>".join(f"<b>{esc(c.mark)}.</b> {esc(c.message)}"
                                                        for c in d.audio_compare))
        self.b_convert.setToolTip("Convierte TrueHD/DTS, elimina idiomas que no usas y elige la pista por defecto.")
        self.b_convert.setVisible(d.can_manage_audio)
        self.b_convert.setEnabled(not converting and bool(ffmpeg_path()))
        self.b_subs.setVisible(d.subs.level in NEEDS_SUBS)
        self.b_open.setVisible(True)

    def show_error(self, path: str, msg: str) -> None:
        self.retheme()
        self.name.setText(Path(path).name)
        self.name.setStyleSheet(f"color:{level_text_color(Level.BLOCKED)};")
        self.meta.setText(path)
        self.overall.set_level(Level.BLOCKED, "No se pudo leer")
        for pill, headline, tech in self.rows.values():
            pill.set_level(Level.GREY, "—")
            headline.setText("—")
            tech.setText("")
        self.error.setText("ffprobe no pudo leer el archivo: " + esc(msg))
        self.error.setVisible(True)
        for b in (self.b_convert, self.b_subs, self.b_open):
            b.setVisible(False)
        self.b_reveal.setVisible(True)              # el archivo dañado también se puede ubicar


class ScannerView(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.reports: dict[str, MediaReport] = {}
        self.errors: dict[str, str] = {}
        self.order: list[str] = []
        self.pending: set[str] = set()
        self.probe: Optional[BatchProbeJob] = None
        self.job: Optional[ConvertJob] = None
        self._conv_src: Optional[str] = None
        self._conv_out: Optional[Path] = None
        self.selected: Optional[str] = None
        self.bridge = b = _Bridge()
        b.done.connect(self._on_done)
        b.error.connect(self._on_error)
        b.finished.connect(self._on_finished)
        b.convProgress.connect(self._on_conv_progress)
        b.convFinished.connect(self._on_conv_finished)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(12)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("Escáner SSD", "title", wrap=False))
        titles.addWidget(label("Revisa una carpeta completa de películas de una sola vez.", "muted"))
        head.addLayout(titles, 1)
        self.b_stop = button("Detener", "ghost", self.stop)
        self.b_clear = button("Limpiar", "ghost", self.clear)
        self.b_pick = button("Elegir carpeta…", "primary", self.pick_folder)
        for w in (self.b_stop, self.b_clear, self.b_pick):
            head.addWidget(w, 0, Qt.AlignTop)
        root.addLayout(head)

        self.drop = DropZone("Arrastra aquí una carpeta del SSD", "o varios archivos .mkv / .mp4 · clic para "
                             "elegir carpeta", folders=True)
        self.drop.setMinimumHeight(96)
        self.drop.pathsDropped.connect(self.scan)
        root.addWidget(self.drop)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.count = label("Aún no hay archivos", "muted", wrap=False)
        bar.addWidget(self.count)
        self.pills = {lv: Pill() for lv in (Level.OPTIMAL, Level.FIXABLE, Level.BLOCKED)}
        for p in self.pills.values():
            bar.addWidget(p)
        bar.addStretch(1)
        self.only_problems = QCheckBox("Mostrar solo archivos con problemas")
        self.only_problems.toggled.connect(self._apply_filter)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filtrar por nombre…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(self._apply_filter)
        bar.addWidget(self.only_problems)
        bar.addWidget(self.search)
        root.addLayout(bar)

        self.progress = QProgressBar()
        self.progress.setFixedHeight(4)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.delegate = LevelPillDelegate(self.table)
        for c in LEVEL_COLS:
            self.table.setItemDelegateForColumn(c, self.delegate)
        self.name_delegate = KeepColorDelegate(self.table)      # ARCHIVO conserva su color al seleccionarla
        self.table.setItemDelegateForColumn(0, self.name_delegate)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in range(1, len(COLS)):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.doubleClicked.connect(lambda _i: self._open_selected())

        self.detail = DetailPanel()
        self.detail.convertRequested.connect(self.start_conversion)
        self.detail.subtitlesRequested.connect(self._search_subs)
        self.detail.openRequested.connect(self._open_selected)
        self.detail.revealRequested.connect(self._reveal_selected)
        self.detail.cancelRequested.connect(lambda: self.job and self.job.cancel())

        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(self.table)
        self.detail_scroll = QScrollArea()             # el detalle nunca se corta: hace scroll
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.NoFrame)
        self.detail_scroll.setWidget(self.detail)
        self.detail_scroll.setMinimumHeight(220)
        self.detail_scroll.setVisible(False)
        split.addWidget(self.detail_scroll)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        root.addWidget(split, 1)
        self.hint = label("Clic en una fila para ver su detalle · doble clic para abrirla en Diagnóstico.", "small")
        root.addWidget(self.hint)

        ctx.profileChanged.connect(self.refresh)
        ctx.themeChanged.connect(lambda _p: self.refresh())
        self._update_summary()
        self._busy(False)

    # ------------------------------------------------------------------ #
    #  Escaneo
    # ------------------------------------------------------------------ #
    def pick_folder(self) -> None:
        self.drop.pick()

    def scan(self, paths: list) -> None:
        files = collect_media_files(paths)
        if not files:
            self.ctx.toast("No se encontraron videos .mkv / .mp4 en lo seleccionado.", Level.FIXABLE)
            return
        new = [f for f in files if str(f) not in self.reports and str(f) not in self.pending]
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        for f in new:
            p = str(f)
            self.errors.pop(p, None)
            if p not in self.order:
                self.order.append(p)
                self._add_row(p)
            self.pending.add(p)
        self.table.setSortingEnabled(sorting)
        if not new:
            self.ctx.toast("Esos archivos ya estaban en la tabla.", Level.GREY)
            return
        if self.probe and not self.probe.stopped and self.probe.thread.is_alive():
            # Ya hay un escaneo en marcha: los nuevos van en un lote aparte
            self.progress.setRange(0, self.progress.maximum() + len(new))
        else:
            self.progress.setRange(0, len(new))
            self.progress.setValue(0)
        b = self.bridge
        self.probe = BatchProbeJob(new, b.done.emit, b.error.emit, b.finished.emit, workers=4).start()
        self._busy(True)
        self._update_summary()
        self._apply_filter()
        self.ctx.toast(f"Analizando {len(new)} archivo(s) con 4 hilos…", Level.GREY)

    def stop(self) -> None:
        if self.probe:
            self.probe.stop()
        for p in list(self.pending):
            self.pending.discard(p)
            self._paint_row(p)
        self._busy(False)
        self._update_summary()

    def clear(self) -> None:
        if self.job:
            self.ctx.toast("Espera a que termine la conversión en curso.", Level.FIXABLE)
            return
        self.stop()
        self.reports.clear()
        self.errors.clear()
        self.order.clear()
        self.pending.clear()
        self.selected = None
        self.table.setRowCount(0)
        self.detail_scroll.setVisible(False)
        self._update_summary()

    def _busy(self, on: bool) -> None:
        self.progress.setVisible(on)
        self.b_stop.setVisible(on)
        self.b_clear.setVisible(not on and bool(self.order))

    def _on_done(self, path: str, rep: MediaReport) -> None:
        if path not in self.pending:
            return                                   # llegó después de «Detener»
        self.pending.discard(path)
        self.reports[path] = rep
        self.errors.pop(path, None)
        self._step(path)

    def _on_error(self, path: str, msg: str) -> None:
        if path not in self.pending:
            return
        self.pending.discard(path)
        self.errors[path] = msg
        self._step(path)

    def _step(self, path: str) -> None:
        self.progress.setValue(self.progress.value() + 1)
        self._paint_row(path)
        self._update_summary()
        self._apply_filter()
        if path == self.selected:
            self._show_detail()

    def _on_finished(self) -> None:
        if self.pending:
            return                                   # aún queda otro lote en marcha
        self._busy(False)
        self._update_summary()
        if self.probe and self.probe.stopped:
            return
        alerts = self._alerts()
        msg = f"Escaneo terminado: {len(self.reports) + len(self.errors)} archivo(s)"
        msg += f", {alerts} con alertas." if alerts else ", todos óptimos."
        self.ctx.toast(msg, Level.FIXABLE if alerts else Level.OPTIMAL)

    # ------------------------------------------------------------------ #
    #  Tabla
    # ------------------------------------------------------------------ #
    def _row_of(self, path: str) -> int:
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.data(ROLE_PATH) == path:
                return r
        return -1

    def _add_row(self, path: str) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        name = _SortItem(Path(path).name)
        name.setData(ROLE_PATH, path)
        name.setToolTip(path)
        self.table.setItem(r, 0, name)
        for c in range(1, len(COLS)):
            it = _SortItem("…")
            it.setForeground(QColor(tokens().muted))
            self.table.setItem(r, c, it)

    def _level_cell(self, level: Level, text: str, tip: str = "") -> _SortItem:
        it = _SortItem(text)
        it.setData(ROLE_LEVEL, int(level) if level != Level.GREY else None)
        it.setData(ROLE_KEY, int(level) if level != Level.GREY else 0)
        if tip:
            it.setToolTip(tip)
        return it

    def _paint_row(self, path: str) -> None:
        r = self._row_of(path)
        if r < 0:
            return
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        name = self.table.item(r, 0)
        f = name.font()
        if path in self.reports:
            rep = self.reports[path]
            d = self.ctx.diagnose(rep)
            name.setText(rep.name or Path(path).name)
            name.setForeground(QColor(level_text_color(d.overall)))
            f.setBold(True)
            name.setData(ROLE_KEY, None)
            for c, v in ((1, d.tv), (2, d.audio), (3, d.subs)):
                self.table.setItem(r, c, self._level_cell(v.level, _verdict_label(v), v.headline))
            self.table.setItem(r, 4, self._level_cell(d.overall, d.overall_text,
                                                      "\n".join(x for x in (d.tv.headline, d.audio.headline,
                                                                            d.subs.headline) if x)))
            size = _SortItem(human_size(rep.size_bytes) or "—")
            size.setData(ROLE_KEY, rep.size_bytes or 0)
            size.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 5, size)
        elif path in self.errors:
            name.setForeground(QColor(level_text_color(Level.BLOCKED)))
            f.setBold(False)
            for c in (1, 2, 3):
                dash = _SortItem("—")
                dash.setForeground(QColor(tokens().muted))
                self.table.setItem(r, c, dash)
            self.table.setItem(r, 4, self._level_cell(Level.BLOCKED, "No se pudo leer", self.errors[path]))
            try:
                size_b = Path(path).stat().st_size
            except OSError:
                size_b = 0
            size = _SortItem(human_size(size_b) or "—")
            size.setData(ROLE_KEY, size_b)
            size.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(r, 5, size)
        else:                                          # pendiente (o detenido antes de analizar)
            name.setForeground(QColor(tokens().muted))
            txt = "…" if path in self.pending else "Sin analizar"
            for c in range(1, len(COLS)):
                it = _SortItem(txt if c == 4 else "…")
                it.setForeground(QColor(tokens().muted))
                self.table.setItem(r, c, it)
        name.setFont(f)
        self.table.setSortingEnabled(sorting)

    def refresh(self) -> None:
        """Equipo o paleta nuevos: recalcula con los reportes ya leídos (sin ffprobe)."""
        for p in self.order:
            self._paint_row(p)
        self.table.viewport().update()
        self._update_summary()
        self._apply_filter()
        if self.selected:
            self._show_detail()

    def _alerts(self) -> int:
        n = sum(1 for rep in self.reports.values() if self.ctx.diagnose(rep).overall not in GOOD_LEVELS)
        return n + len(self.errors)

    def _apply_filter(self) -> None:
        needle = self.search.text().strip().lower()
        only_bad = self.only_problems.isChecked()
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            path = it.data(ROLE_PATH) if it else ""
            hide = bool(needle) and needle not in Path(path).name.lower()
            if only_bad and not hide:
                if path in self.reports:
                    hide = self.ctx.diagnose(self.reports[path]).overall in GOOD_LEVELS
                else:
                    hide = path not in self.errors          # pendiente: se oculta hasta tener resultado
            self.table.setRowHidden(r, hide)

    def _update_summary(self) -> None:
        groups = {Level.OPTIMAL: 0, Level.FIXABLE: 0, Level.BLOCKED: 0}
        for rep in self.reports.values():
            lv = self.ctx.diagnose(rep).overall
            key = Level.OPTIMAL if lv in GOOD_LEVELS else Level.FIXABLE if lv <= Level.FIXABLE else Level.BLOCKED
            groups[key] += 1
        groups[Level.BLOCKED] += len(self.errors)
        total = len(self.order)
        done = len(self.reports) + len(self.errors)
        if not total:
            self.count.setText("Aún no hay archivos")
        else:
            txt = f"{done} archivo(s) analizado(s) · {self._alerts()} con alertas"
            if self.pending:
                txt += f" · {len(self.pending)} en cola"
            self.count.setText(txt)
        names = {Level.OPTIMAL: "óptimos", Level.FIXABLE: "revisar", Level.BLOCKED: "con problemas"}
        for lv, p in self.pills.items():
            p.set_level(lv, f"{groups[lv]} {names[lv]}")
            p.setVisible(bool(done))
        self.only_problems.setEnabled(bool(total))
        self.hint.setVisible(bool(done))
        self.b_clear.setVisible(bool(total) and not self.pending)

    # ------------------------------------------------------------------ #
    #  Detalle y acciones por fila
    # ------------------------------------------------------------------ #
    def _on_select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        it = self.table.item(rows[0].row(), 0)
        self.selected = it.data(ROLE_PATH) if it else None
        self._show_detail()

    def _show_detail(self) -> None:
        p = self.selected
        if p in self.reports:
            self.detail.show_diagnosis(self.ctx.diagnose(self.reports[p]), converting=self.job is not None)
            self.detail_scroll.setVisible(True); self.detail.setVisible(True)
        elif p in self.errors:
            self.detail.show_error(p, self.errors[p])
            self.detail_scroll.setVisible(True); self.detail.setVisible(True)
        else:
            self.detail_scroll.setVisible(False)

    def _open_selected(self) -> None:
        p = self.selected
        if p in self.reports:
            self.ctx.open_in_diagnosis(p, self.reports[p])
        elif p in self.errors:
            self.ctx.toast(self.errors[p], Level.BLOCKED)

    def _reveal_selected(self) -> None:
        """Explorador de Windows con el archivo seleccionado marcado."""
        p = self.selected
        if not p:
            return
        if not Path(p).is_file():
            self.ctx.toast(f"«{Path(p).name}» ya no está en el disco (¿se movió o se borró?).", Level.FIXABLE)
            return
        try:
            import subprocess
            subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
        except OSError as e:
            self.ctx.toast(f"No se pudo abrir el Explorador: {e}", Level.BLOCKED)

    def _search_subs(self) -> None:
        p = self.selected
        if p not in self.reports:
            return
        rep = self.reports[p]

        def saved() -> None:                 # el .srt quedó junto al .mkv → la fila pasa a Óptimo
            self._paint_row(p)
            self._update_summary()
            self._apply_filter()
            if self.selected == p:
                self._show_detail()
        self.ctx.open_subtitles(rep, saved)

    def start_conversion(self) -> None:
        p = self.selected
        if self.job or p not in self.reports:
            return
        d = self.ctx.diagnose(self.reports[p])
        if not d.can_manage_audio:
            return
        from ..audio_dialog import ask_audio_plan          # diferido: solo al abrir el gestor
        plan = ask_audio_plan(d, self.ctx.prefs, self)
        if plan is None or self.job:
            return
        rep = d.report
        out = output_path_for(rep, plan.codec, plan_output_tag(plan))
        try:
            args = build_plan_args(rep, plan, out)
        except ValueError as e:
            self.ctx.toast(str(e), Level.BLOCKED)
            return
        self._conv_src, self._conv_out = p, out
        b = self.bridge
        self.job = ConvertJob(args, rep.duration_s, out, b.convProgress.emit, b.convFinished.emit).start()
        self.detail.conv_status.setText(f"→ {out.name}")
        self.detail.conv_bar.setValue(0)
        self.detail.conv_box.setVisible(True)
        self._show_detail()
        self.ctx.toast(f"Creando «{out.name}»…", Level.GREY)

    def _on_conv_progress(self, pct: float, speed: str) -> None:
        self.detail.conv_bar.setValue(int(pct * 10))
        name = self._conv_out.name if self._conv_out else ""
        self.detail.conv_status.setText(f"{name} · {pct:.1f}%" + (f" · {speed}" if speed else ""))

    def _on_conv_finished(self, ok: bool, msg: str) -> None:
        self.job = None
        self.detail.conv_box.setVisible(False)
        src = self._conv_src
        if not ok:
            self.ctx.toast(msg if msg == "Conversión cancelada." else "FFmpeg falló:\n" + msg,
                           Level.FIXABLE if msg == "Conversión cancelada." else Level.BLOCKED)
            self._show_detail()
            return
        out = str(msg)
        self.ctx.toast(f"Listo: {Path(out).name}. Analizando el archivo nuevo…", Level.OPTIMAL)

        def done(rep: MediaReport) -> None:
            self._replace_row(src, out, rep)

        def err(m: str) -> None:
            self.ctx.toast(f"Se creó «{Path(out).name}», pero no se pudo analizar: {m}", Level.FIXABLE)
        self._conv_task = run_bg(self, lambda: probe_file(out), done, err)

    def _replace_row(self, old: Optional[str], new: str, rep: MediaReport) -> None:
        """La fila del original pasa a mostrar el archivo convertido (el original queda en el disco)."""
        if old in self.order and new not in self.order:
            self.order[self.order.index(old)] = new
            r = self._row_of(old)
            if r >= 0:
                it = self.table.item(r, 0)
                it.setData(ROLE_PATH, new)
                it.setToolTip(f"{new}\n(convertido de {Path(old).name})")
            self.reports.pop(old, None)
        elif new not in self.order:
            self.order.append(new)
            self._add_row(new)
        self.reports[new] = rep
        self.selected = new
        self._paint_row(new)
        self._update_summary()
        self._apply_filter()
        self._show_detail()

    def busy(self) -> bool:
        return self.job is not None

    def shutdown(self) -> None:
        if self.probe:
            self.probe.stop()
        if self.job:
            self.job.cancel()
            self.job.thread.join(timeout=3)
