"""Searchable checklist of target languages with removable chips."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QToolButton, QVBoxLayout, QWidget)

from ... import languages
from ..logic import language_label, sorted_languages
from .flow_layout import FlowLayout

CODE_ROLE = Qt.ItemDataRole.UserRole


class LanguagePicker(QWidget):
    """``changed`` is emitted with the list of selected codes (in the order they were picked)."""

    changed = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._order: list[str] = []
        self._items: dict[str, QListWidgetItem] = {}
        self._clicked_via_checkbox: QListWidgetItem | None = None
        self._updating = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # chips row
        self._chips_host = QWidget()
        self._chips = FlowLayout(self._chips_host, margin=0, h_spacing=6, v_spacing=6)
        self._summary = QLabel("No translation: subtitles in the spoken language only.")
        self._summary.setObjectName("hint")
        self._summary.setWordWrap(True)
        lay.addWidget(self._chips_host)
        lay.addWidget(self._summary)

        # search + clear
        row = QHBoxLayout()
        row.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search languages… (e.g. Arabic, Español, fr)")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Type part of a language name, in English or in that language.")
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setToolTip("Remove all selected languages.")
        row.addWidget(self.search, 1)
        row.addWidget(self.clear_btn)
        lay.addLayout(row)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setUniformItemSizes(True)
        self.list.setMinimumHeight(150)
        self.list.setToolTip("Tick every language you want subtitles in. You can pick as many as you like.")
        for lang in sorted_languages():
            self._add_item(lang.code)
        lay.addWidget(self.list, 1)

        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._toggle_first_visible)
        self.clear_btn.clicked.connect(self.clear)
        self.list.itemPressed.connect(self._on_item_pressed)
        self.list.itemChanged.connect(self._on_item_changed)
        self.list.itemClicked.connect(self._on_item_clicked)
        self._rebuild_chips()

    # ------------------------------------------------------------------ public API
    def selected(self) -> list[str]:
        return list(self._order)

    def set_selected(self, codes: list[str]) -> None:
        self._updating = True
        try:
            self._order = []
            for code in codes:
                if code not in self._items:
                    self._add_item(code)
                if code not in self._order:
                    self._order.append(code)
            for code, item in self._items.items():
                item.setCheckState(Qt.CheckState.Checked if code in self._order
                                   else Qt.CheckState.Unchecked)
        finally:
            self._updating = False
        self._rebuild_chips()
        self.changed.emit(self.selected())

    def clear(self) -> None:
        self.set_selected([])

    # ------------------------------------------------------------------ internals
    def _add_item(self, code: str) -> None:
        item = QListWidgetItem(language_label(code))
        item.setData(CODE_ROLE, code)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                      | Qt.ItemFlag.ItemIsSelectable)
        item.setCheckState(Qt.CheckState.Unchecked)
        lang = languages.get(code)
        tip = f"{lang.name} ({code})"
        if lang.rtl:
            tip += " · written right to left"
        item.setToolTip(tip)
        self.list.addItem(item)
        self._items[code] = item

    def _filter(self, text: str) -> None:
        t = text.strip().lower()
        for code, item in self._items.items():
            lang = languages.get(code)
            hay = f"{lang.name} {lang.native} {code}".lower()
            item.setHidden(bool(t) and t not in hay)

    def _toggle_first_visible(self) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            if not item.isHidden():
                checked = item.checkState() == Qt.CheckState.Checked
                item.setCheckState(Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked)
                self.search.selectAll()
                return

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        self._clicked_via_checkbox = item
        code = item.data(CODE_ROLE)
        checked = item.checkState() == Qt.CheckState.Checked
        if checked and code not in self._order:
            self._order.append(code)
        elif not checked and code in self._order:
            self._order.remove(code)
        self._rebuild_chips()
        self.changed.emit(self.selected())

    def _on_item_pressed(self, _item: QListWidgetItem) -> None:
        self._clicked_via_checkbox = None   # a fresh mouse click starts here

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        # A click on the check box itself already toggled the item (itemChanged fires first).
        if self._clicked_via_checkbox is item:
            self._clicked_via_checkbox = None
            return
        self._clicked_via_checkbox = None
        checked = item.checkState() == Qt.CheckState.Checked
        item.setCheckState(Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked)
        self._clicked_via_checkbox = None

    def _remove(self, code: str) -> None:
        item = self._items.get(code)
        if item is not None:
            item.setCheckState(Qt.CheckState.Unchecked)

    def _rebuild_chips(self) -> None:
        while self._chips.count():
            li = self._chips.takeAt(0)
            w = li.widget() if li is not None else None
            if w is not None:
                w.hide()
                w.deleteLater()
        for code in self._order:
            lang = languages.get(code)
            chip = QToolButton()
            chip.setObjectName("chip")
            chip.setText(f"{lang.native if lang.native else lang.name}  ×")
            chip.setToolTip(f"Remove {lang.name}")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, c=code: self._remove(c))
            self._chips.addWidget(chip)
        self._chips_host.setVisible(bool(self._order))
        if self._order:
            n = len(self._order)
            self._summary.setText(f"{n} language{'s' if n != 1 else ''} selected. Click a chip to remove it.")
        else:
            self._summary.setText("No translation: subtitles in the spoken language only.")
        self._chips_host.updateGeometry()
