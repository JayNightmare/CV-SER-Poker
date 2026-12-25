# * 52-card picker with click or typed entry (e.g. ``Ah 10d``)

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from ..poker.cards import RANKS, SUITS, card_pretty, parse_cards
from . import theme

SUIT_ORDER = (3, 2, 1, 0)  # spades, hearts, diamonds, clubs


class CardPicker(QDialog):
    def __init__(
        self,
        title: str,
        count: int,
        used=(),
        allow_fewer: bool = False,
        extra_button: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.count = count
        self.allow_fewer = allow_fewer
        self.used = set(used)
        self.selected: list = []
        self.extra_pressed = False
        self.buttons = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        heading = QLabel(title)
        heading.setProperty("role", "title")
        layout.addWidget(heading)
        hint = QLabel(
            f"Pick {count} card{'s' if count > 1 else ''}, or type them (e.g. Ah 10d)."
        )
        hint.setProperty("role", "muted")
        layout.addWidget(hint)

        grid = QGridLayout()
        grid.setSpacing(4)
        for row, suit in enumerate(SUIT_ORDER):
            for col, rank in enumerate(reversed(range(13))):
                card = rank * 4 + suit
                button = QPushButton(card_pretty(card))
                button.setCheckable(True)
                button.setFixedSize(52, 44)
                red = SUITS[suit] in "dh"
                button.setStyleSheet(
                    f"QPushButton {{ color: {'#F87171' if red else theme.TEXT}; font-size: 15px; "
                    f"padding: 0; }} QPushButton:checked {{ border: 2px solid {theme.ACCENT}; }}"
                )
                button.setEnabled(card not in self.used)
                button.toggled.connect(lambda on, c=card: self._toggle(c, on))
                grid.addWidget(button, row, col)
                self.buttons[card] = button
        layout.addLayout(grid)

        self.entry = QLineEdit()
        self.entry.setPlaceholderText(
            "Type cards, e.g. "
            + " ".join(RANKS[12 - i] + "shdc"[i % 4] for i in range(count))
        )
        self.entry.textEdited.connect(self._typed)
        layout.addWidget(self.entry)
        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {theme.DANGER};")
        layout.addWidget(self.error)

        row = QHBoxLayout()
        if extra_button:
            extra = QPushButton(extra_button)
            extra.clicked.connect(self._extra)
            row.addWidget(extra)
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Confirm")
        self.ok.setProperty("role", "primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._confirm)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        layout.addLayout(row)
        self._refresh()
        self.entry.setFocus()

    def _toggle(self, card: int, on: bool) -> None:
        if on and card not in self.selected:
            if len(self.selected) >= self.count:
                self.buttons[self.selected.pop(0)].setChecked(False)
            self.selected.append(card)
        elif not on and card in self.selected:
            self.selected.remove(card)
        self._refresh()

    def _typed(self, text: str) -> None:
        self.error.setText("")
        try:
            cards = parse_cards(text.replace(",", " ")) if text.strip() else []
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        if any(c in self.used for c in cards):
            self.error.setText("That card is already on the table")
            return
        for card in list(self.selected):
            self.buttons[card].blockSignals(True)
            self.buttons[card].setChecked(False)
            self.buttons[card].blockSignals(False)
        self.selected = cards[: self.count]
        for card in self.selected:
            self.buttons[card].blockSignals(True)
            self.buttons[card].setChecked(True)
            self.buttons[card].blockSignals(False)
        self._refresh()

    def _refresh(self) -> None:
        enough = len(self.selected) == self.count or (
            self.allow_fewer and self.selected
        )
        self.ok.setEnabled(bool(enough))

    def _confirm(self) -> None:
        if self.ok.isEnabled():
            self.accept()

    def _extra(self) -> None:
        self.extra_pressed = True
        self.accept()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm()
            return
        super().keyPressEvent(event)
