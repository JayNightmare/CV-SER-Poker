# * Main window: pre-game setup (players + camera gate) and the dealer's game screens

import copy
import json
import time
from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import SESSIONS_DIR, Settings
from ..poker.ai import Decision, Mood, decide, situation_from_table
from ..poker.cards import card_pretty, card_str
from ..poker.chips import breakdown_text, unit
from ..poker.table import Act, Phase, Street, Table
from ..telemetry.hub import Seat, TelemetryHub, default_slots
from . import theme
from .camera_panel import CameraGrid
from .card_picker import CardPicker
from .dialogs import AddPlayerDialog, PlayerDialog, SettingsDialog, ShowdownDialog
from .table_view import TableView

STREET_NAMES = {
    Street.PREFLOP: "the flop",
    Street.FLOP: "the turn",
    Street.TURN: "the river",
}


def label(text: str = "", role: str = "") -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setProperty("role", role)
    return widget


def button(text: str, role: str = "", slot=None) -> QPushButton:
    widget = QPushButton(text)
    if role:
        widget.setProperty("role", role)
    if slot is not None:
        widget.clicked.connect(slot)
    widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return widget


class SessionLog:
    def __init__(self):
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        self.path = SESSIONS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"
        self.file = self.path.open("a", encoding="utf-8")

    def write(self, kind: str, **data) -> None:
        self.file.write(
            json.dumps({"t": time.time(), "event": kind, **data}, default=str) + "\n"
        )
        self.file.flush()

    def close(self) -> None:
        self.file.close()


class MainWindow(QMainWindow):
    def __init__(
        self,
        settings: Settings,
        hub: TelemetryHub,
        camera_gate: bool = True,
        log: Optional[SessionLog] = None,
        devices: bool = True,
    ):
        super().__init__()
        self.devices = devices
        self.settings = settings
        self.hub = hub
        self.camera_gate = camera_gate
        self.log = log
        self.table = self._new_table()
        self.undo_stack: list = []
        self.decision: Optional[Decision] = None
        self.decision_key = None
        self.thinking = False
        self.camera_window: Optional[QWidget] = None
        self.setWindowTitle("Poker Tell")
        self.resize(1360, 860)

        self.pages = QStackedWidget()
        self.setCentralWidget(self.pages)
        self.setup_page = self._build_setup()
        self.game_page = self._build_game()
        self.pages.addWidget(self.setup_page)
        self.pages.addWidget(self.game_page)
        self._shortcuts()
        self.apply_theme()

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start(1000)
        self.refresh_setup()

    # ---- helpers --------------------------------------------------------

    @property
    def chip_unit(self) -> int:
        return unit(self.settings.chip_values)

    def _new_table(self) -> Table:
        s = self.settings
        return Table(
            s.small_blind, s.big_blind, unit(s.chip_values), s.ai_name, s.starting_stack
        )

    def apply_theme(self) -> None:
        theme.ACCENT = self.settings.accent
        QApplication.instance().setStyleSheet(theme.stylesheet(self.settings.accent))
        self.refresh()

    def _write(self, kind: str, **data) -> None:
        if self.log is not None:
            self.log.write(kind, hand=self.table.hand_no, **data)

    def sync_seats(self) -> None:
        humans = [p for p in self.table.players if not p.is_ai]
        auto = [p for p in humans if not p.camera_manual]
        cameras = self.hub.player_camera_count or self.settings.required_cameras
        for player, (slot, pos) in zip(auto, default_slots(len(auto), cameras)):
            player.camera_slot, player.camera_pos = slot, pos
        known = {p.pid for p in humans}
        for pid in list(self.hub.seats):
            if pid not in known:
                self.hub.forget(pid)
        self.hub.set_seats([Seat(p.pid, p.camera_slot, p.camera_pos) for p in humans])

    def seat_names(self, slot: int) -> list:
        seats = sorted(
            (p for p in self.table.players if not p.is_ai and p.camera_slot == slot),
            key=lambda p: p.camera_pos,
        )
        return [p.name for p in seats]

    # ---- setup page -----------------------------------------------------

    def _build_setup(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(40, 28, 40, 28)
        outer.setSpacing(18)

        top = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.addWidget(label("Poker Tell", "title"))
        title_col.addWidget(
            label("Seat the table, check every camera, then start.", "muted")
        )
        top.addLayout(title_col)
        top.addStretch(1)
        top.addWidget(button("Settings", "link", self.open_settings))
        outer.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(48)

        left = QVBoxLayout()
        left.setSpacing(10)
        left.addWidget(label("Players", "section"))
        stack_row = QHBoxLayout()
        stack_row.addWidget(label("Starting chips"))
        self.start_stack = QSpinBox()
        self.start_stack.setRange(self.chip_unit, 10_000_000)
        self.start_stack.setSingleStep(50)
        self.start_stack.setValue(self.settings.starting_stack)
        self.start_stack.valueChanged.connect(self._starting_stack_changed)
        stack_row.addWidget(self.start_stack)
        stack_row.addStretch(1)
        left.addLayout(stack_row)

        self.roster = QVBoxLayout()
        self.roster.setSpacing(2)
        roster_holder = QWidget()
        roster_holder.setLayout(self.roster)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(roster_holder)
        scroll.setMinimumWidth(380)
        left.addWidget(scroll, 1)

        add_row = QHBoxLayout()
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("Player name")
        self.new_name.returnPressed.connect(self._setup_add)
        add_row.addWidget(self.new_name, 1)
        add_row.addWidget(button("Add", "", self._setup_add))
        left.addLayout(add_row)
        body.addLayout(left, 2)

        right = QVBoxLayout()
        right.setSpacing(10)
        cam_head = QHBoxLayout()
        cam_head.addWidget(label("Cameras", "section"))
        cam_head.addStretch(1)
        cam_head.addWidget(button("Rescan", "link", self.rescan))
        right.addLayout(cam_head)
        self.setup_cameras = CameraGrid(
            self.hub, self.seat_names, lambda: self.settings.accent, 2
        )
        right.addWidget(self.setup_cameras, 1)
        body.addLayout(right, 3)
        outer.addLayout(body, 1)

        bottom = QHBoxLayout()
        self.gate_label = label("", "muted")
        bottom.addWidget(self.gate_label, 1)
        self.start_button = button("Start game", "primary", self.start_game)
        self.start_button.setMinimumWidth(180)
        bottom.addWidget(self.start_button)
        outer.addLayout(bottom)
        return page

    def _starting_stack_changed(self, value: int) -> None:
        value -= value % self.chip_unit
        self.settings.starting_stack = value
        for player in self.table.players:
            player.stack = value
        self.refresh_setup()

    def _setup_add(self) -> None:
        name = self.new_name.text().strip() or f"Player {len(self.table.players)}"
        if len(self.table.players) >= 10:
            return
        self.table.add_player(
            name,
            self.settings.starting_stack
            - self.settings.starting_stack % self.chip_unit,
        )
        self.new_name.clear()
        self.sync_seats()
        self.refresh_setup()

    def _setup_remove(self, pid: int) -> None:
        self.table.remove_player(pid)
        self.sync_seats()
        self.refresh_setup()

    def _setup_move(self, pid: int, delta: int) -> None:
        self.table.move_player(pid, delta)
        self.sync_seats()
        self.refresh_setup()

    def refresh_setup(self) -> None:
        if not hasattr(self, "roster"):
            return
        while self.roster.count():
            item = self.roster.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        for player in self.table.players:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 4, 0, 4)
            name = label(player.name)
            name.setStyleSheet("font-weight: 700; font-size: 15px;")
            line.addWidget(name, 1)
            if player.is_ai:
                cam = "dealer proxy"
            elif player.camera_slot is None:
                cam = "no camera"
            else:
                cam = f"camera {player.camera_slot + 1}"
            line.addWidget(label(cam, "muted"))
            if not player.is_ai:
                line.addWidget(
                    button(
                        "↑",
                        "link",
                        lambda _=False, p=player.pid: self._setup_move(p, -1),
                    )
                )
                line.addWidget(
                    button(
                        "↓",
                        "link",
                        lambda _=False, p=player.pid: self._setup_move(p, 1),
                    )
                )
                line.addWidget(
                    button(
                        "✕", "link", lambda _=False, p=player.pid: self._setup_remove(p)
                    )
                )
            self.roster.addWidget(row)
        self.roster.addStretch(1)
        self._update_gate()

    def _update_gate(self) -> None:
        active = self.hub.active_player_cameras()
        need = self.settings.required_cameras
        humans = len(self.table.players) - 1
        dealer = any(s.key == "dealer" and s.active for s in self.hub.camera_status())
        parts = [
            f"{active}/{need} player cameras live",
            "dealer camera live" if dealer else "no dealer camera (voice gating off)",
        ]
        if self.hub.audio is not None:
            audio = self.hub.audio
            if audio.active:
                parts.append(
                    "mic + SER live"
                    if audio.ser is not None
                    else "mic live, SER missing (run scripts.fetch_ser_model)"
                )
            else:
                parts.append(f"mic error: {audio.error}")
        cams_ok = active >= need or not self.camera_gate
        if not self.camera_gate and active < need:
            parts.append("camera gate disabled")
        if humans < 1:
            parts.append("add at least one player")
        self.gate_label.setText("   ·   ".join(parts))
        self.start_button.setEnabled(cams_ok and humans >= 1)

    def rescan(self) -> None:
        if not self.devices:
            self.refresh_setup()
            return
        self.hub.width, self.hub.height = (
            self.settings.camera_width,
            self.settings.camera_height,
        )
        self.hub.fps = self.settings.camera_fps
        self.hub.enable_audio = self.settings.audio_enabled
        self.hub.scan()
        self.sync_seats()
        self.refresh_setup()

    def start_game(self) -> None:
        self.rescan()
        if not self.start_button.isEnabled():
            return
        self.settings.save()
        self._write(
            "game_start",
            players=[(p.pid, p.name, p.stack) for p in self.table.players],
            settings=self.settings.__dict__,
        )
        self.pages.setCurrentWidget(self.game_page)
        self.refresh()

    # ---- game page ------------------------------------------------------

    def _build_game(self) -> QWidget:
        page = QWidget()
        page.setObjectName("page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 16, 28, 18)
        outer.setSpacing(10)

        top = QHBoxLayout()
        self.hand_label = label("", "section")
        top.addWidget(self.hand_label)
        top.addStretch(1)
        top.addWidget(label("AI mood", "muted"))
        self.mood_box = QComboBox()
        self.mood_box.addItems([m.value for m in Mood])
        self.mood_box.setCurrentText(self.settings.mood)
        self.mood_box.currentTextChanged.connect(self._mood_changed)
        self.mood_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        top.addWidget(self.mood_box)
        for text, slot in (
            ("Add player", self.add_player),
            ("Cameras", self.show_cameras),
            ("Settings", self.open_settings),
            ("Undo", self.undo),
        ):
            top.addWidget(button(text, "link", slot))
        outer.addLayout(top)

        self.table_view = TableView()
        self.table_view.seat_clicked.connect(self.edit_player)
        outer.addWidget(self.table_view, 1)

        self.banner = QFrame()
        self.banner.setProperty("role", "banner")
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(22, 14, 22, 14)
        text_col = QVBoxLayout()
        self.banner_kicker = label("", "section")
        self.banner_title = label("")
        self.banner_title.setStyleSheet("font-size: 30px; font-weight: 800;")
        self.banner_detail = label("", "muted")
        self.banner_detail.setWordWrap(True)
        text_col.addWidget(self.banner_kicker)
        text_col.addWidget(self.banner_title)
        text_col.addWidget(self.banner_detail)
        banner_layout.addLayout(text_col, 1)
        self.banner_button = button("", "primary", self.primary_action)
        self.banner_button.setMinimumWidth(200)
        banner_layout.addWidget(self.banner_button)
        outer.addWidget(self.banner)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.actor_label = label("")
        self.actor_label.setStyleSheet("font-size: 16px; font-weight: 700;")
        bar.addWidget(self.actor_label, 1)
        self.fold_button = button("Fold  F", "", lambda: self.human_act(Act.FOLD))
        self.call_button = button("Check  C", "", lambda: self.human_act(Act.CALL))
        self.raise_amount = QSpinBox()
        self.raise_amount.setMinimumWidth(110)
        self.raise_button = button("Raise  R", "", lambda: self.human_act(Act.RAISE))
        self.allin_button = button("All in  A", "", lambda: self.human_act(Act.ALL_IN))
        for widget in (
            self.fold_button,
            self.call_button,
            self.raise_amount,
            self.raise_button,
            self.allin_button,
        ):
            bar.addWidget(widget)
        outer.addLayout(bar)
        return page

    def _shortcuts(self) -> None:
        bindings = {
            "F": lambda: self.human_act(Act.FOLD),
            "C": lambda: self.human_act(Act.CALL),
            "R": lambda: self.human_act(Act.RAISE),
            "A": lambda: self.human_act(Act.ALL_IN),
            "Return": self.primary_action,
            "Enter": self.primary_action,
            "N": self.next_hand_shortcut,
            "Ctrl+Z": self.undo,
        }
        for key, slot in bindings.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(
                lambda s=slot: self.pages.currentWidget() is self.game_page and s()
            )

    def _mood_changed(self, mood: str) -> None:
        self.settings.mood = mood
        self.settings.save()
        self.decision_key = None
        self.refresh()

    # ---- game actions ---------------------------------------------------

    def _snapshot(self) -> None:
        self.undo_stack.append(copy.deepcopy(self.table))
        del self.undo_stack[:-60]

    def undo(self) -> None:
        if not self.undo_stack:
            return
        self.table = self.undo_stack.pop()
        self.decision_key = None
        self._write("undo")
        self.sync_seats()
        self.refresh()

    def _guard(self, fn) -> bool:
        try:
            fn()
            return True
        except ValueError as exc:
            QMessageBox.warning(self, "Not allowed", str(exc))
            return False

    def primary_action(self) -> None:
        phase = self.table.phase
        if phase in (Phase.SETUP, Phase.HAND_OVER):
            self.next_hand()
        elif phase == Phase.HOLE:
            self.enter_hole()
        elif phase == Phase.BOARD:
            self.enter_board()
        elif phase == Phase.SHOWDOWN:
            self.enter_showdown()
        elif (
            phase == Phase.BETTING
            and self.table.to_act == self.table.ai.pid
            and self.decision
        ):
            self.execute_ai()

    def next_hand_shortcut(self) -> None:
        if self.table.phase in (Phase.SETUP, Phase.HAND_OVER):
            self.next_hand()

    def next_hand(self) -> None:
        self._snapshot()
        if not self._guard(self.table.start_hand):
            self.undo_stack.pop()
            return
        t = self.table
        self._write(
            "hand_start",
            button=t.button,
            sb=t.sb_pid,
            bb=t.bb_pid,
            stacks={p.pid: p.stack + p.total_bet for p in t.players},
        )
        self.refresh()
        if t.phase == Phase.HOLE:
            QTimer.singleShot(0, self.enter_hole)

    def enter_hole(self) -> None:
        picker = CardPicker("AI hole cards", 2, parent=self)
        if picker.exec():
            self.apply_hole(picker.selected)

    def apply_hole(self, cards: list) -> None:
        self._snapshot()
        if self._guard(lambda: self.table.set_ai_hole(cards)):
            self._write("ai_hole", cards=[card_str(c) for c in cards])
        self.refresh()

    def enter_board(self) -> None:
        needed = self.table.board_cards_needed()
        name = {3: "Flop", 1: "Turn" if len(self.table.board) == 3 else "River"}[needed]
        picker = CardPicker(
            name, needed, used=[*self.table.board, *self.table.ai.hole], parent=self
        )
        if picker.exec():
            self.apply_board(picker.selected)

    def apply_board(self, cards: list) -> None:
        self._snapshot()
        if self._guard(lambda: self.table.deal_board(cards)):
            self._write("board", cards=[card_str(c) for c in self.table.board])
            if self.table.phase == Phase.HAND_OVER:
                self._log_results()
        self.refresh()

    def enter_showdown(self) -> None:
        t = self.table
        dialog = ShowdownDialog(
            t.showdown_contenders(), t.board, t.ai.hole if t.ai.live else [], self
        )
        if dialog.exec():
            self.apply_showdown(dialog.result_shown)

    def apply_showdown(self, shown: dict) -> None:
        self._snapshot()
        if self._guard(lambda: self.table.showdown(shown)):
            self._write(
                "showdown",
                shown={
                    pid: [card_str(c) for c in cards] if cards else None
                    for pid, cards in shown.items()
                },
            )
            self._log_results()
        self.refresh()

    def human_act(self, action: Act) -> None:
        t = self.table
        if t.phase != Phase.BETTING or t.to_act is None:
            return
        pid = t.to_act
        legal = t.legal()
        raise_to = None
        if action == Act.CALL and legal.to_call == 0:
            action = Act.CHECK
        if action == Act.RAISE:
            if not legal.can_raise:
                return
            raise_to = self.raise_amount.value()
            if raise_to >= legal.max_raise_to:
                action = Act.ALL_IN
        player = t.player(pid)
        read = None if player.is_ai else self.hub.read_for(pid)
        seconds = None if player.is_ai else self.hub.record_decision(pid)
        self._apply(
            action,
            raise_to,
            read.score if read else None,
            seconds,
            override=player.is_ai,
        )

    def execute_ai(self) -> None:
        d = self.decision
        if d is None:
            return
        self._apply(d.action, d.raise_to, None, None, override=False)

    def _apply(self, action: Act, raise_to, read, seconds, override: bool) -> None:
        t = self.table
        pid = t.to_act
        self._snapshot()
        before = t.player(pid).street_bet
        try:
            record = t.act(action, raise_to, read=read, decision_seconds=seconds)
        except ValueError as exc:
            self.undo_stack.pop()
            QMessageBox.warning(self, "Not allowed", str(exc))
            return
        extra = {}
        if t.player(pid).is_ai and self.decision is not None:
            extra = {
                "ai_command": self.decision.label,
                "equity": round(self.decision.equity, 3),
                "override": override,
            }
        self._write(
            "action",
            pid=pid,
            street=record.street,
            action=record.action.value,
            put_in=record.put_in,
            to=before + record.put_in,
            read=read,
            seconds=seconds,
            pot=record.pot_after,
            **extra,
        )
        if t.phase == Phase.HAND_OVER:
            self._log_results()
        self.refresh()

    def _log_results(self) -> None:
        self._write(
            "hand_end",
            results=[r.__dict__ for r in self.table.results],
            stacks={p.pid: p.stack for p in self.table.players},
        )

    def add_player(self) -> None:
        dialog = AddPlayerDialog(
            f"Player {len(self.table.players)}",
            self.settings.starting_stack,
            self.chip_unit,
            self,
        )
        if not dialog.exec():
            return
        player = self.table.add_player(
            dialog.name.text().strip() or "Player",
            dialog.stack.value() - dialog.stack.value() % self.chip_unit,
        )
        self._write(
            "player_added", pid=player.pid, name=player.name, stack=player.stack
        )
        self.sync_seats()
        self.refresh()

    def edit_player(self, pid: int) -> None:
        t = self.table
        player = t.player(pid)
        dialog = PlayerDialog(
            player,
            self.hub.player_camera_count,
            not t.hand_active,
            not t.hand_active,
            self.chip_unit,
            self,
        )
        if not dialog.exec():
            return
        if dialog.removed:
            self._snapshot()
            hand_over_before = t.phase
            if self._guard(lambda: t.remove_player(pid)):
                self._write("player_removed", pid=pid)
                if hand_over_before != Phase.HAND_OVER and t.phase == Phase.HAND_OVER:
                    self._log_results()
            self.sync_seats()
            self.refresh()
            return
        player.name = dialog.name.text().strip() or player.name
        if not t.hand_active and dialog.stack.value() != player.stack:
            self._guard(
                lambda: t.set_stack(
                    pid, dialog.stack.value() - dialog.stack.value() % self.chip_unit
                )
            )
            if player.stack:
                player.sitting_out = False
        slot, pos = dialog.camera
        if slot == "auto":
            player.camera_manual = False
        else:
            player.camera_manual, player.camera_slot, player.camera_pos = (
                True,
                slot,
                pos,
            )
        if dialog.moved:
            self._guard(lambda: t.move_player(pid, dialog.moved))
        self.sync_seats()
        self.refresh()

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self.table.hand_active, self)
        if not dialog.exec():
            return
        old = self.settings
        self.settings = dialog.result_settings
        self.settings.save()
        self.hub.weights = self.settings.weights
        if not self.table.hand_active:
            self.table.small_blind = self.settings.small_blind
            self.table.big_blind = self.settings.big_blind
            self.table.chip_unit = self.chip_unit
        if old.starting_stack != self.settings.starting_stack and hasattr(
            self, "start_stack"
        ):
            self.start_stack.blockSignals(True)
            self.start_stack.setValue(self.settings.starting_stack)
            self.start_stack.blockSignals(False)
        self.mood_box.setCurrentText(self.settings.mood)
        self.decision_key = None
        self.apply_theme()
        self.refresh_setup()

    def show_cameras(self) -> None:
        if self.camera_window is None:
            window = QWidget()
            window.setObjectName("page")
            window.setWindowTitle("Cameras")
            layout = QVBoxLayout(window)
            layout.setContentsMargins(20, 16, 20, 16)
            head = QHBoxLayout()
            head.addWidget(label("Cameras", "title"))
            head.addStretch(1)
            head.addWidget(button("Rescan", "link", self.rescan))
            layout.addLayout(head)
            layout.addWidget(
                CameraGrid(self.hub, self.seat_names, lambda: self.settings.accent, 3),
                1,
            )
            window.resize(1000, 620)
            self.camera_window = window
        self.camera_window.show()
        self.camera_window.raise_()

    # ---- AI -------------------------------------------------------------

    def _maybe_think(self) -> None:
        t = self.table
        if t.phase != Phase.BETTING or t.to_act != t.ai.pid:
            self.decision = None
            self.decision_key = None
            return
        key = (t.hand_no, len(t.history), self.settings.mood)
        if key == self.decision_key or self.thinking:
            return
        self.decision_key = key
        self.decision = None
        self.thinking = True
        QTimer.singleShot(30, self._think)

    def _think(self) -> None:
        t = self.table
        try:
            if t.phase != Phase.BETTING or t.to_act != t.ai.pid:
                return
            reads = {
                pid: (r.score, r.confidence) for pid, r in self.hub.reads().items()
            }
            situation = situation_from_table(t, reads)
            self.decision = decide(
                situation,
                Mood(self.settings.mood),
                iterations=self.settings.mc_iterations,
                time_budget=self.settings.mc_seconds,
            )
        finally:
            self.thinking = False
        self.refresh()

    # ---- refresh --------------------------------------------------------

    def _tick(self) -> None:
        self.hub.tick()
        if self.pages.currentWidget() is self.setup_page:
            self._update_gate()
        else:
            self._paint_table()

    def _paint_table(self, headline: str = "") -> None:
        self.table_view.show_state(
            self.table,
            self.hub.reads(),
            self.settings.accent,
            headline or getattr(self, "_headline", ""),
        )

    def refresh(self) -> None:
        if not hasattr(self, "table_view"):
            return
        t = self.table
        human_actor = (
            t.to_act
            if t.phase == Phase.BETTING
            and t.to_act is not None
            and not t.player(t.to_act).is_ai
            else None
        )
        self.hub.set_actor(human_actor)
        self._maybe_think()
        self.hand_label.setText(f"Hand {t.hand_no}" if t.hand_no else "Ready")
        self._update_banner()
        self._update_action_bar()
        self._paint_table()

    def _set_banner(
        self,
        kicker: str,
        title: str,
        detail: str,
        button_text: str,
        enabled: bool = True,
    ) -> None:
        self.banner_kicker.setText(kicker)
        self.banner_title.setText(title)
        self.banner_detail.setText(detail)
        self.banner_button.setText(button_text)
        self.banner_button.setVisible(bool(button_text))
        self.banner_button.setEnabled(enabled)

    def _update_banner(self) -> None:
        t = self.table
        ai = t.ai
        self._headline = ""
        if t.phase == Phase.SETUP:
            self._set_banner(
                "Ready",
                "Start the first hand",
                "The button starts with the AI. Blinds "
                f"{t.small_blind}/{t.big_blind}.",
                "Start hand  N",
            )
        elif t.phase == Phase.HAND_OVER:
            lines = []
            for result in t.results:
                names = ", ".join(
                    t.player(pid).name for pid in result.winners if self._has(pid)
                )
                hand = f" with {result.hand_name}" if result.hand_name else ""
                lines.append(
                    f"{names} win{'s' if len(result.winners) == 1 else ''} "
                    f"{result.amount}{hand}"
                )
            self._set_banner(
                "Hand over",
                lines[0] if lines else "Hand over",
                "   ".join(lines[1:]) + "  Push the pot, then start the next hand.",
                "Next hand  N",
            )
        elif t.phase == Phase.HOLE:
            self._set_banner(
                "Deal",
                "Deal two cards to every player",
                "Then enter the AI's two cards. Only the dealer sees this screen.",
                "Enter AI cards  ⏎",
            )
        elif t.phase == Phase.BOARD:
            needed = t.board_cards_needed()
            street = STREET_NAMES.get(t.street, "the board")
            self._set_banner(
                "Deal",
                f"Burn one, deal {street}",
                f"Enter the {needed} new card{'s' if needed > 1 else ''}.",
                f"Enter {street.split()[-1]}  ⏎",
            )
        elif t.phase == Phase.SHOWDOWN:
            self._set_banner(
                "Showdown",
                "Players show their cards",
                (
                    "AI shows " + " ".join(card_pretty(c) for c in ai.hole)
                    if ai.live
                    else "Enter each hand that is shown."
                ),
                "Enter hands  ⏎",
            )
        elif t.to_act == ai.pid:
            d = self.decision
            if d is None:
                self._set_banner("AI is thinking", "…", "", "Execute  ⏎", enabled=False)
            else:
                chips = ""
                if d.put_in:
                    try:
                        chips = (
                            "Push "
                            + breakdown_text(d.put_in, self.settings.chip_values)
                            + ".  "
                        )
                    except ValueError:
                        chips = f"Push {d.put_in}.  "
                say = {
                    Act.FOLD: "Fold the AI's cards face down.",
                    Act.CHECK: "Tap the table.",
                    Act.CALL: "Say “call”.",
                    Act.BET: "Say the bet.",
                    Act.RAISE: "Say the raise.",
                    Act.ALL_IN: "Say “all in”.",
                }[d.action]
                self._set_banner(
                    f"AI command   ·   {self.settings.mood.lower()}",
                    d.label,
                    f"{chips}{say}   "
                    + "  ·  ".join(d.reasons)
                    + "   (Use the buttons below to override.)",
                    "Done  ⏎",
                )
        else:
            player = t.player(t.to_act)
            legal = t.legal()
            read = self.hub.read_for(player.pid)
            text = f"{legal.to_call} to call" if legal.to_call else "can check"
            self._set_banner(
                f"Watching {player.name}",
                f"{player.name} to act",
                f"{text}. Read {read.score:.0%} "
                f"(confidence {read.confidence:.0%}). Enter what they do below.",
                "",
            )
        self.banner.setStyle(self.banner.style())

    def _has(self, pid: int) -> bool:
        return any(p.pid == pid for p in self.table.players)

    def _update_action_bar(self) -> None:
        t = self.table
        active = t.phase == Phase.BETTING and t.to_act is not None
        for widget in (
            self.fold_button,
            self.call_button,
            self.raise_amount,
            self.raise_button,
            self.allin_button,
        ):
            widget.setEnabled(active)
        if not active:
            self.actor_label.setText("")
            return
        player = t.player(t.to_act)
        legal = t.legal()
        self.actor_label.setText(
            f"{player.name}" + ("  (override)" if player.is_ai else "")
        )
        self.call_button.setText(
            f"Call {legal.to_call}  C" if legal.to_call else "Check  C"
        )
        self.raise_button.setText(("Bet" if legal.is_bet else "Raise to") + "  R")
        self.raise_button.setEnabled(legal.can_raise)
        self.raise_amount.setEnabled(legal.can_raise)
        self.allin_button.setEnabled(player.stack > 0)
        if legal.can_raise:
            self.raise_amount.setRange(legal.min_raise_to, legal.max_raise_to)
            self.raise_amount.setSingleStep(self.chip_unit)
            if self.raise_amount.value() < legal.min_raise_to:
                self.raise_amount.setValue(legal.min_raise_to)

    def closeEvent(self, event) -> None:
        self.tick_timer.stop()
        if self.camera_window is not None:
            self.camera_window.close()
        self.hub.stop()
        if self.log is not None:
            self.log.close()
        super().closeEvent(event)
