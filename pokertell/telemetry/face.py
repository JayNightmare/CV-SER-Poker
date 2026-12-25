# * Per-frame facial features from MediaPipe blendshapes, rolled up into 1 Hz windows

import math
from collections import deque
from dataclasses import dataclass

import numpy as np


@dataclass
class FaceFrame:
    t: float
    x: float
    blink: float
    brow: float
    lip_press: float
    gaze_x: float
    gaze_y: float
    yaw: float
    pitch: float
    roll: float
    jaw_open: float


def _get(shapes: dict, *names: str) -> float:
    return sum(shapes.get(n, 0.0) for n in names) / len(names)


def face_frame(t: float, x: float, blendshapes, matrix=None) -> FaceFrame:
    """``blendshapes`` is a MediaPipe category list or a ``{name: score}`` dict."""
    shapes = (
        blendshapes
        if isinstance(blendshapes, dict)
        else {c.category_name: c.score for c in blendshapes}
    )
    yaw = pitch = roll = 0.0
    if matrix is not None:
        m = np.asarray(matrix, dtype=float)[:3, :3]
        yaw = math.degrees(math.atan2(-m[2, 0], math.hypot(m[2, 1], m[2, 2])))
        pitch = math.degrees(math.atan2(m[2, 1], m[2, 2]))
        roll = math.degrees(math.atan2(m[1, 0], m[0, 0]))
    return FaceFrame(
        t=t,
        x=x,
        blink=_get(shapes, "eyeBlinkLeft", "eyeBlinkRight"),
        brow=max(
            _get(shapes, "browDownLeft", "browDownRight"),
            shapes.get("browInnerUp", 0.0),
        ),
        lip_press=max(
            _get(shapes, "mouthPressLeft", "mouthPressRight"),
            shapes.get("mouthRollLower", 0.0),
        ),
        gaze_x=_get(shapes, "eyeLookOutLeft", "eyeLookInRight")
        - _get(shapes, "eyeLookInLeft", "eyeLookOutRight"),
        gaze_y=_get(shapes, "eyeLookUpLeft", "eyeLookUpRight")
        - _get(shapes, "eyeLookDownLeft", "eyeLookDownRight"),
        yaw=yaw,
        pitch=pitch,
        roll=roll,
        jaw_open=shapes.get("jawOpen", 0.0),
    )


VISION_FEATURES = ("blink_rate", "brow", "lip_press", "head_motion", "gaze_shift")


class FaceWindow:
    """Rolling history for one seat; ``vector`` summarises the last few seconds."""

    def __init__(self, seconds: float = 10.0, blink_threshold: float = 0.5):
        self.frames: deque = deque()
        self.seconds = seconds
        self.blink_threshold = blink_threshold

    def add(self, frame: FaceFrame) -> None:
        self.frames.append(frame)
        while self.frames and frame.t - self.frames[0].t > self.seconds:
            self.frames.popleft()

    def last_seen(self) -> float:
        return self.frames[-1].t if self.frames else -math.inf

    def vector(self, now: float, recent: float = 3.0):
        frames = [f for f in self.frames if now - f.t <= self.seconds]
        short = [f for f in frames if now - f.t <= recent]
        if len(short) < 5 or len(frames) < 10:
            return None
        span = max(1.0, frames[-1].t - frames[0].t)
        closed = [f.blink > self.blink_threshold for f in frames]
        blinks = sum(1 for a, b in zip(closed, closed[1:]) if b and not a)
        head = np.array([[f.yaw, f.pitch, f.roll] for f in short])
        gaze = np.array([[f.gaze_x, f.gaze_y] for f in short])
        return {
            "blink_rate": blinks * 60.0 / span,
            "brow": float(np.mean([f.brow for f in short])),
            "lip_press": float(np.mean([f.lip_press for f in short])),
            "head_motion": float(np.linalg.norm(np.std(head, axis=0))),
            "gaze_shift": float(np.linalg.norm(np.std(gaze, axis=0))),
        }

    def jaw_variance(self, start: float, end: float) -> float:
        values = [f.jaw_open for f in self.frames if start <= f.t <= end]
        return float(np.var(values)) if len(values) >= 3 else 0.0
