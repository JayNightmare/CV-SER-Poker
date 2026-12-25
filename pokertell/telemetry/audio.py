# * Microphone capture, energy VAD, prosody and the ONNX speech-emotion model.
# * Utterances are reported through a callback; the hub decides who was speaking.


import json
import logging
import math
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

log = logging.getLogger(__name__)

RATE = 16000
BLOCK = 320  # 20 ms
HIGH_AROUSAL = {
    "angry",
    "ang",
    "fear",
    "fea",
    "happy",
    "hap",
    "surprise",
    "sur",
    "disgust",
    "dis",
}


@dataclass
class Utterance:
    start: float
    end: float
    f0_mean: float
    f0_std: float
    energy: float
    ser_arousal: Optional[float] = None

    def vector(self) -> dict:
        vec = {"energy": self.energy}
        if not math.isnan(self.f0_mean):
            vec.update(f0_mean=self.f0_mean, f0_std=self.f0_std)
        if self.ser_arousal is not None:
            vec["ser_arousal"] = self.ser_arousal
        return vec


def pitch(
    frame: np.ndarray, rate: int = RATE, fmin: float = 75, fmax: float = 400
) -> float:
    """Autocorrelation f0 in Hz, or nan when the frame is unvoiced."""
    frame = frame - frame.mean()
    if not frame.any():
        return math.nan
    corr = np.correlate(frame, frame, mode="full")[len(frame) - 1 :]
    lo, hi = int(rate / fmax), min(int(rate / fmin), len(corr) - 1)
    if hi <= lo or corr[0] <= 0:
        return math.nan
    lag = lo + int(np.argmax(corr[lo:hi]))
    if corr[lag] / corr[0] < 0.45:
        return math.nan
    return rate / lag


def semitones(hz: np.ndarray) -> np.ndarray:
    return 12 * np.log2(hz / 100.0)


def prosody(samples: np.ndarray, rate: int = RATE) -> tuple:
    """``(f0_mean_st, f0_std_st, energy_db)`` for a mono float waveform."""
    size = int(0.04 * rate)
    f0 = [
        pitch(samples[i : i + size], rate)
        for i in range(0, len(samples) - size, size // 2)
    ]
    voiced = np.array([v for v in f0 if not math.isnan(v)])
    rms = math.sqrt(float(np.mean(samples**2)) + 1e-12)
    energy = 20 * math.log10(rms + 1e-9)
    if len(voiced) < 3:
        return math.nan, math.nan, energy
    st = semitones(voiced)
    return float(st.mean()), float(st.std()), energy


def _logsumexp(values: np.ndarray) -> float:
    peak = float(values.max())
    return peak + math.log(float(np.exp(values - peak).sum()))


class SerModel:
    """ONNX classifier: float32 waveform ``[1, N]`` at 16 kHz in, logits out.

    Installed by ``python -m scripts.fetch_ser_model``.
    """

    MAX_SECONDS = 6.0

    def __init__(self, model_path: Path, labels_path: Path, threads: int = 2):
        import onnxruntime as ort

        options = ort.SessionOptions()
        # Leave the remaining cores to the camera/face workers.
        options.intra_op_num_threads = threads
        self.session = ort.InferenceSession(
            str(model_path), options, providers=["CPUExecutionProvider"]
        )
        self.input = self.session.get_inputs()[0].name
        self.labels = [str(x).lower() for x in json.loads(labels_path.read_text())]
        self.high = np.array([label in HIGH_AROUSAL for label in self.labels])
        if self.high.all() or not self.high.any():
            raise ValueError(
                f"labels need both high- and low-arousal classes: {self.labels}"
            )

    def arousal(self, samples: np.ndarray) -> float:
        """Log-odds of high- vs low-arousal emotions.

        Log-odds instead of a probability: the model saturates near 1.0 on most lively
        speech, which would leave nothing for the per-player baseline to compare.
        """
        samples = samples[-int(self.MAX_SECONDS * RATE) :].astype(np.float32)
        logits = self.session.run(None, {self.input: samples[None, :]})[0][0]
        value = _logsumexp(logits[self.high]) - _logsumexp(logits[~self.high])
        return float(np.clip(value, -15.0, 15.0))

    @classmethod
    def load(cls, models_dir: Path) -> Optional["SerModel"]:
        model, labels = models_dir / "ser.onnx", models_dir / "ser_labels.json"
        if not (model.exists() and labels.exists()):
            log.warning(
                "SER model missing; run `python -m scripts.fetch_ser_model`. "
                "Voice reads use pitch and loudness only."
            )
            return None
        try:
            return cls(model, labels)
        except (
            Exception
        ) as exc:  # noqa: BLE001 - a bad model file must not stop the app
            log.warning("SER model not loaded: %s", exc)
            return None


class Segmenter:
    """Energy VAD with an adaptive noise floor; yields complete utterances."""

    def __init__(
        self,
        margin_db: float = 10.0,
        hangover: float = 0.35,
        min_length: float = 0.4,
        max_length: float = 8.0,
    ):
        self.margin_db = margin_db
        self.hangover = hangover
        self.min_length = min_length
        self.max_length = max_length
        self.noise_db = -60.0
        self.buffer: list = []
        self.start: Optional[float] = None
        self.silence = 0.0

    def feed(self, block: np.ndarray, t: float) -> Optional[tuple]:
        duration = len(block) / RATE
        level = 20 * math.log10(math.sqrt(float(np.mean(block**2))) + 1e-9)
        speaking = level > self.noise_db + self.margin_db
        if not speaking:
            self.noise_db += (level - self.noise_db) * (
                0.05 if level > self.noise_db else 0.2
            )
        if self.start is None:
            if speaking:
                self.start, self.buffer, self.silence = t, [block], 0.0
            return None
        self.buffer.append(block)
        self.silence = 0.0 if speaking else self.silence + duration
        length = t + duration - self.start
        if self.silence >= self.hangover or length >= self.max_length:
            samples, start = np.concatenate(self.buffer), self.start
            self.start, self.buffer = None, []
            if length - self.silence >= self.min_length:
                return start, t + duration, samples
        return None


class AudioMonitor:
    def __init__(
        self, on_utterance: Callable[[Utterance], None], models_dir: Path, device=None
    ):
        self.on_utterance = on_utterance
        self.models_dir = models_dir
        self.device = device
        self.queue: queue.Queue = queue.Queue(maxsize=500)
        self.stream = None
        self.thread: Optional[threading.Thread] = None
        self.running = False
        self.error: Optional[str] = None
        self.level_db = -90.0
        self.ser: Optional[SerModel] = None

    @property
    def active(self) -> bool:
        return self.running and self.error is None

    def start(self) -> None:
        if self.running:
            return
        try:
            import sounddevice as sd

            self.ser = SerModel.load(self.models_dir)
            self.stream = sd.InputStream(
                samplerate=RATE,
                channels=1,
                dtype="float32",
                blocksize=BLOCK,
                device=self.device,
                callback=self._callback,
            )
            self.stream.start()
        except (
            Exception
        ) as exc:  # noqa: BLE001 - surface any audio backend failure in the UI
            self.error = str(exc)
            log.warning("Microphone unavailable: %s", exc)
            return
        self.running = True
        self.error = None
        self.thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None

    def _callback(self, data, frames, info, status) -> None:
        try:
            self.queue.put_nowait((time.monotonic() - frames / RATE, data[:, 0].copy()))
        except queue.Full:
            pass

    def _run(self) -> None:
        segmenter = Segmenter()
        while self.running:
            try:
                t, block = self.queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self.level_db = 20 * math.log10(math.sqrt(float(np.mean(block**2))) + 1e-9)
            done = segmenter.feed(block, t)
            if done:
                start, end, samples = done
                f0_mean, f0_std, energy = prosody(samples)
                arousal = None
                if self.ser is not None:
                    try:
                        arousal = self.ser.arousal(samples)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("SER inference failed, disabling: %s", exc)
                        self.ser = None
                self.on_utterance(
                    Utterance(start, end, f0_mean, f0_std, energy, arousal)
                )
