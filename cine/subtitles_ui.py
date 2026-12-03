"""subtitles_ui.py — Ventanas de OpenSubtitles (estilo VLSub) y el formulario de la API.

`OSApiForm` es el mismo formulario en el engranaje del buscador y en Preferencias. Toda la red corre
en hilos daemon (widgets.run_bg); este módulo se importa de forma diferida, solo al abrir subtítulos.
"""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from . import subtitles_client as sc
from .analyzer import Level
from .models import MediaReport
from .theme import tokens
from .widgets import button, label, level_text_color, run_bg, set_banner


class OSApiForm(QWidget):
    """API Key, User-Agent y cuenta opcional (token JWT). Guarda en config.json sin tocar lo demás."""
    saved = Signal(str)          # mensaje para mostrar (toast o banner)

    def __init__(self, parent=None, compact: bool = False):
        super().__init__(parent)
        self.cfg = sc.load_config()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.api_key = QLineEdit(self.cfg.api_key)
        self.api_key.setPlaceholderText("Pega tu API Key de opensubtitles.com/consumers")
        self.ua = QLineEdit(self.cfg.user_agent)
        self.user = QLineEdit(self.cfg.username)
        self.pw = QLineEdit(sc.decrypt_password(self.cfg.password_dpapi))
        self.pw.setEchoMode(QLineEdit.Password)
        self.user.setPlaceholderText("opcional: aumenta el límite diario de descargas")
        form.addRow("API Key", self.api_key)
        form.addRow("User-Agent", self.ua)
        form.addRow("Usuario", self.user)
        form.addRow("Contraseña", self.pw)
        lay.addLayout(form)
        lay.addWidget(label(f"Se guarda en {sc.config_path()} · la contraseña va cifrada con DPAPI de Windows.",
                            "small"))
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setVisible(False)
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        row.addWidget(button("Valores por defecto", "ghost", self.defaults))
        row.addStretch(1)
        self.b_login = button("Iniciar sesión", "", self.login)
        row.addWidget(self.b_login)
        self.b_save = button("Guardar", "primary", self.save)
        row.addWidget(self.b_save)
        lay.addLayout(row)

    def apply(self) -> None:
        self.cfg = sc.load_config()                     # recoge cambios hechos en otro lado (idioma, sufijo)
        self.cfg.api_key = self.api_key.text().strip() or sc.DEFAULT_API_KEY
        self.cfg.user_agent = self.ua.text().strip() or sc.DEFAULT_USER_AGENT
        if self.user.text().strip() != self.cfg.username:
            self.cfg.token, self.cfg.base_url = "", sc.API_BASE
        self.cfg.username = self.user.text().strip()
        self.cfg.password_dpapi = sc.encrypt_password(self.pw.text())

    def defaults(self) -> None:
        self.api_key.setText(sc.DEFAULT_API_KEY)
        self.ua.setText(sc.DEFAULT_USER_AGENT)

    def save(self) -> None:
        self.apply()
        sc.save_config(self.cfg)
        self.msg.setVisible(False)
        self.saved.emit("Configuración de OpenSubtitles guardada.")

    def login(self) -> None:
        self.apply()
        if not self.cfg.username or not self.pw.text():
            set_banner(self.msg, Level.FIXABLE, "Escribe usuario y contraseña de OpenSubtitles.com.")
            return
        self.b_login.setEnabled(False)
        set_banner(self.msg, Level.GREY, "Conectando con OpenSubtitles…")
        client = sc.OpenSubtitlesClient(self.cfg)
        pw = self.pw.text()

        def ok(user: dict) -> None:
            self.b_login.setEnabled(True)
            sc.save_config(self.cfg)
            n = user.get("allowed_downloads")
            vip = " (VIP)" if user.get("vip") else ""
            set_banner(self.msg, Level.OPTIMAL, f"Sesión iniciada{vip}. Descargas diarias permitidas: {n}.")

        def err(m: str) -> None:
            self.b_login.setEnabled(True)
            set_banner(self.msg, Level.BLOCKED, m)
        self._task = run_bg(self, lambda: client.login(self.cfg.username, pw), ok, err)


class OSConfigDialog(QDialog):
    """Engranaje del buscador: el mismo formulario de Preferencias en una ventana."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Configurar OpenSubtitles API")
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label("OPENSUBTITLES.COM · API REST v1", "eyebrow", wrap=False))
        self.form = OSApiForm(self)
        self.form.saved.connect(lambda _m: self.accept())
        lay.addWidget(self.form)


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
        self._confirm_overwrite = ""
        self.setWindowTitle("Buscar Subtítulos · OpenSubtitles.com")
        self.resize(980, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)

        head = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(0)
        tcol.addWidget(label("SUBTÍTULOS · OPENSUBTITLES.COM", "eyebrow", wrap=False))
        tcol.addWidget(label(rep.name or "Sin archivo de video", "h2"))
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
        for text, code in sc.LANGUAGES:
            self.lang.addItem(text, code)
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
        grid.addWidget(label("TEXTO / TÍTULO SUGERIDO", "eyebrow", wrap=False), 0, 0)
        grid.addWidget(label("IMDb ID (OPCIONAL)", "eyebrow", wrap=False), 0, 1)
        grid.addWidget(label("IDIOMA", "eyebrow", wrap=False), 0, 2)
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

        self.hash_lbl = label("", "muted")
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
        self.status = label("", "muted")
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
            set_banner(self.msg, Level.FIXABLE, "No hay un .mkv seleccionado (vienes del texto pegado): puedes buscar y "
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
        if OSConfigDialog(self).exec():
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
            set_banner(self.msg, Level.FIXABLE, "El IMDb ID debe tener la forma tt1234567.")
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
                sync.setForeground(QColor(level_text_color(Level.OPTIMAL)))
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
                set_banner(self.msg, Level.FIXABLE, note)
        else:
            self.status.setText("Sin resultados.")
            set_banner(self.msg, Level.FIXABLE, "No se encontraron subtítulos. Prueba otro idioma, quita el año del "
                                             "título o escribe el IMDb ID (tt…).")

    def _on_error(self, m: str) -> None:
        self._set_busy(-1, "")
        self.status.setText("")
        set_banner(self.msg, Level.BLOCKED, m)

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
        if dest.exists() and self._confirm_overwrite != str(dest):
            # Confirmación sin ventana emergente: segundo clic = reemplazar
            self._confirm_overwrite = str(dest)
            set_banner(self.msg, Level.FIXABLE, f"Ya existe «{dest.name}». Pulsa «Descargar» otra vez para "
                                                "reemplazarlo.")
            return
        self._confirm_overwrite = ""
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
        set_banner(self.msg, Level.OPTIMAL, f"✓ Subtítulo guardado en:\n{info['path']}{quota}")
        self.status.setText("Listo.")
        self.subtitleSaved.emit(info["path"])
