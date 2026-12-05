"""Vista «Guía y Glosario»: etiquetas recomendadas para buscar releases + siglas explicadas.

Las etiquetas se calculan con el mismo motor de diagnóstico (cine.guide) para el equipo elegido
en la barra superior, y se recalculan al cambiarlo.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from ..analyzer import Level
from ..glossary import GLOSSARY
from ..guide import grouped
from ..theme import PRIMARY
from ..widgets import Pill, button, esc, label, shadow
from .base import AppContext, scroll_page

FEATURED = ["HEVC/x265", "AV1", "DV Profile 8.1", "MLP FBA / TrueHD", "E-AC-3", "PGS"]
GROUP_TITLE = {Level.OPTIMAL: ("Busca", "Se ven y suenan al máximo en tu equipo"),
               Level.FIXABLE: ("Sirve, con matices", "Funcionan, pero no aprovechan todo"),
               Level.BLOCKED: ("Evita", "Fallan o se degradan en tu equipo")}
PART = {"video": "Video", "audio": "Audio", "subs": "Subtítulos"}


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()               # oculto ya: deleteLater espera al bucle de eventos
            item.widget().deleteLater()
        elif item.layout():
            _clear(item.layout())


class GuideView(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        sa, lay = scroll_page()
        root.addWidget(sa)

        lay.addWidget(label("Guía y Glosario", "title", wrap=False))
        lay.addWidget(label("Qué buscar en el nombre de un release para tu equipo, y qué significa cada sigla.",
                            "muted"))

        # Etiquetas recomendadas
        self.tags_card = QFrame()
        self.tags_card.setObjectName("card")
        shadow(self.tags_card)
        tl = QVBoxLayout(self.tags_card)
        tl.setContentsMargins(22, 18, 22, 20)
        tl.setSpacing(12)
        top = QHBoxLayout()
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        tcol.addWidget(label("ETIQUETAS RECOMENDADAS PARA TU EQUIPO", "eyebrow", wrap=False))
        self.tags_for = label("", "h2")
        tcol.addWidget(self.tags_for)
        top.addLayout(tcol, 1)
        self.b_copy = button("Copiar búsqueda sugerida", "", self._copy_query)
        top.addWidget(self.b_copy, 0, Qt.AlignTop)
        tl.addLayout(top)
        self.query_lbl = label("", "small")
        tl.addWidget(self.query_lbl)
        self.groups = QHBoxLayout()
        self.groups.setSpacing(14)
        tl.addLayout(self.groups)
        lay.addWidget(self.tags_card)

        # Glosario
        gh = QHBoxLayout()
        gh.addWidget(label("GLOSARIO DE SIGLAS", "eyebrow", wrap=False))
        gh.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar sigla o palabra (p. ej. Atmos, PGS, REMUX)…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(340)
        self.search.textChanged.connect(self._fill_glossary)
        gh.addWidget(self.search)
        lay.addSpacing(6)
        lay.addLayout(gh)
        self.detected = label("", "small")
        lay.addWidget(self.detected)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(12)
        lay.addLayout(self.grid)
        lay.addStretch(1)

        ctx.profileChanged.connect(self.refresh)
        ctx.themeChanged.connect(lambda _p: self.refresh())
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self._fill_glossary()                 # resalta las siglas del último diagnóstico

    def refresh(self) -> None:
        self._fill_tags()
        self._fill_glossary()

    # ---------- etiquetas ----------
    def _fill_tags(self) -> None:
        disp, bar = self.ctx.display, self.ctx.audio_system
        self.tags_for.setText(disp.name + ("" if bar.is_none else f"  +  {bar.name.split('(')[0].strip()}"))
        _clear(self.groups)
        groups = grouped(self.ctx.display_key, self.ctx.audio_key)
        self._best = groups[Level.OPTIMAL]
        for lv in (Level.OPTIMAL, Level.FIXABLE, Level.BLOCKED):
            col = QVBoxLayout()
            col.setSpacing(8)
            head = QHBoxLayout()
            pill = Pill()
            pill.set_level(lv, GROUP_TITLE[lv][0])
            head.addWidget(pill)
            head.addStretch(1)
            col.addLayout(head)
            col.addWidget(label(GROUP_TITLE[lv][1], "small"))
            items = groups.get(lv, [])
            if not items:
                col.addWidget(label("—", "muted"))
            for a in items:
                row = QHBoxLayout()
                row.setSpacing(8)
                tag = label(a.tag, "tag", wrap=False)
                tag.setToolTip(a.why)
                row.addWidget(tag, 0, Qt.AlignTop)
                row.addWidget(label(f"{PART[a.part]} · {a.meaning}", "small"), 1)
                col.addLayout(row)
            col.addStretch(1)
            box = QWidget()
            box.setLayout(col)
            self.groups.addWidget(box, 1)
        q = self._suggested_query()
        self.query_lbl.setText(f"Búsqueda sugerida:  <b>{esc(q)}</b>" if q else "")
        self.b_copy.setEnabled(bool(q))

    def _suggested_query(self) -> str:
        best = {a.part: a.tag for a in reversed(self._best)}          # primera etiqueta óptima por parte
        video = next((a.tag for a in self._best if a.part == "video"), "")
        audio = next((a.tag for a in self._best if a.part == "audio"), best.get("audio", ""))
        words = [w for w in (video.split(" · ")[0].replace(" (Blu-ray)", ""), audio) if w]
        return " ".join(words)

    def _copy_query(self) -> None:
        q = self._suggested_query()
        if q:
            QGuiApplication.clipboard().setText(q)
            self.ctx.toast(f"Búsqueda copiada: {q}", Level.OPTIMAL)

    # ---------- glosario ----------
    def _fill_glossary(self) -> None:
        needle = self.search.text().strip().lower()
        detected = [t for t in getattr(self.ctx, "last_terms", []) if t in GLOSSARY]
        self.detected.setText(("En tu último diagnóstico aparecen: " + ", ".join(detected)) if detected else "")
        self.detected.setVisible(bool(detected) and not needle)
        order = detected + [t for t in FEATURED if t not in detected] + \
            [t for t in GLOSSARY if t not in detected and t not in FEATURED]
        terms = [t for t in order if not needle or needle in t.lower() or needle in GLOSSARY[t].lower()]
        _clear(self.grid)
        for i, term in enumerate(terms):
            self.grid.addWidget(self._term_card(term, term in detected), i // 2, i % 2)
        if not terms:
            self.grid.addWidget(label("No hay siglas que coincidan con la búsqueda.", "muted"), 0, 0)

    def _term_card(self, term: str, highlight: bool) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        if highlight:
            card.setStyleSheet(f"QFrame#card {{ border: 1px solid {PRIMARY}; }}")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(4)
        t = label(term, "h2")
        t.setStyleSheet(f"color:{PRIMARY};")
        lay.addWidget(t)
        lay.addWidget(label(GLOSSARY[term]))
        if highlight:
            lay.addWidget(label("● Aparece en tu archivo", "small"))
        lay.addStretch(1)
        return card
