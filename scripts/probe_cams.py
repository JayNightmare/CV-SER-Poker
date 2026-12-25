# * Check every camera: `python -m scripts.probe_cams [--seconds 3]`

"""
Lists the dealer camera and player cameras (in USB port order, which is the slot order the app uses) and measures the real MJPG frame rate of each one.
"""

import argparse
import time

import cv2

from pokertell.telemetry.devices import discover, split


def measure(node: str, width: int, height: int, fps: int, seconds: float) -> str:
    cap = cv2.VideoCapture(node, cv2.CAP_V4L2)
    if not cap.isOpened():
        return "cannot open"
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    frames, start = 0, time.monotonic()
    shape = None
    while time.monotonic() - start < seconds:
        ok, frame = cap.read()
        if ok:
            frames += 1
            shape = frame.shape
    cap.release()
    if not frames:
        return "no frames"
    return f"{shape[1]}x{shape[0]} @ {frames / seconds:.1f} fps"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=3)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fps", type=int, default=10)
    args = parser.parse_args()
    dealer, players = split(discover())
    print(
        "Dealer camera:",
        (
            f"{dealer.label}  {measure(dealer.node, args.width, args.height, args.fps, args.seconds)}"
            if dealer
            else "none"
        ),
    )
    for slot, device in enumerate(players):
        print(
            f"Camera {slot + 1}: {device.label}  "
            f"{measure(device.node, args.width, args.height, args.fps, args.seconds)}"
        )
    print(f"\n{len(players)}/4 player cameras found")
    return 0 if len(players) >= 4 else 1


if __name__ == "__main__":
    raise SystemExit(main())
