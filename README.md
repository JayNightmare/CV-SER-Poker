# Poker Tell — CV-SER Poker

An AI plays Texas Hold'em through a human dealer. The cameras watch players' faces and the mic listens to them, and each player's stress relative to their own baseline nudges the AI's reads. Everything runs offline on the dealer's laptop; only the dealer sees the screen.

See [docs/plan.md](docs/plan.md) for the design.

## Setup (Linux Mint)

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m scripts.fetch_ser_model   # one-time, needs HTTPS; do it before the event
```

`fetch_ser_model` downloads the speech-emotion model (wav2vec2-base fine-tuned on IEMOCAP, Apache-2.0, pinned revision and SHA-256 checked), quantizes it to int8 (116 MB) and installs `models/ser.onnx` + `models/ser_labels.json`. After that, everything runs offline. The setup page shows **mic + SER live** when it is loaded; without it, voice reads fall back to pitch and loudness only.

Install only `opencv-contrib-python`; MediaPipe needs it. If `opencv-python` is also installed, the two overwrite each other's `cv2`, so uninstall both and reinstall only `opencv-contrib-python`.

Runtime assets that are already in the repo:
- `models/face_landmarker.task` (MediaPipe)
- `assets/fonts/Manrope-Variable.ttf` (OFL)

## Run

```bash
.venv/bin/python -m scripts.probe_cams           # list cameras and measure each one's fps
.venv/bin/python -m pokertell                    # the dealer console
.venv/bin/python -m pokertell --no-camera-gate   # home testing without the 4 cameras
.venv/bin/python -m pokertell --no-devices       # UI only: no cameras, no mic
```

1. **Setup page:** add players in seat order, clockwise from the AI, and set the starting chips. Check that each camera preview shows its players' faces. **Start game** is enabled once 4 player cameras are live; the number required is set in Settings.
2. **Each hand:**
   1. Press **N**. Blinds are posted automatically.
   2. Deal, then enter the AI's two cards.
   3. Enter each player's action: **F** fold, **C** check/call, **R** bet/raise to the amount in the box, **A** all in.
   4. When the AI is to act, the boxed banner shows its command and the chips to push. Press **Enter** to confirm, or use the buttons to override.
   5. Enter the flop, turn and river when prompted, then the shown hands at showdown.
3. **Changing the table:** click any seat to rename it, change stacks between hands, assign a camera and position, move the seat, or remove the player. **Add player** works at any time; new players join on the next hand. **Ctrl+Z** undoes the last change.

Each session is logged to `sessions/YYYYMMDD-HHMMSS.jsonl`: actions, reads, AI commands, and results.

## Tests

```bash
.venv/bin/python -m pytest -q
```
