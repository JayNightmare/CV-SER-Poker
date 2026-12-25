# * One thread per camera: grab MJPG frames, run the MediaPipe face landmarker, publish faces

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .face import FaceFrame, face_frame

log = logging.getLogger(__name__)


def make_landmarker(model_path: Path, num_faces: int):
    import mediapipe as mp
    from mediapipe.tasks import python as mpt
    from mediapipe.tasks.python import vision

    options = vision.FaceLandmarkerOptions(
        base_options=mpt.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_faces=num_faces,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
    )
    return mp, vision.FaceLandmarker.create_from_options(options)


class CameraWorker:
    def __init__(
        self,
        slot: str,
        node: str,
        model_path: Path,
        on_faces: Callable[[str, list], None],
        num_faces: int = 2,
        width: int = 640,
        height: int = 480,
        fps: int = 10,
    ):
        self.slot = slot
        self.node = node
        self.model_path = model_path
        self.on_faces = on_faces
        self.num_faces = num_faces
        self.width, self.height, self.fps = width, height, fps
        self.running = False
        self.active = False
        self.error: Optional[str] = None
        self.measured_fps = 0.0
        self.faces_seen = 0
        self._preview: Optional[np.ndarray] = None
        self._boxes: list = []
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        self._thread = threading.Thread(
            target=self._run, name=f"cam-{self.slot}", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self.running = False
        if self._thread is not None:
            self._thread.join(timeout=2)

    def preview(self):
        """Latest BGR frame and face boxes (normalised x0, y0, x1, y1)."""
        with self._lock:
            return self._preview, list(self._boxes)

    def _open(self):
        cap = cv2.VideoCapture(self.node, cv2.CAP_V4L2)
        if not cap.isOpened():
            cap.release()
            return None
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        cap.set(cv2.CAP_PROP_FPS, self.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run(self) -> None:
        try:
            mp, landmarker = make_landmarker(self.model_path, self.num_faces)
        except Exception as exc:  # noqa: BLE001
            self.error = f"Face model failed: {exc}"
            self.running = False
            return
        cap = None
        period = 1.0 / max(1, self.fps)
        last_ts = 0
        failures = 0
        tick, frames = time.monotonic(), 0
        try:
            while self.running:
                if cap is None:
                    cap = self._open()
                    if cap is None:
                        self.active, self.error = False, f"Cannot open {self.node}"
                        time.sleep(2)
                        continue
                started = time.monotonic()
                ok, frame = cap.read()
                if not ok or frame is None:
                    failures += 1
                    if failures >= 10:
                        cap.release()
                        cap, failures = None, 0
                        self.active, self.error = (
                            False,
                            f"{self.node} stopped delivering frames",
                        )
                    time.sleep(0.05)
                    continue
                failures = 0
                self.active, self.error = True, None
                now = time.monotonic()
                ts = max(last_ts + 1, int(now * 1000))
                last_ts = ts
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                result = landmarker.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts
                )
                faces: list[FaceFrame] = []
                boxes = []
                for i, landmarks in enumerate(result.face_landmarks):
                    xs = [p.x for p in landmarks]
                    ys = [p.y for p in landmarks]
                    shapes = (
                        result.face_blendshapes[i] if result.face_blendshapes else {}
                    )
                    matrix = (
                        result.facial_transformation_matrixes[i]
                        if result.facial_transformation_matrixes
                        else None
                    )
                    faces.append(face_frame(now, float(np.mean(xs)), shapes, matrix))
                    boxes.append((min(xs), min(ys), max(xs), max(ys)))
                faces.sort(key=lambda f: f.x)
                self.faces_seen = len(faces)
                with self._lock:
                    self._preview = frame
                    self._boxes = boxes
                self.on_faces(self.slot, faces)
                frames += 1
                if now - tick >= 2:
                    self.measured_fps = frames / (now - tick)
                    tick, frames = now, 0
                spare = period - (time.monotonic() - started)
                if spare > 0:
                    time.sleep(spare)
        finally:
            if cap is not None:
                cap.release()
            landmarker.close()
            self.active = False
