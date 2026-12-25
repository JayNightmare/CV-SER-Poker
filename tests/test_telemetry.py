import json
import math
import os
from pathlib import Path

import numpy as np
import pytest

from pokertell.telemetry import devices
from pokertell.telemetry.audio import RATE, Segmenter, SerModel, Utterance, prosody
from pokertell.telemetry.face import FaceFrame
from pokertell.telemetry.hub import (
    DEALER,
    Seat,
    TelemetryHub,
    assign_faces,
    default_slots,
)
from pokertell.telemetry.tells import NEUTRAL, PlayerTells


def face(t, x=0.5, blink=0.1, brow=0.1, lip=0.1, yaw=0.0, jaw=0.0):
    return FaceFrame(t, x, blink, brow, lip, 0.0, 0.0, yaw, 0.0, 0.0, jaw)


def fake_node(root, name, idx_name, index, usb):
    dev = root / "devices" / f"usb1/{usb}/{usb}:1.0"
    dev.mkdir(parents=True, exist_ok=True)
    node = root / "class" / idx_name
    node.mkdir(parents=True)
    (node / "name").write_text(name)
    (node / "index").write_text(str(index))
    os.symlink(dev, node / "device")


def test_discover_classifies_and_orders(tmp_path):
    fake_node(tmp_path, "Integrated Camera: Integrated C", "video0", 0, "1-8")
    fake_node(tmp_path, "Integrated Camera: Integrated C", "video1", 1, "1-8")
    fake_node(tmp_path, "Integrated Camera: Integrated I", "video2", 0, "1-8")
    fake_node(tmp_path, "HBV HD CAMERA", "video4", 0, "1-2.3")
    fake_node(tmp_path, "HBV HD CAMERA", "video6", 0, "1-2.1")
    dealer, players = devices.split(devices.discover(tmp_path / "class"))
    assert dealer.node == "/dev/video0"
    assert [p.node for p in players] == ["/dev/video6", "/dev/video4"]


def test_default_slots_spread():
    assert default_slots(6, 4) == [(0, 0), (0, 1), (1, 0), (2, 0), (2, 1), (3, 0)]
    assert default_slots(3, 0) == [(None, 0)] * 3


def test_assign_faces_by_position():
    seats = [Seat(1, 0, 0), Seat(2, 0, 1)]
    only_right = assign_faces([face(0, x=0.8)], seats)
    assert list(only_right) == [2]
    both = assign_faces([face(0, x=0.3), face(0, x=0.7)], seats)
    assert both[1].x == 0.3 and both[2].x == 0.7


def test_baseline_then_stress_raises_score():
    tells = PlayerTells()
    rng = np.random.default_rng(0)
    for _ in range(25):
        tells.vision_sample(
            {
                "blink_rate": 15 + rng.normal(0, 2),
                "brow": 0.1,
                "lip_press": 0.1,
                "head_motion": 1.0,
                "gaze_shift": 0.05,
            },
            on_turn=False,
        )
    calm = tells.read({"vision": 1.0})
    assert calm.score == NEUTRAL and calm.confidence > 0.4
    tells.vision_sample(
        {
            "blink_rate": 40,
            "brow": 0.3,
            "lip_press": 0.35,
            "head_motion": 4.0,
            "gaze_shift": 0.2,
        },
        on_turn=True,
    )
    assert tells.read({"vision": 1.0}).score > 0.85


def test_hub_routes_faces_and_voice():
    hub = TelemetryHub(models_dir="models", enable_audio=False)
    hub.set_seats([Seat(1, 0, 0), Seat(2, 0, 1)])
    for i in range(60):
        hub._on_faces("cam0", [face(i * 0.1, x=0.3), face(i * 0.1, x=0.7)])
    hub.tick(now=6.0)
    assert hub.tells[1].vision.samples == 1 and hub.tells[2].vision.samples == 1

    hub.set_actor(1, now=6.0)
    for n in range(4):
        hub._on_utterance(Utterance(7 + n, 8 + n, 5.0, 1.0, -30.0))
    assert hub.tells[1].voice.samples == 4 and hub.tells[2].voice.samples == 0
    assert hub.record_decision(1, now=10.0) == 4.0


def test_hub_discards_dealer_speech():
    hub = TelemetryHub(models_dir="models", enable_audio=False)
    hub.set_seats([Seat(1, 0, 0)])
    hub.set_actor(1, now=0.0)
    for i in range(20):
        hub._on_faces(DEALER, [face(1 + i * 0.1, jaw=0.6 if i % 2 else 0.0)])
    hub._on_utterance(Utterance(1.0, 3.0, 5.0, 1.0, -30.0))
    assert hub.discarded_dealer == 1 and hub.tells[1].voice.samples == 0


def test_prosody_pitch_and_segmenter():
    t = np.arange(int(0.8 * RATE)) / RATE
    tone = 0.3 * np.sin(2 * math.pi * 200 * t).astype(np.float32)
    f0_mean, f0_std, _ = prosody(tone)
    assert abs(f0_mean - 12 * math.log2(2.0)) < 0.3 and f0_std < 0.3

    seg = Segmenter()
    silence = np.zeros(320, dtype=np.float32) + 1e-4
    signal = np.concatenate([silence] * 25 + [tone] + [silence] * 25)
    out = []
    for i in range(0, len(signal), 320):
        done = seg.feed(signal[i : i + 320], i / RATE)
        if done:
            out.append(done)
    assert len(out) == 1
    start, end, _ = out[0]
    assert 0.45 < start < 0.55 and end - start > 0.7


class FakeSession:
    def __init__(self, logits):
        self.logits = np.array([logits], dtype=np.float32)

    def run(self, _outputs, _feeds):
        return [self.logits]


def fake_ser(logits):
    model = SerModel.__new__(SerModel)
    model.session, model.input = FakeSession(logits), "input_values"
    model.labels = ["neu", "hap", "ang", "sad"]
    model.high = np.array([False, True, True, False])
    return model


def test_ser_arousal_is_unsaturated_log_odds():
    clip = np.zeros(RATE, dtype=np.float32)
    calm = fake_ser([4.0, 0.0, 0.0, 1.0]).arousal(clip)
    lively = fake_ser([0.0, 6.0, 0.0, 0.0]).arousal(clip)
    livelier = fake_ser([0.0, 9.0, 0.0, 0.0]).arousal(clip)
    assert calm < 0 < lively < livelier


def test_ser_rejects_labels_without_both_arousal_classes(tmp_path):
    (tmp_path / "ser.onnx").write_bytes(b"")
    (tmp_path / "ser_labels.json").write_text(json.dumps(["neu", "sad"]))
    assert SerModel.load(tmp_path) is None


MODELS = Path(__file__).resolve().parents[1] / "models"


@pytest.mark.skipif(
    not (MODELS / "ser.onnx").exists(),
    reason="run `python -m scripts.fetch_ser_model` first",
)
def test_installed_ser_model_scores_speech_length_audio():
    model = SerModel.load(MODELS)
    assert model is not None
    t = np.arange(2 * RATE) / RATE
    value = model.arousal((0.2 * np.sin(2 * math.pi * 180 * t)).astype(np.float32))
    assert math.isfinite(value)
