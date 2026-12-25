# * Live camera previews with face boxes and status lines

import cv2
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from ..telemetry.hub import DEALER, TelemetryHub
from . import theme


class CameraTile(QWidget):
    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.image = QLabel()
        self.image.setMinimumSize(240, 180)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setStyleSheet(f"border: 1px solid {theme.LINE}; border-radius: 6px;")
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: 700;")
        self.status = QLabel()
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.image, 1)
        layout.addWidget(self.title)
        layout.addWidget(self.status)

    def show_frame(self, frame, boxes, accent: str, seats: list) -> None:
        if frame is None:
            self.image.setText("no signal")
            return
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, _ = rgb.shape
        pixmap = QPixmap.fromImage(
            QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        )
        painter = QPainter(pixmap)
        painter.setPen(QPen(QColor(accent), 3))
        for x0, y0, x1, y1 in boxes:
            painter.drawRect(QRectF(x0 * w, y0 * h, (x1 - x0) * w, (y1 - y0) * h))
        painter.setFont(theme.font(max(14, h // 20)))
        for i, name in enumerate(seats):
            painter.drawText(
                QRectF(
                    i * w / max(1, len(seats)),
                    h - h // 10,
                    w / max(1, len(seats)),
                    h // 12,
                ),
                Qt.AlignmentFlag.AlignCenter,
                name,
            )
        painter.end()
        self.image.setPixmap(
            pixmap.scaled(
                self.image.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class CameraGrid(QWidget):
    """Shows every discovered camera. ``seat_names(slot)`` returns names expected in a camera."""

    def __init__(
        self,
        hub: TelemetryHub,
        seat_names=lambda slot: [],
        accent=lambda: theme.ACCENT,
        columns: int = 3,
        parent=None,
    ):
        super().__init__(parent)
        self.hub = hub
        self.seat_names = seat_names
        self.accent = accent
        self.columns = columns
        self.grid = QGridLayout(self)
        self.grid.setSpacing(16)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.tiles: dict = {}
        self.empty = QLabel("No cameras found. Plug in the USB hub and press Rescan.")
        self.empty.setProperty("role", "muted")
        self.grid.addWidget(self.empty, 0, 0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, event) -> None:
        self.timer.start(150)
        self.refresh()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self) -> None:
        statuses = self.hub.camera_status()
        keys = [s.key for s in statuses]
        if keys != list(self.tiles) or (not keys and self.empty.parent() is None):
            for tile in self.tiles.values():
                tile.setParent(None)
            self.empty.setParent(None)
            self.tiles = {}
            for i, key in enumerate(keys):
                tile = CameraTile(key)
                self.tiles[key] = tile
                self.grid.addWidget(tile, i // self.columns, i % self.columns)
            if not keys:
                self.grid.addWidget(self.empty, 0, 0)
        for status in statuses:
            tile = self.tiles[status.key]
            if status.key == DEALER:
                tile.title.setText("Dealer camera")
                seats = []
            else:
                slot = int(status.key[3:])
                tile.title.setText(f"Camera {slot + 1}")
                seats = self.seat_names(slot)
            state = (
                f"live  {status.fps:.0f} fps  {status.faces} face(s)"
                if status.active
                else status.error or "starting"
            )
            dot = theme.OK if status.active else theme.DANGER
            tile.status.setText(
                f"<span style='color:{dot}'>●</span> {state}<br>{status.label}"
            )
            worker = self.hub.workers.get(status.key)
            frame, boxes = worker.preview() if worker else (None, [])
            tile.show_frame(frame, boxes, self.accent(), seats)
