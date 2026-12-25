# * Settings, player editing and showdown dialogs

from dataclasses import replace
from typing import Optional

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..poker.cards import card_pretty, parse_cards
from . import theme
from .card_picker import CardPicker


def _heading(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setProperty("role", "section")
    return label


def _spin(value: int, lo: int, hi: int, step: int = 1) -> QSpinBox:
    box = QSpinBox()
    box.setRange(lo, hi)
    box.setSingleStep(step)
    box.setValue(value)
    return box


def _dspin(value: float, lo: float, hi: float, step: float) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setSingleStep(step)
    box.setDecimals(2)
    box.setValue(value)
    return box


def _buttons(dialog: QDialog, ok_text: str = "Save") -> QHBoxLayout:
    row = QHBoxLayout()
    row.addStretch(1)
    cancel = QPushButton("Cancel")
    cancel.clicked.connect(dialog.reject)
    ok = QPushButton(ok_text)
    ok.setProperty("role", "primary")
    ok.setDefault(True)
    ok.clicked.connect(dialog.accept)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, hand_active: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.settings = settings
        self.setMinimumWidth(640)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 22)
        outer.setSpacing(14)
        title = QLabel("Settings")
        title.setProperty("role", "title")
        outer.addWidget(title)

        columns = QHBoxLayout()
        columns.setSpacing(36)
        left, right = QFormLayout(), QFormLayout()
        for form in (left, right):
            form.setVerticalSpacing(8)
            form.setHorizontalSpacing(16)

        left.addRow(_heading("Look"))
        self.accent_preset = QComboBox()
        self.accent_preset.addItems([*theme.ACCENT_PRESETS, "Custom"])
        self.accent_hex = QLineEdit(settings.accent)
        preset = next(
            (
                k
                for k, v in theme.ACCENT_PRESETS.items()
                if v.lower() == settings.accent.lower()
            ),
            "Custom",
        )
        self.accent_preset.setCurrentText(preset)
        self.accent_preset.currentTextChanged.connect(
            lambda name: name in theme.ACCENT_PRESETS
            and self.accent_hex.setText(theme.ACCENT_PRESETS[name])
        )
        left.addRow("Accent", self.accent_preset)
        left.addRow("Accent hex", self.accent_hex)

        left.addRow(_heading("Table"))
        self.sb = _spin(settings.small_blind, 1, 10000, 5)
        self.bb = _spin(settings.big_blind, 1, 20000, 5)
        self.stack = _spin(settings.starting_stack, 5, 1_000_000, 50)
        self.mood = QComboBox()
        self.mood.addItems(["CONSERVATIVE", "NEUTRAL", "AGGRESSIVE"])
        self.mood.setCurrentText(settings.mood)
        for widget in (self.sb, self.bb):
            widget.setEnabled(not hand_active)
        left.addRow("Small blind", self.sb)
        left.addRow("Big blind (call)", self.bb)
        left.addRow("Starting chips", self.stack)
        left.addRow("AI mood", self.mood)

        left.addRow(_heading("Chips"))
        chip_grid = QGridLayout()
        self.chip_rows = []
        values = settings.chip_values
        for i in range(6):
            value = values[i] if i < len(values) else 0
            spin = _spin(value, 0, 100000, 5)
            spin.setSpecialValueText("unused")
            color = QLineEdit(
                settings.chips.get(str(value), "#78716C") if value else "#78716C"
            )
            color.setMaximumWidth(100)
            swatch = QLabel("●")
            color.textChanged.connect(
                lambda text, s=swatch: s.setStyleSheet(
                    f"color: {text}; font-size: 20px;" if QColor(text).isValid() else ""
                )
            )
            color.textChanged.emit(color.text())
            chip_grid.addWidget(spin, i, 0)
            chip_grid.addWidget(color, i, 1)
            chip_grid.addWidget(swatch, i, 2)
            self.chip_rows.append((spin, color))
        holder = QWidget()
        holder.setLayout(chip_grid)
        holder.setEnabled(not hand_active)
        left.addRow(holder)

        right.addRow(_heading("Cameras"))
        self.required = _spin(settings.required_cameras, 0, 8)
        self.width_box = _spin(settings.camera_width, 160, 1920, 160)
        self.height_box = _spin(settings.camera_height, 120, 1080, 120)
        self.fps = _spin(settings.camera_fps, 1, 30)
        self.audio = QCheckBox("Use microphone")
        self.audio.setChecked(settings.audio_enabled)
        right.addRow("Player cameras to start", self.required)
        right.addRow("Width", self.width_box)
        right.addRow("Height", self.height_box)
        right.addRow("FPS", self.fps)
        right.addRow(self.audio)
        note = QLabel("Camera and mic changes apply on the next rescan.")
        note.setProperty("role", "muted")
        right.addRow(note)

        right.addRow(_heading("Tell weights"))
        self.w_vision = _dspin(settings.weight_vision, 0, 1, 0.05)
        self.w_voice = _dspin(settings.weight_voice, 0, 1, 0.05)
        self.w_tempo = _dspin(settings.weight_tempo, 0, 1, 0.05)
        right.addRow("Face", self.w_vision)
        right.addRow("Voice", self.w_voice)
        right.addRow("Timing", self.w_tempo)

        right.addRow(_heading("AI"))
        self.iterations = _spin(settings.mc_iterations, 200, 50000, 500)
        self.seconds = _dspin(settings.mc_seconds, 0.1, 5, 0.1)
        right.addRow("Simulations", self.iterations)
        right.addRow("Think time (s)", self.seconds)

        columns.addLayout(left)
        columns.addLayout(right)
        outer.addLayout(columns)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {theme.DANGER};")
        outer.addWidget(self.error)
        outer.addLayout(_buttons(self))

    def accept(self) -> None:
        if not QColor(self.accent_hex.text()).isValid():
            self.error.setText("Accent must be a colour like #F59E0B")
            return
        chips = {}
        for spin, color in self.chip_rows:
            if spin.value():
                if not QColor(color.text()).isValid():
                    self.error.setText(f"Chip {spin.value()} has an invalid colour")
                    return
                chips[str(spin.value())] = color.text()
        if not chips:
            self.error.setText("At least one chip value is needed")
            return
        result = replace(
            self.settings,
            accent=self.accent_hex.text(),
            chips=chips,
            small_blind=self.sb.value(),
            big_blind=self.bb.value(),
            starting_stack=self.stack.value(),
            mood=self.mood.currentText(),
            required_cameras=self.required.value(),
            camera_width=self.width_box.value(),
            camera_height=self.height_box.value(),
            camera_fps=self.fps.value(),
            audio_enabled=self.audio.isChecked(),
            weight_vision=self.w_vision.value(),
            weight_voice=self.w_voice.value(),
            weight_tempo=self.w_tempo.value(),
            mc_iterations=self.iterations.value(),
            mc_seconds=self.seconds.value(),
        )
        from ..poker.chips import unit

        chip_unit = unit(result.chip_values)
        for name, amount in (
            ("Small blind", result.small_blind),
            ("Big blind", result.big_blind),
            ("Starting chips", result.starting_stack),
        ):
            if amount % chip_unit:
                self.error.setText(
                    f"{name} must be a multiple of the smallest chip unit ({chip_unit})"
                )
                return
        if result.big_blind < result.small_blind:
            self.error.setText("Big blind must be at least the small blind")
            return
        self.result_settings = result
        super().accept()


class PlayerDialog(QDialog):
    """Edit a seat. ``removed`` / ``moved`` tell the caller what else was requested."""

    def __init__(
        self,
        player,
        cameras: int,
        can_edit_stack: bool,
        can_move: bool,
        chip_unit: int,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(player.name)
        self.removed = False
        self.moved = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        title = QLabel(player.name)
        title.setProperty("role", "title")
        layout.addWidget(title)
        form = QFormLayout()
        self.name = QLineEdit(player.name)
        self.stack = _spin(player.stack, 0, 10_000_000, chip_unit)
        self.stack.setEnabled(can_edit_stack)
        form.addRow("Name", self.name)
        form.addRow("Chips", self.stack)
        self.slot = QComboBox()
        self.slot.addItem("Auto", "auto")
        self.slot.addItem("No camera", None)
        for i in range(max(cameras, 4)):
            self.slot.addItem(f"Camera {i + 1}", i)
        if not player.camera_manual:
            self.slot.setCurrentIndex(0)
        else:
            self.slot.setCurrentIndex(max(0, self.slot.findData(player.camera_slot)))
        self.pos = _spin(player.camera_pos + 1, 1, 4)
        self.pos.setToolTip("Left-to-right position in that camera's view")
        if not player.is_ai:
            form.addRow("Camera", self.slot)
            form.addRow("Position in view", self.pos)
        layout.addLayout(form)
        if not can_edit_stack:
            note = QLabel("Chips can be edited between hands.")
            note.setProperty("role", "muted")
            layout.addWidget(note)

        row = QHBoxLayout()
        if not player.is_ai:
            for text, delta in (("Move anticlockwise", -1), ("Move clockwise", 1)):
                button = QPushButton(text)
                button.setProperty("role", "link")
                button.setEnabled(can_move)
                button.clicked.connect(lambda _=False, d=delta: self._move(d))
                row.addWidget(button)
            row.addStretch(1)
            remove = QPushButton("Remove player")
            remove.setProperty("role", "danger")
            remove.clicked.connect(self._remove)
            row.addWidget(remove)
        layout.addLayout(row)
        layout.addLayout(_buttons(self))

    @property
    def camera(self):
        """``("auto", None)`` or ``(slot, pos)``."""
        data = self.slot.currentData()
        return ("auto", None) if data == "auto" else (data, self.pos.value() - 1)

    def _move(self, delta: int) -> None:
        self.moved = delta
        self.accept()

    def _remove(self) -> None:
        self.removed = True
        self.accept()


class AddPlayerDialog(QDialog):
    def __init__(self, default_name: str, stack: int, chip_unit: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add player")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        form = QFormLayout()
        self.name = QLineEdit(default_name)
        self.name.selectAll()
        self.stack = _spin(stack, chip_unit, 10_000_000, chip_unit)
        form.addRow("Name", self.name)
        form.addRow("Chips", self.stack)
        layout.addLayout(form)
        layout.addLayout(_buttons(self, "Add"))


class ShowdownDialog(QDialog):
    """Collect shown hands; an empty entry means the player mucked."""

    def __init__(self, contenders, board, ai_hole, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Showdown")
        self.board, self.ai_hole = list(board), list(ai_hole)
        self.entries = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)
        title = QLabel("Showdown")
        title.setProperty("role", "title")
        layout.addWidget(title)
        board_label = QLabel(
            "Board  "
            + " ".join(card_pretty(c) for c in board)
            + "      AI  "
            + " ".join(card_pretty(c) for c in ai_hole)
        )
        board_label.setProperty("role", "muted")
        layout.addWidget(board_label)
        hint = QLabel("Enter each player's cards. Leave blank if they muck.")
        hint.setProperty("role", "muted")
        layout.addWidget(hint)
        form = QFormLayout()
        for player in contenders:
            if player.is_ai:
                continue
            row = QHBoxLayout()
            entry = QLineEdit()
            entry.setPlaceholderText("e.g. Kd Qs")
            pick = QPushButton("Pick")
            pick.setProperty("role", "link")
            pick.clicked.connect(
                lambda _=False, e=entry, n=player.name: self._pick(e, n)
            )
            row.addWidget(entry, 1)
            row.addWidget(pick)
            form.addRow(player.name, row)
            self.entries[player.pid] = entry
        layout.addLayout(form)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {theme.DANGER};")
        layout.addWidget(self.error)
        layout.addLayout(_buttons(self, "Award pot"))

    def _used(self, skip=None) -> set:
        used = set(self.board) | set(self.ai_hole)
        for entry in self.entries.values():
            if entry is skip:
                continue
            try:
                used.update(parse_cards(entry.text()))
            except ValueError:
                pass
        return used

    def _pick(self, entry: QLineEdit, name: str) -> None:
        picker = CardPicker(
            f"{name} shows", 2, used=self._used(skip=entry), parent=self
        )
        if picker.exec():
            from ..poker.cards import card_str

            entry.setText(" ".join(card_str(c) for c in picker.selected))

    def shown(self) -> Optional[dict]:
        out = {}
        for pid, entry in self.entries.items():
            text = entry.text().strip()
            if not text:
                out[pid] = None
                continue
            cards = parse_cards(text)
            if len(cards) != 2:
                raise ValueError("Each shown hand needs exactly two cards")
            out[pid] = cards
        return out

    def accept(self) -> None:
        try:
            self.result_shown = self.shown()
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        super().accept()
