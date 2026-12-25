# * Per-player baselines and baseline-relative tell scores.

"""
A tell score is how far a player currently sits above their *own* calm baseline, squashed to 0..1. It is a stress/arousal signal, not a lie detector.
"""

import math
from dataclasses import dataclass, field

STD_FLOOR = {
    "blink_rate": 4.0,
    "brow": 0.04,
    "lip_press": 0.04,
    "head_motion": 1.0,
    "gaze_shift": 0.03,
    "f0_mean": 1.0,
    "f0_std": 0.5,
    "energy": 2.0,
    "ser_arousal": 1.0,
    "decision_time": 1.5,
}
NEUTRAL = 0.12  # sigmoid(2 * (0 - 1)): a perfectly baseline player


class Welford:
    def __init__(self):
        self.n = 0
        self.mean = 0.0
        self.m2 = 0.0

    def add(self, value: float) -> None:
        self.n += 1
        delta = value - self.mean
        self.mean += delta / self.n
        self.m2 += delta * (value - self.mean)

    def std(self, floor: float) -> float:
        return max(floor, math.sqrt(self.m2 / (self.n - 1)) if self.n > 1 else 0.0)

    def z(self, value: float, floor: float) -> float:
        return (value - self.mean) / self.std(floor) if self.n else 0.0


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def stress(zs: list) -> float:
    """Average of positive z-scores mapped so baseline ≈ 0.12 and +2σ ≈ 0.88."""
    if not zs:
        return NEUTRAL
    return sigmoid(2 * (sum(max(0.0, z) for z in zs) / len(zs) - 1))


@dataclass
class Channel:
    baseline: dict = field(default_factory=dict)
    score: float = NEUTRAL
    samples: int = 0
    need: int = 20

    def learn(self, vector: dict) -> None:
        for key, value in vector.items():
            self.baseline.setdefault(key, Welford()).add(value)
        self.samples += 1

    def measure(self, vector: dict) -> float:
        zs = [
            self.baseline[k].z(v, STD_FLOOR.get(k, 0.1))
            for k, v in vector.items()
            if k in self.baseline and self.baseline[k].n >= 2
        ]
        self.score = stress(zs)
        return self.score

    @property
    def confidence(self) -> float:
        return min(1.0, self.samples / self.need)


@dataclass
class Read:
    score: float
    confidence: float
    vision: float
    voice: float
    tempo: float
    face_visible: bool = False


class PlayerTells:
    def __init__(self):
        self.vision = Channel(need=20)
        self.voice = Channel(need=3)
        self.tempo = Channel(need=3)

    def vision_sample(self, vector: dict, on_turn: bool) -> None:
        if on_turn:
            self.vision.measure(vector)
        else:
            self.vision.learn(vector)
            if self.vision.score > NEUTRAL:
                self.vision.score = max(NEUTRAL, self.vision.score * 0.9)

    def voice_sample(self, vector: dict) -> None:
        if self.voice.samples >= 2:
            self.voice.measure(vector)
        self.voice.learn(vector)

    def decision_time(self, seconds: float) -> None:
        vector = {"decision_time": seconds}
        if self.tempo.samples >= 2:
            self.tempo.measure(vector)
        self.tempo.learn(vector)

    def read(self, weights: dict, face_visible: bool = False) -> Read:
        parts = [
            (self.vision.score, self.vision.confidence, weights.get("vision", 0.5)),
            (self.voice.score, self.voice.confidence, weights.get("voice", 0.3)),
            (self.tempo.score, self.tempo.confidence, weights.get("tempo", 0.2)),
        ]
        effective = [(s, c * w, w) for s, c, w in parts]
        mass = sum(cw for _, cw, _ in effective)
        total = sum(w for *_, w in effective) or 1.0
        score = sum(s * cw for s, cw, _ in effective) / mass if mass else NEUTRAL
        return Read(
            score=score,
            confidence=mass / total,
            vision=self.vision.score,
            voice=self.voice.score,
            tempo=self.tempo.score,
            face_visible=face_visible,
        )
