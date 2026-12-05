"""Vista «Diagnóstico»: un archivo (.mkv/.mp4) o un MediaInfo pegado → veredicto en lenguaje natural.

Divulgación progresiva: primero el resumen y las tarjetas; los datos crudos (codec_id, bitrate,
channel_layout…) quedan dentro de «Ver pistas técnicas detalladas». Las acciones de solución
(convertir audio, buscar subtítulos) solo aparecen cuando el diagnóstico las pide.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QProgressBar, QSplitter, QStackedWidget, QVBoxLayout,
                               QWidget)

from ..analyzer import NEEDS_SUBS, Diagnosis, Level, parse_text
from ..media_engine import (VIDEO_EXTS, ConvertJob, ProbeJob, build_plan_args, ffmpeg_path, ffprobe_path,
                            output_path_for, plan_output_tag)
from ..models import MediaReport, human_duration, human_size
from ..widgets import (Accordion, CineCard, DropZone, KeepColorDelegate, Pill, TrackTable, VerdictCard, button, esc, label,
                       level_colors, level_text_color)
from ..theme import tokens
from .base import AppContext, scroll_page

PLACEHOLDER = """Pega aquí el reporte de MediaInfo (completo o parcial) o el .nfo del release…

General
Complete name    : Pelicula.2023.2160p.UHD.BluRay.REMUX.DV.HDR10.HEVC.TrueHD.Atmos-GRUPO.mkv

Video
Format           : HEVC
HDR format       : Dolby Vision, Version 1.0, dvhe.08.06, BL+RPU, HDR10 compatible

Audio #1
Format           : MLP FBA 16-ch
Language         : English
…"""



class _Bridge(QObject):
    """Hilo daemon → UI: Qt entrega estas señales en el hilo principal."""
    probeDone = Signal(str, object)
    probeError = Signal(str, str)
    convProgress = Signal(float, str)
    convFinished = Signal(bool, str)


# --------------------------------------------------------------------------- #
#  Panel de resultados
# --------------------------------------------------------------------------- #
class ResultsPanel(QWidget):
    convertRequested = Signal()
    subtitlesRequested = Signal()
    copyRequested = Signal(str, str)          # texto, descripción

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll, lay = scroll_page((6, 2, 14, 24), 12)
        outer.addWidget(self.scroll)
        self.diag: Optional[Diagnosis] = None

        # Estado vacío
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(0, 40, 0, 0)
        el.setSpacing(8)
        self.empty_title = label("Aún no hay análisis", "title")
        self.empty_sub = label("Arrastra un .mkv o pega un MediaInfo: el veredicto aparecerá aquí.", "muted")
        self.empty_keys = label("Ctrl+O abrir archivo  ·  Ctrl+V pegar y analizar MediaInfo  ·  "
                                "Ctrl+, preferencias", "small")
        for w in (self.empty_title, self.empty_sub, self.empty_keys):
            el.addWidget(w)
        el.addStretch(1)
        lay.addWidget(self.empty)

        # Resultado
        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(12)
        self.eyebrow = label("RESULTADO", "eyebrow", wrap=False)
        self.name = label("", "h1")
        self.meta = label("", "muted")
        for w in (self.eyebrow, self.name, self.meta):
            bl.addWidget(w)

        tools = QHBoxLayout()
        tools.setSpacing(8)
        self.b_copy_srt = button("Copiar nombre .srt", "ghost",
                                 lambda: self.copyRequested.emit(self.diag.srt_filename, "Nombre del .srt"))
        self.b_copy_title = button("Copiar título para buscar", "ghost",
                                   lambda: self.copyRequested.emit(self.diag.search_title, "Título"))
        self.b_subs_secondary = button("Buscar otros subtítulos", "ghost", self.subtitlesRequested.emit)
        for b in (self.b_copy_srt, self.b_copy_title, self.b_subs_secondary):
            tools.addWidget(b)
        tools.addStretch(1)
        bl.addLayout(tools)

        self.notes = label("", "notes")
        bl.addWidget(self.notes)

        ov = QHBoxLayout()
        ov.addWidget(label("VEREDICTO EJECUTIVO", "eyebrow", wrap=False))
        ov.addStretch(1)
        self.overall = Pill()
        ov.addWidget(self.overall)
        bl.addLayout(ov)

        self.cine = CineCard()
        bl.addWidget(self.cine)
        self.card_tv = VerdictCard("Pantalla")
        self.card_bar = VerdictCard("Audio")
        self.card_subs = VerdictCard("Subtítulos")
        self.b_convert = button("Convertir / Optimizar pistas de audio (FFmpeg)", "primary",
                                self.convertRequested.emit)
        self.card_bar.add_button(self.b_convert)
        self.b_subs = button("Buscar Subtítulos en OpenSubtitles", "primary", self.subtitlesRequested.emit)
        self.card_subs.add_button(self.b_subs)
        bl.addWidget(self.card_tv)
        bl.addWidget(self.card_bar)
        self.convert_slot = QVBoxLayout()           # aquí se inserta el panel de conversión en curso
        bl.addLayout(self.convert_slot)
        bl.addWidget(self.card_subs)

        # Divulgación progresiva
        self.more = Accordion("Ver pistas técnicas detalladas", "Ocultar pistas técnicas")
        ml = self.more.body_layout
        self.detail_text = label("", "small")
        ml.addWidget(self.detail_text)
        self.lbl_lang = label("IDIOMAS DE AUDIO", "eyebrow", wrap=False)
        self.lang_text = label("")
        ml.addWidget(self.lbl_lang)
        ml.addWidget(self.lang_text)
        self.lbl_audio = label("PISTAS DE AUDIO", "eyebrow", wrap=False)
        self.audio_table = TrackTable(["Pista", "Nivel", "Formato", "Detalles", "Veredicto"], stretch=(3, 4))
        self.lbl_text = label("PISTAS DE SUBTÍTULOS", "eyebrow", wrap=False)
        self.text_table = TrackTable(["Pista", "Nivel", "Formato", "Detalles", "Veredicto"], stretch=(3, 4))
        self.no_text = label("Sin pistas de subtítulos internas.", "muted")
        self.lbl_raw = label("DATOS CRUDOS DEL ARCHIVO", "eyebrow", wrap=False)
        self.raw_table = TrackTable(["Pista", "Codec ID", "Bitrate", "Canales / layout", "Idioma", "Título"],
                                    stretch=(5,))
        for w in (self.lbl_audio, self.audio_table, self.lbl_text, self.text_table, self.no_text,
                  self.lbl_raw, self.raw_table):
            ml.addWidget(w)
        bl.addWidget(self.more)
        bl.addStretch(1)
        lay.addWidget(self.body)
        self.clear()

    # ---------- estados ----------
    def clear(self, title: str = "Aún no hay análisis",
              sub: str = "Arrastra un .mkv o pega un MediaInfo: el veredicto aparecerá aquí.") -> None:
        self.diag = None
        self.empty_title.setText(title)
        self.empty_sub.setText(sub)
        self.empty.setVisible(True)
        self.body.setVisible(False)

    def show_diagnosis(self, d: Diagnosis, can_convert_file: bool, keep_scroll: bool = False) -> None:
        self.diag = d
        r = d.report
        self.empty.setVisible(False)
        self.body.setVisible(True)
        src = {"file": "Archivo local", "text": "Texto MediaInfo", "nfo": "Texto NFO (aproximado)"}[r.source]
        self.eyebrow.setText(f"RESULTADO · {src.upper()}")
        shown = re.sub(r"([._\-])", "\\1\u200b", r.name) if r.name else ""
        self.name.setText(shown or "Archivo sin nombre (no venía «Complete name»)")
        meta = [x for x in [r.release_type, human_size(r.size_bytes), human_duration(r.duration_s),
                            f"{r.overall_bitrate_kbps / 1000:.1f} Mb/s" if r.overall_bitrate_kbps else "",
                            r.container, f"Disco {r.filesystem}" if r.filesystem else ""] if x]
        self.meta.setText("  ·  ".join(meta))

        self.notes.setText("<br>".join("⚠ " + esc(n) for n in r.notes))
        self.notes.setVisible(bool(r.notes))
        self.overall.set_level(d.overall, d.overall_text)
        # El nombre de la película lleva el color del veredicto global (ajustado para leerse en el tema)
        col = level_text_color(d.overall, tokens().bg, 3.0) if d.overall != Level.GREY else tokens().text
        self.name.setStyleSheet(f"color:{col};")
        if d.golden:
            self.cine.show_for(d)
        else:
            self.cine.hide()
        self.card_tv.set_verdict(d.tv, d.display.name)
        self.card_bar.set_verdict(d.audio, d.audio.component)
        self.card_subs.set_verdict(d.subs)

        # Acciones contextuales: solo cuando el diagnóstico las amerita
        wants_convert = bool(d.can_manage_audio and can_convert_file)
        self.b_convert.setToolTip("Convierte TrueHD/DTS a " + ("AC-3" if d.convert_codec == "ac3" else "E-AC-3")
                                  + ", elimina idiomas que no usas y elige la pista por defecto.")
        self.b_convert.setVisible(wants_convert)
        # Comparador de calidad: ¿convertir mejora frente a la pista compatible que ya trae?
        cmps = d.audio_compare
        if cmps:
            lvl = Level.OPTIMAL if any(c.recommended for c in cmps) else Level.FIXABLE
            self.card_bar.set_note("<br>".join(f"<b>{esc(c.mark)}.</b> {esc(c.message)}" for c in cmps), lvl)
        else:
            self.card_bar.set_note("")
        wants_subs = d.subs.level in NEEDS_SUBS
        self.b_subs.setVisible(wants_subs)
        self.b_subs_secondary.setVisible(not wants_subs)
        self.b_copy_srt.setVisible(bool(d.srt_filename))
        self.b_copy_title.setVisible(bool(d.search_title))

        self._fill_details(d)
        if not keep_scroll:
            self.scroll.verticalScrollBar().setValue(0)

    def set_convert_enabled(self, on: bool) -> None:
        self.b_convert.setEnabled(on)

    def _fill_details(self, d: Diagnosis) -> None:
        blocks = []
        for v, title in ((d.tv, "Pantalla"), (d.audio, "Audio"), (d.subs, "Subtítulos")):
            if v.details:
                items = "".join(f"<li>{esc(x)}</li>" for x in v.details)
                blocks.append(f"<b>{title}</b><ul style='margin:2px 0 8px 16px'>{items}</ul>")
        self.detail_text.setText("".join(blocks))
        self.detail_text.setVisible(bool(blocks))
        self.lang_text.setText("<br>".join(
            f"<span style='color:{level_text_color(lv)}'>{esc(t)}</span>" for lv, t in d.language_notes))
        for w in (self.lbl_lang, self.lang_text):
            w.setVisible(bool(d.language_notes))
        self.audio_table.set_tracks(d.audio_tracks)
        for w in (self.lbl_audio, self.audio_table):
            w.setVisible(bool(d.audio_tracks))
        self.text_table.set_tracks(d.text_tracks)
        self.text_table.setVisible(bool(d.text_tracks))
        self.lbl_text.setVisible(True)
        self.no_text.setVisible(not d.text_tracks)

        r = d.report
        rows: list[list[str]] = []
        for v in r.videos:
            rows.append([f"Video #{v.index}", v.codec_id or v.format_raw or v.codec,
                         f"{v.bitrate_kbps / 1000:.1f} Mb/s" if v.bitrate_kbps else "—",
                         f"{v.width or '?'}×{v.height or '?'} · {v.bit_depth or '?'}-bit · {v.frame_rate or '?'} fps",
                         "—", v.hdr_format_raw or v.transfer or ""])
        for a in r.audios:
            rows.append([f"Audio #{a.index}", a.codec_id or a.format_raw or a.codec,
                         f"{a.bitrate_kbps:.0f} kb/s" if a.bitrate_kbps else "—",
                         f"{a.channels or '?'} ch" + (f" · {a.channel_layout}" if a.channel_layout else ""),
                         a.language_raw or a.language, a.title])
        for t in r.texts:
            rows.append([f"Texto #{t.index}", t.codec_id or t.format_raw or t.codec, "—",
                         t.kind, t.language_raw or t.language, t.title])
        self.raw_table.set_rows(rows)
        for w in (self.lbl_raw, self.raw_table):
            w.setVisible(bool(rows))


# --------------------------------------------------------------------------- #
#  Vista
# --------------------------------------------------------------------------- #
class DiagnosisView(QWidget):
    multipleDropped = Signal(list)          # varios archivos o una carpeta → Escáner SSD

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.reports: dict[str, MediaReport] = {}
        self.text_report: Optional[MediaReport] = None
        self.current_key: Optional[str] = None     # ruta del archivo o "text"
        self.current: Optional[Diagnosis] = None
        self.probe: Optional[ProbeJob] = None
        self.job: Optional[ConvertJob] = None
        self._out: Optional[Path] = None
        self.bridge = _Bridge()
        self.bridge.probeDone.connect(self._on_probe_done)
        self.bridge.probeError.connect(self._on_probe_error)
        self.bridge.convProgress.connect(self._on_conv_progress)
        self.bridge.convFinished.connect(self._on_conv_finished)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.addWidget(label("Diagnóstico", "title", wrap=False))
        head.addSpacing(18)
        self.seg_file = button("Archivo local", "segment", lambda: self.set_mode("file"))
        self.seg_text = button("Texto MediaInfo", "segment", lambda: self.set_mode("text"))
        for b in (self.seg_file, self.seg_text):
            b.setCheckable(True)
            head.addWidget(b)
        head.addStretch(1)
        root.addLayout(head)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        root.addWidget(split, 1)

        # Entrada (izquierda)
        self.inputs = QStackedWidget()
        self.inputs.setMinimumWidth(320)
        self.inputs.addWidget(self._build_file_input())
        self.inputs.addWidget(self._build_text_input())
        split.addWidget(self.inputs)

        # Resultado (derecha)
        self.results = ResultsPanel()
        self.results.convertRequested.connect(self.start_conversion)
        self.results.subtitlesRequested.connect(self._open_subtitles)
        self.results.copyRequested.connect(self._copy)
        split.addWidget(self.results)
        split.setStretchFactor(1, 1)
        split.setSizes([360, 900])

        self.conv = self._build_convert_panel()
        self.results.convert_slot.addWidget(self.conv)
        ctx.profileChanged.connect(self.refresh)
        ctx.themeChanged.connect(lambda _p: self.refresh())
        self.set_mode("file")

    # ---------- entradas ----------
    def _build_file_input(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.drop = DropZone("Arrastra aquí un .mkv / .mp4", "o haz clic para elegirlo  ·  Ctrl+O")
        self.drop.pathsDropped.connect(self.add_paths)
        lay.addWidget(self.drop)
        if not ffprobe_path():
            warn = label("No se encontró ffprobe.exe: el análisis de archivos no está disponible. "
                         "Usa la pestaña «Texto MediaInfo».", "notes")
            lay.addWidget(warn)
        lay.addWidget(label("ANALIZADOS EN ESTA SESIÓN", "eyebrow", wrap=False))
        self.recent = QListWidget()
        self.recent.setItemDelegate(KeepColorDelegate(self.recent))   # el seleccionado conserva su color
        self.recent.setTextElideMode(Qt.ElideMiddle)
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent.currentItemChanged.connect(lambda cur, _p: cur and self._show_file(cur.data(Qt.UserRole)))
        lay.addWidget(self.recent, 1)
        lay.addWidget(label("¿Una carpeta completa? Usa el Escáner SSD de la barra lateral.", "small"))
        return w

    def _build_text_input(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(label("MEDIAINFO / NFO — EVALÚA ANTES DE DESCARGAR", "eyebrow", wrap=False))
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(PLACEHOLDER)
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        lay.addWidget(self.editor, 1)
        row = QHBoxLayout()
        row.addWidget(button("Pegar y Analizar", "primary", self.paste_and_analyze, "Ctrl+V desde cualquier vista"))
        row.addWidget(button("Analizar", "", self.analyze_text, "Ctrl+Enter"))
        row.addStretch(1)
        row.addWidget(button("Limpiar", "ghost", self.clear_text))
        lay.addLayout(row)
        QShortcut(QKeySequence("Ctrl+Return"), self.editor, activated=self.analyze_text)
        return w

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.seg_file.setChecked(mode == "file")
        self.seg_text.setChecked(mode == "text")
        self.inputs.setCurrentIndex(0 if mode == "file" else 1)
        if mode == "text":
            self._show_text()
        else:
            cur = self.recent.currentItem()
            if cur:
                self._show_file(cur.data(Qt.UserRole))
            else:
                self.current_key, self.current = None, None
                self.results.clear()
                self._update_convert_panel()

    # ---------- archivos ----------
    def pick_file(self) -> None:
        self.set_mode("file")
        self.drop.pick()

    def add_paths(self, paths: list) -> None:
        """Un archivo → se diagnostica aquí. Varios o una carpeta → Escáner SSD."""
        if len(paths) != 1 or Path(paths[0]).is_dir():
            self.multipleDropped.emit(paths)
            return
        p = Path(paths[0])
        if p.suffix.lower() not in VIDEO_EXTS:
            self.ctx.toast(f"«{p.name}» no es un video compatible (.mkv, .mp4, .m4v, .ts, .m2ts, .mov).",
                           Level.FIXABLE)
            return
        self.open_file(str(p))

    def open_file(self, path: str, rep: Optional[MediaReport] = None) -> None:
        if rep is not None:
            self.reports[path] = rep               # ya analizado (p. ej. desde el Escáner SSD)
        self.set_mode("file")
        it = self._item(path)
        if it is None:
            it = QListWidgetItem(f"◌  {Path(path).name}")
            it.setData(Qt.UserRole, path)
            it.setToolTip(path)
            self.recent.insertItem(0, it)
        self._paint_item(path)
        self.recent.setCurrentItem(it)
        if path in self.reports:
            self._show_file(path)
            return
        self.results.clear("Analizando…", Path(path).name)
        if self.probe:
            self.probe.stop()
        b = self.bridge
        self.probe = ProbeJob([Path(path)], b.probeDone.emit, b.probeError.emit, lambda: None).start()

    def _item(self, path: str) -> Optional[QListWidgetItem]:
        for i in range(self.recent.count()):
            if self.recent.item(i).data(Qt.UserRole) == path:
                return self.recent.item(i)
        return None

    def _on_probe_done(self, path: str, rep: MediaReport) -> None:
        self.reports[path] = rep
        self._paint_item(path)
        if self.mode == "file" and (self.recent.currentItem() and self.recent.currentItem().data(Qt.UserRole) == path):
            self._show_file(path)

    def _on_probe_error(self, path: str, msg: str) -> None:
        it = self._item(path)
        if it:
            it.setText(f"✗  {Path(path).name}")
        if self.recent.currentItem() is it:
            self.results.clear("No se pudo analizar", f"{Path(path).name}\n\n{msg}")
        self.ctx.toast(f"No se pudo analizar «{Path(path).name}».", Level.BLOCKED)

    def _paint_item(self, path: str) -> None:
        it = self._item(path)
        if it and path in self.reports:
            d = self.ctx.diagnose(self.reports[path])
            it.setText(f"●  {Path(path).name}")
            from PySide6.QtGui import QColor
            it.setForeground(QColor(level_text_color(d.overall)))

    def _show_file(self, path: str, keep_scroll: bool = False) -> None:
        self.current_key = path
        rep = self.reports.get(path)
        if rep is None:
            self.current = None
            self.results.clear("Analizando…", Path(path).name)
        else:
            self.current = self.ctx.diagnose(rep)
            self.ctx.last_terms = list(self.current.glossary_terms)
            self.results.show_diagnosis(self.current, can_convert_file=True, keep_scroll=keep_scroll)
        self._update_convert_panel()

    # ---------- texto ----------
    def paste_and_analyze(self) -> None:
        """Ctrl+V global: si el portapapeles trae la ruta de un video, lo analiza; si no, lo trata como MediaInfo."""
        clip = QGuiApplication.clipboard()
        urls = [u.toLocalFile() for u in (clip.mimeData().urls() if clip.mimeData() else []) if u.isLocalFile()]
        text = clip.text().strip().strip('"')
        if urls:
            self.add_paths(urls)
            return
        if text and "\n" not in text and Path(text).suffix.lower() in VIDEO_EXTS and Path(text).is_file():
            self.add_paths([text])
            return
        self.set_mode("text")
        if text:
            self.editor.setPlainText(clip.text())
        self.analyze_text()

    def analyze_text(self) -> None:
        text = self.editor.toPlainText()
        if not text.strip():
            self.results.clear("No hay texto", "Copia el reporte de MediaInfo o el .nfo y pulsa «Pegar y Analizar».")
            return
        try:
            self.text_report = parse_text(text)
        except Exception as e:  # noqa: BLE001
            self.results.clear("No se pudo interpretar el texto", str(e))
            return
        self._show_text()

    def _show_text(self, keep_scroll: bool = False) -> None:
        self.current_key = "text"
        if self.text_report is None:
            self.current = None
            self.results.clear("Pega un MediaInfo", "Ctrl+V lo pega y lo analiza al instante desde cualquier vista.")
        else:
            self.current = self.ctx.diagnose(self.text_report)
            self.ctx.last_terms = list(self.current.glossary_terms)
            self.results.show_diagnosis(self.current, can_convert_file=False, keep_scroll=keep_scroll)
        self._update_convert_panel()

    def clear_text(self) -> None:
        self.editor.clear()
        self.text_report = None
        self._show_text()

    # ---------- recálculo (cambio de equipo / tema / subtítulo nuevo) ----------
    def refresh(self) -> None:
        for p in self.reports:
            self._paint_item(p)
        self.results.more.retheme()
        if self.current_key == "text":
            self._show_text(keep_scroll=True)
        elif self.current_key:
            self._show_file(self.current_key, keep_scroll=True)

    # ---------- subtítulos y portapapeles ----------
    def _open_subtitles(self) -> None:
        if self.current:
            self.ctx.open_subtitles(self.current.report, self.refresh)

    def _copy(self, text: str, what: str) -> None:
        if text:
            QGuiApplication.clipboard().setText(text)
            self.ctx.toast(f"{what} copiado: {text}", Level.OPTIMAL)

    # ---------- conversión con FFmpeg ----------
    def _build_convert_panel(self) -> QFrame:
        conv = QFrame()
        conv.setObjectName("convert")
        lay = QVBoxLayout(conv)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        lay.addWidget(label("OPTIMIZACIÓN DE AUDIO EN CURSO", "eyebrow", wrap=False))
        self.conv_status = label("", "muted")
        lay.addWidget(self.conv_status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFixedHeight(8)
        lay.addWidget(self.progress)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_cancel = button("Cancelar", "ghost", lambda: self.job and self.job.cancel())
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        conv.setVisible(False)
        return conv

    def _update_convert_panel(self) -> None:
        busy = self.job is not None
        self.conv.setVisible(busy)
        self.results.set_convert_enabled(not busy and bool(ffmpeg_path()))
        if not ffmpeg_path():
            self.results.b_convert.setToolTip("No se encontró ffmpeg.exe junto al programa.")

    def start_conversion(self) -> None:
        d = self.current
        if not d or not d.can_manage_audio or self.job:
            return
        from ..audio_dialog import ask_audio_plan          # diferido: solo al abrir el gestor
        plan = ask_audio_plan(d, self.ctx.prefs, self)
        if plan is None:
            return
        rep = d.report
        out = output_path_for(rep, plan.codec, plan_output_tag(plan))
        try:
            args = build_plan_args(rep, plan, out)
        except ValueError as e:
            self.ctx.toast(str(e), Level.BLOCKED)
            return
        self._out = out
        self.job = ConvertJob(args, rep.duration_s, out, self.bridge.convProgress.emit,
                              self.bridge.convFinished.emit).start()
        self.progress.setValue(0)
        self.conv_status.setText(f"→ {out.name}")
        self._update_convert_panel()
        self.ctx.toast(f"Creando «{out.name}»…", Level.GREY)

    def _on_conv_progress(self, pct: float, speed: str) -> None:
        self.progress.setValue(int(pct * 10))
        name = self._out.name if self._out else ""
        self.conv_status.setText(f"{name}   ·   {pct:.1f}%" + (f"   ·   velocidad {speed}" if speed else ""))

    def _on_conv_finished(self, ok: bool, msg: str) -> None:
        self.job = None
        self._update_convert_panel()
        if ok:
            self.ctx.toast(f"Listo: {Path(msg).name}. Analizando el archivo nuevo…", Level.OPTIMAL)
            self.open_file(msg)
        elif msg == "Conversión cancelada.":
            self.ctx.toast(msg, Level.FIXABLE)
        else:
            self.ctx.toast("FFmpeg falló:\n" + msg, Level.BLOCKED)

    def busy(self) -> bool:
        return self.job is not None

    def shutdown(self) -> None:
        if self.job:
            self.job.cancel()
            self.job.thread.join(timeout=3)
        if self.probe:
            self.probe.stop()
