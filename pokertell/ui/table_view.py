# * Line-art round table: AI at 6 o'clock, players spread evenly clockwise from it

import math
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..poker.cards import card_pretty, is_red
from ..poker.table import Act, Phase, Table
from . import theme

RED_SUIT = "#F87171"
ACTION_WORDS = {
    Act.FOLD: "fold",
    Act.CHECK: "check",
    Act.CALL: "call",
    Act.BET: "bet",
    Act.RAISE: "raise",
    Act.ALL_IN: "all in",
    Act.SMALL_BLIND: "SB",
    Act.BIG_BLIND: "BB",
}


def seat_angles(count: int) -> list:
    """Screen angles (radians, y down) with seat 0 at the bottom, going clockwise."""
    return [math.pi / 2 + k * 2 * math.pi / count for k in range(count)]


def draw_card(p: QPainter, rect: QRectF, card: Optional[int], accent: str = "") -> None:
    if card is None:
        pen = QPen(QColor(theme.LINE), 1.2, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 5, 5)
        return
    p.setPen(QPen(QColor(accent or theme.TEXT_DIM), 1.4))
    p.setBrush(QColor(theme.BG))
    p.drawRoundedRect(rect, 5, 5)
    p.setPen(QColor(RED_SUIT if is_red(card) else theme.TEXT))
    p.setFont(theme.font(int(rect.height() * 0.34), QFont.Weight.Bold))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, card_pretty(card))


class TableView(QWidget):
    seat_clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(640, 480)
        self.table: Optional[Table] = None
        self.reads: dict = {}
        self.accent = "#F59E0B"
        self.headline = ""
        self._hit: dict = {}
        self.setMouseTracking(True)

    def show_state(
        self, table: Table, reads: dict, accent: str, headline: str = ""
    ) -> None:
        self.table, self.reads, self.accent, self.headline = (
            table,
            reads,
            accent,
            headline,
        )
        self.update()

    def mousePressEvent(self, event) -> None:
        for pid, rect in self._hit.items():
            if rect.contains(event.position()):
                self.seat_clicked.emit(pid)
                return

    def mouseMoveEvent(self, event) -> None:
        over = any(r.contains(event.position()) for r in self._hit.values())
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor
        )

    def paintEvent(self, event) -> None:
        if self.table is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()
        center = QPointF(w / 2, h / 2 - 10)
        radius = max(120.0, min(w * 0.28, h / 2 - 104))
        seat_radius = radius + 58
        table = self.table

        p.setPen(QPen(QColor(theme.LINE), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(center, radius, radius)
        p.setPen(QPen(QColor(theme.LINE), 1, Qt.PenStyle.DotLine))
        p.drawEllipse(center, radius - 14, radius - 14)

        self._draw_center(p, center, radius)
        self._hit = {}
        angles = seat_angles(len(table.players))
        for player, angle in zip(table.players, angles):
            direction = QPointF(math.cos(angle), math.sin(angle))
            self._draw_seat(p, player, center, direction, radius, seat_radius)
        p.end()

    def _draw_center(self, p: QPainter, c: QPointF, radius: float) -> None:
        table = self.table
        card_h = max(44, min(70, radius * 0.26))
        card_w = card_h * 0.7
        gap = 8
        total = 5 * card_w + 4 * gap
        for i in range(5):
            rect = QRectF(
                c.x() - total / 2 + i * (card_w + gap),
                c.y() - card_h / 2,
                card_w,
                card_h,
            )
            draw_card(p, rect, table.board[i] if i < len(table.board) else None)

        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font(12, QFont.Weight.Bold))
        top = c.y() - card_h / 2
        p.drawText(
            QRectF(c.x() - 150, top - 62, 300, 18),
            Qt.AlignmentFlag.AlignCenter,
            f"HAND {table.hand_no}" if table.hand_no else "READY",
        )
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.font(26, QFont.Weight.Bold))
        p.drawText(
            QRectF(c.x() - 150, top - 46, 300, 34),
            Qt.AlignmentFlag.AlignCenter,
            f"Pot {table.pot_total()}" if table.hand_active else "",
        )
        if self.headline:
            p.setPen(QColor(theme.TEXT_DIM))
            p.setFont(theme.font(14, QFont.Weight.DemiBold))
            p.drawText(
                QRectF(c.x() - radius, c.y() + card_h / 2 + 8, 2 * radius, 22),
                Qt.AlignmentFlag.AlignCenter,
                self.headline,
            )

        ai = table.ai
        if ai.hole:
            small_h = card_h * 0.8
            small_w = small_h * 0.7
            y = c.y() + radius * 0.48
            for i, card in enumerate(ai.hole):
                rect = QRectF(
                    c.x() - small_w - 3 + i * (small_w + 6),
                    y - small_h / 2,
                    small_w,
                    small_h,
                )
                draw_card(p, rect, card, self.accent)

    def _draw_seat(
        self,
        p: QPainter,
        player,
        c: QPointF,
        d: QPointF,
        radius: float,
        seat_radius: float,
    ) -> None:
        table = self.table
        pos = c + d * seat_radius
        read = self.reads.get(player.pid)
        dimmed = player.folded or not player.in_hand
        p.setOpacity(0.35 if dimmed and table.hand_active else 1.0)

        to_act = table.phase == Phase.BETTING and table.to_act == player.pid
        if to_act:
            p.setPen(QPen(QColor(self.accent), 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(pos, 22, 22)

        if player.is_ai:
            p.setPen(QPen(QColor(self.accent), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(pos.x() - 11, pos.y() - 11, 22, 22))
        else:
            score = read.score if read else 0.12
            confidence = read.confidence if read else 0.0
            color = theme.read_color(score, self.accent)
            p.setPen(QPen(color, 2.5))
            p.setBrush(color if confidence >= 0.5 else Qt.BrushStyle.NoBrush)
            p.drawEllipse(pos, 12, 12)
            if read and not read.face_visible and player.camera_slot is not None:
                p.setPen(QPen(QColor(theme.MUTED), 1.5))
                p.drawLine(pos + QPointF(-16, 16), pos + QPointF(16, -16))

        markers = []
        if table.hand_active or table.phase == Phase.HAND_OVER:
            if player.pid == table.button:
                markers.append("D")
            if player.pid == table.sb_pid and table.hand_active:
                markers.append("SB")
            if player.pid == table.bb_pid and table.hand_active:
                markers.append("BB")
        # Labels sit beside the dot, on the outer side; markers go on the other side.
        right = d.x() >= -0.2
        for i, marker in enumerate(markers):
            m = pos + QPointF((-1 if right else 1) * (34 + i * 28), 0)
            p.setPen(QPen(QColor(theme.TEXT_DIM), 1.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(m, 12, 12)
            p.setFont(theme.font(10 if len(marker) > 1 else 12, QFont.Weight.Bold))
            p.drawText(
                QRectF(m.x() - 12, m.y() - 12, 24, 24),
                Qt.AlignmentFlag.AlignCenter,
                marker,
            )

        block_w, block_h = 160, 64
        x = pos.x() + 26 if right else pos.x() - 26 - block_w
        rect = QRectF(x, pos.y() - block_h / 2, block_w, block_h)
        align = Qt.AlignmentFlag.AlignVCenter | (
            Qt.AlignmentFlag.AlignLeft if right else Qt.AlignmentFlag.AlignRight
        )
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.font(15, QFont.Weight.Bold))
        p.drawText(QRectF(rect.x(), rect.y(), block_w, 20), align, player.name)
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font(13, QFont.Weight.DemiBold))
        status = f"{player.stack}"
        if player.all_in and table.hand_active:
            status += "  all in"
        elif not player.in_hand and table.hand_active:
            status += "  next hand" if player.stack else "  out"
        elif player.leaving:
            status += "  leaving"
        p.drawText(QRectF(rect.x(), rect.y() + 20, block_w, 18), align, status)
        if not player.is_ai and read is not None:
            p.setPen(theme.read_color(read.score, self.accent))
            p.setFont(theme.font(17, QFont.Weight.ExtraBold))
            label = (
                f"bluff {read.score:.0%}" if read.confidence >= 0.15 else "calibrating"
            )
            p.drawText(QRectF(rect.x(), rect.y() + 38, block_w, 24), align, label)
        self._hit[player.pid] = QRectF(pos.x() - 40, pos.y() - 30, 80, 60).united(rect)

        last = (
            next(
                (
                    r
                    for r in reversed(table.history)
                    if r.pid == player.pid and r.street == int(table.street)
                ),
                None,
            )
            if table.hand_active
            else None
        )
        bet = player.street_bet if table.hand_active else 0
        bet_pos = c + d * (radius - 34)
        if bet or (last and last.action in (Act.CHECK, Act.FOLD)):
            p.setOpacity(1.0 if not dimmed else 0.5)
            if bet:
                p.setPen(QColor(self.accent))
                p.setFont(theme.font(22, QFont.Weight.ExtraBold))
                p.drawText(
                    QRectF(bet_pos.x() - 60, bet_pos.y() - 16, 120, 28),
                    Qt.AlignmentFlag.AlignCenter,
                    str(bet),
                )
            if last:
                p.setPen(QColor(theme.MUTED))
                p.setFont(theme.font(11, QFont.Weight.Bold))
                offset = 14 if bet else -6
                p.drawText(
                    QRectF(bet_pos.x() - 60, bet_pos.y() + offset, 120, 16),
                    Qt.AlignmentFlag.AlignCenter,
                    ACTION_WORDS.get(last.action, "").upper(),
                )
        p.setOpacity(1.0)
