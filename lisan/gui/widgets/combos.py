"""Combobox helpers: data-backed choices and editable model pickers."""
from __future__ import annotations

from typing import Any, Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QSizePolicy


def fill_combo(combo: QComboBox, choices: Iterable[tuple[str, Any]]) -> None:
    """``choices`` = [(label, data), ...]."""
    combo.blockSignals(True)
    combo.clear()
    for label, data in choices:
        combo.addItem(label, data)
    combo.blockSignals(False)


def set_combo_data(combo: QComboBox, value: Any, label: str | None = None) -> None:
    """Select the item whose data equals ``value``; add it if it doesn't exist (keeps unknown
    values from settings files instead of silently replacing them)."""
    idx = combo.findData(value)
    if idx < 0:
        combo.addItem(label if label is not None else str(value), value)
        idx = combo.count() - 1
    combo.setCurrentIndex(idx)


def combo_data(combo: QComboBox, default: Any = "") -> Any:
    d = combo.currentData()
    return default if d is None else d


class ModelCombo(QComboBox):
    """Editable combobox of suggested models. Items show a friendly label and carry the id;
    anything the user types is used as-is (a Hugging Face id, local path, Ollama tag...)."""

    model_changed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(18)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if self.lineEdit() is not None:
            self.lineEdit().setPlaceholderText("Model name")
        self.editTextChanged.connect(lambda _t: self.model_changed.emit(self.current_id()))

    def set_models(self, models: Iterable[tuple[str, str]]) -> None:
        """``models`` = [(id, label), ...]. Keeps the current model."""
        cur = self.current_id()
        self.blockSignals(True)
        self.clear()
        for mid, label in models:
            self.addItem(label or mid, mid)
        self.blockSignals(False)
        self.set_current_id(cur)

    def current_id(self) -> str:
        text = self.currentText().strip()
        if not text:
            return ""
        idx = self.findText(text, Qt.MatchFlag.MatchExactly)
        if idx >= 0:
            d = self.itemData(idx)
            if d:
                return str(d)
        return text

    def set_current_id(self, model_id: str) -> None:
        self.blockSignals(True)
        idx = self.findData(model_id) if model_id else -1
        if idx >= 0:
            self.setCurrentIndex(idx)
            self.setEditText(self.itemText(idx))
        else:
            self.setCurrentIndex(-1)
            self.setEditText(model_id or "")
        self.blockSignals(False)
        self.model_changed.emit(self.current_id())
