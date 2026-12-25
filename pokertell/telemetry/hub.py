# * Glue between devices, seats and tell scores. The UI calls ``tick()`` about once a second

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import devices as devmod
from .audio import AudioMonitor, Utterance
from .face import FaceWindow
from .tells import NEUTRAL, PlayerTells, Read

log = logging.getLogger(__name__)

DEALER = "dealer"
DEALER_TALK_JAW_VAR = 0.004


@dataclass
class Seat:
    pid: int
    slot: Optional[int]
    pos: int


@dataclass
class CameraStatus:
    key: str
    label: str
    active: bool
    fps: float
    faces: int
    error: Optional[str]


def default_slots(count: int, cameras: int) -> list:
    """Spread ``count`` players over ``cameras`` cameras in seat order: ``(slot, pos)`` pairs."""
    if cameras <= 0:
        return [(None, 0)] * count
    slots = [min(cameras - 1, k * cameras // max(1, count)) for k in range(count)]
    out, seen = [], {}
    for slot in slots:
        out.append((slot, seen.get(slot, 0)))
        seen[slot] = seen.get(slot, 0) + 1
    return out


def assign_faces(faces: list, seats: list) -> dict:
    """Map faces (sorted left to right) to seats sharing one camera, by expected x position."""
    seats = sorted(seats, key=lambda s: s.pos)
    if not faces or not seats:
        return {}
    if len(faces) == len(seats):
        return {seat.pid: face for seat, face in zip(seats, faces)}
    expected = {seat.pid: (i + 0.5) / len(seats) for i, seat in enumerate(seats)}
    pairs = sorted(
        (
            (abs(face.x - x), pid, n)
            for pid, x in expected.items()
            for n, face in enumerate(faces)
        ),
        key=lambda p: p[0],
    )
    taken_pid, taken_face, out = set(), set(), {}
    for _, pid, n in pairs:
        if pid in taken_pid or n in taken_face:
            continue
        out[pid] = faces[n]
        taken_pid.add(pid)
        taken_face.add(n)
    return out


class TelemetryHub:
    def __init__(
        self,
        models_dir: Path,
        weights: Optional[dict] = None,
        width: int = 640,
        height: int = 480,
        fps: int = 10,
        enable_audio: bool = True,
    ):
        self.models_dir = Path(models_dir)
        self.weights = weights or {"vision": 0.5, "voice": 0.3, "tempo": 0.2}
        self.width, self.height, self.fps = width, height, fps
        self.enable_audio = enable_audio
        self.lock = threading.RLock()
        self.workers: dict = {}
        self.labels: dict = {}
        self.player_camera_count = 0
        self.seats: dict[int, Seat] = {}
        self.windows: dict[int, FaceWindow] = {}
        self.tells: dict[int, PlayerTells] = {}
        self.dealer_window = FaceWindow(seconds=15)
        self.actor: Optional[int] = None
        self.turn_started = 0.0
        self.audio: Optional[AudioMonitor] = None
        self.utterances = 0
        self.discarded_dealer = 0

    # ---- devices --------------------------------------------------------

    def scan(self) -> None:
        """(Re)discover cameras; keeps running workers whose device is still present."""
        dealer, players = devmod.split(devmod.discover())
        wanted = {}
        if dealer is not None:
            wanted[DEALER] = dealer
        for i, device in enumerate(players):
            wanted[f"cam{i}"] = device
        with self.lock:
            for key in list(self.workers):
                worker = self.workers[key]
                if key not in wanted or wanted[key].node != worker.node:
                    worker.stop()
                    del self.workers[key]
            self.player_camera_count = len(players)
            self.labels = {key: device.label for key, device in wanted.items()}
        from .camera import CameraWorker

        model = self.models_dir / "face_landmarker.task"
        for key, device in wanted.items():
            if key in self.workers:
                continue
            worker = CameraWorker(
                key,
                device.node,
                model,
                self._on_faces,
                num_faces=1 if key == DEALER else 3,
                width=self.width,
                height=self.height,
                fps=self.fps,
            )
            self.workers[key] = worker
            worker.start()
        if self.enable_audio and self.audio is None:
            self.audio = AudioMonitor(self._on_utterance, self.models_dir)
            self.audio.start()

    def stop(self) -> None:
        for worker in list(self.workers.values()):
            worker.stop()
        self.workers.clear()
        if self.audio is not None:
            self.audio.stop()
            self.audio = None

    def camera_status(self) -> list:
        out = []
        for key in sorted(self.labels, key=lambda k: (k != DEALER, k)):
            worker = self.workers.get(key)
            out.append(
                CameraStatus(
                    key,
                    self.labels[key],
                    bool(worker and worker.active),
                    worker.measured_fps if worker else 0.0,
                    worker.faces_seen if worker else 0,
                    worker.error if worker else "not started",
                )
            )
        return out

    def active_player_cameras(self) -> int:
        return sum(1 for s in self.camera_status() if s.key != DEALER and s.active)

    # ---- seats ----------------------------------------------------------

    def set_seats(self, seats: list) -> None:
        with self.lock:
            self.seats = {s.pid: s for s in seats}
            for seat in seats:
                self.windows.setdefault(seat.pid, FaceWindow())
                self.tells.setdefault(seat.pid, PlayerTells())

    def forget(self, pid: int) -> None:
        with self.lock:
            self.seats.pop(pid, None)
            self.windows.pop(pid, None)
            self.tells.pop(pid, None)

    def set_actor(self, pid: Optional[int], now: Optional[float] = None) -> None:
        """Call whenever the player to act changes (None when nobody human is acting)."""
        now = time.monotonic() if now is None else now
        with self.lock:
            if pid != self.actor:
                self.actor = pid
                self.turn_started = now

    def record_decision(self, pid: int, now: Optional[float] = None) -> float:
        """Call when ``pid`` acts; returns their decision time in seconds."""
        now = time.monotonic() if now is None else now
        with self.lock:
            seconds = now - self.turn_started if self.actor == pid else 0.0
            if pid in self.tells and seconds > 0:
                self.tells[pid].decision_time(seconds)
            return seconds

    # ---- inputs ---------------------------------------------------------

    def _on_faces(self, key: str, faces: list) -> None:
        with self.lock:
            if key == DEALER:
                if faces:
                    self.dealer_window.add(faces[0])
                return
            slot = int(key[3:])
            seats = [s for s in self.seats.values() if s.slot == slot]
            for pid, face in assign_faces(faces, seats).items():
                self.windows[pid].add(face)

    def _on_utterance(self, utterance: Utterance) -> None:
        with self.lock:
            self.utterances += 1
            dealer_frames = [
                f
                for f in self.dealer_window.frames
                if utterance.start <= f.t <= utterance.end
            ]
            if (
                dealer_frames
                and self.dealer_window.jaw_variance(utterance.start, utterance.end)
                > DEALER_TALK_JAW_VAR
            ):
                self.discarded_dealer += 1
                return
            pid = self.actor
            if (
                pid is None
                or pid not in self.tells
                or utterance.end < self.turn_started
            ):
                return
            self.tells[pid].voice_sample(utterance.vector())

    def tick(self, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        with self.lock:
            for pid, window in self.windows.items():
                vector = window.vector(now)
                if vector is not None:
                    self.tells[pid].vision_sample(vector, on_turn=pid == self.actor)

    def reads(self, now: Optional[float] = None) -> dict:
        now = time.monotonic() if now is None else now
        with self.lock:
            return {
                pid: tells.read(self.weights, now - self.windows[pid].last_seen() < 2)
                for pid, tells in self.tells.items()
            }

    def read_for(self, pid: int) -> Read:
        return self.reads().get(pid, Read(NEUTRAL, 0.0, NEUTRAL, NEUTRAL, NEUTRAL))
