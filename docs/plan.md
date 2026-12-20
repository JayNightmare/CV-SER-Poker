# Poker Tell

**Last Updated:** 2026-12-18  
**Event Type:** In-person University Tech Society Texas Hold'em event (first week back)

---

## 1. Concept & Framing

- **Role:** The **AI is the player**, acting through the human dealer as its physical proxy. The dealer does not take suggestions; they **execute the AI's direct commands** using physical chips.
- **Framing:** Positioned as a **Tell & Stress Telemetry HUD** ("bluff/tell meter"), not a literal lie detector, using voice (SER) and vision (CV) cues to estimate confidence or bluff likelihood alongside hand-vs-board equity and pot odds.
- **Display Constraint:** **Dealer laptop screen only.** Players cannot view the screen during play.

---

## 2. Hardware & Environment

- **Compute Host:** ThinkPad T14, Intel Core i7-10510U (4C/8T, 1.80 GHz base / up to 4.90 GHz boost, 15 W TDP, Intel UHD Graphics), running **Linux Mint**.
- **Power & Thermals:** Keep plugged into mains power with balanced/performance profile; cap continuous vision processing at **10–12 FPS** to avoid 15 W thermal throttling.
- **Optional Desktop Fallback:** Home PC with an NVIDIA RTX 3080 (not brought to class unless needed).
- **Cameras:** **4× HBV-W202012HD** USB 2.0 UVC camera modules via a USB hub, **facing the players' faces**. The laptop's integrated camera faces the dealer.
  - Use **MJPG** at **640×480** and **10 FPS** to stay within USB 2.0 bandwidth limits (configurable in Settings).
- **Audio:** The laptop mic, with utterances segmented by a voice-activity detector and attributed to the player who is acting.
- **Network Policy:** Strict campus network constraints, **no TCP listeners or SSH**. Everything runs in-process on the ThinkPad; nothing touches the network.

---

## 3. Visual Design System & Dealer GUI

- **Palette (Monochrome Warm Charcoal & Stone):**
  - Background: `#1C1917`
  - Structural Borders / Dividers: `#44403C`
  - Muted Metadata: `#78716C`
  - Primary Text / Stone Light: `#D6D3D1`
  - Bright Foreground / Ivory: `#FAFAF9`
  - **Customizable Accent:** Configurable in Settings (with presets + custom 6-digit hex).
- **Typography:** `Manrope` (bundled, OFL).
- **Layout Principles:**
  - **Line-art, table-only view** placed directly on the open canvas (no containerized cards for main controls; only the AI command banner and dialogs are boxed).
  - No `//` dividers.
  - No separate player roster sidebar; all player info lives directly on the round table.
  - **Most prominent on-table stats:** Each player's **bet size** and **bluff %** alongside their colored dot.
- **Table & Seating Geometry:**
  - Round line-art table with the **AI/dealer fixed at the bottom (6 o'clock)**.
  - Players appear as **colored dots** reflecting their combined voice + vision + timing read.
  - Players can be **added or removed dynamically** during play. Seats are **spread evenly** around the circle, clockwise from the AI in entry order, so the first player sits to the AI's left.
- **Pre-Game Gate:** Starting chips are entered before play. **Start Game** is enabled only once the required number of player cameras (default **4**, set in Settings) are live; the integrated dealer camera is not counted.
- **Chip Colors & Custom Values:**
  - **5:** White (`#FAFAF9`)
  - **10:** Red (`#DC2626`)
  - **20:** Green (`#16A34A`)
  - **50:** Blue (`#2563EB`)
  - **100:** Black (`#09090B`)
  - Blinds, starting chips, and chip denominations/colors are **customizable in Settings**.

---

## 4. Gameplay Flow & AI Decision Logic

The engine (`pokertell/poker/table.py`) plays standard no-limit Hold'em:
- the button rotates
- blinds are posted, with heads-up rules (the button posts the small blind)
- an all-in for less than a full raise does not reopen betting for players who have already acted
- side pots are built automatically
- odd chips are split in chip units

Phases:
1. `SETUP`: roster, stacks and the camera gate.
2. `HOLE`: blinds are posted automatically. The dealer deals and enters the AI's two cards.
3. `BETTING`: the dealer enters each player's action (F/C/R/A). When the AI is to act, the banner shows a direct command (`FOLD`, `CHECK`, `CALL 30`, `RAISE TO 90`, `ALL IN 640`) plus the physical chip breakdown. Enter executes it. The action buttons override it.
4. `BOARD`: burn, then deal the flop, turn and river; the dealer enters the cards.
5. `SHOWDOWN`: the dealer enters the hands that are shown (blank = muck) and pots are awarded.
6. `HAND_OVER`: results are shown. Press N for the next hand.

Undo (Ctrl+Z) restores the table state before the last change.

**AI decisions** (`pokertell/poker/ai.py`):
- **Equity:** Monte Carlo simulation against modelled opponent ranges, about 3000 runs within 0.6 s on the i7.
  - Preflop range floors depend on what each player did: raise → top ~45%, call → top ~70%, check or limp → any two cards.
  - Postflop, a player who bet or raised must "connect" with the board: an improved made hand, a flush draw, or an open-ended straight draw.
- **Tell reads:** a high stress read, scaled by its confidence, widens that player's assumed range, which raises the AI's equity and its estimate of their fold probability.
- **Decision:** fold when equity is below pot odds plus the mood margin. Bet or raise for value above a threshold set by the number of opponents. Bluffs and semi-bluffs need enough fold equity.
- **Bet sizing:** preflop opens at 3 BB plus 1 BB per limper; postflop bets are a fraction of the pot. Sizes are rounded to the chip unit and become all-in once they reach 70% of the stack.
- **Moods:**
  - `CONSERVATIVE`: never bluffs, needs a bigger margin, and reads count for half.
  - `NEUTRAL`: balanced.
  - `AGGRESSIVE`: bluffs more often, makes pressure raises, and reads count for 1.3×.

---

## 5. Telemetry

- **Cameras** (`telemetry/devices.py`, `camera.py`):
  - Discovery goes through sysfs. There is one capture node per physical camera, and IR sensors are skipped.
  - The camera named "Integrated" is the dealer camera. Player cameras are ordered by USB port, so camera 1–4 keep the same numbers across reboots.
  - Each camera gets a thread that runs MediaPipe FaceLandmarker (CPU, about 8 ms per frame) at MJPG 640×480, 10 fps.
- **Seat mapping:** players are spread over the cameras in seat order (6 players over 4 cameras gives 2/1/2/1). Within one camera, faces are matched to seats left to right. Both can be overridden per player by clicking their seat.
- **Face features** (`face.py`):
  - blink rate over 10 s
  - brow tension
  - lip press
  - head-pose jitter and gaze shift over 3 s
- **Voice** (`audio.py`):
  - 16 kHz mic with an energy VAD that tracks the noise floor.
  - Prosody per utterance: f0 mean and spread in semitones, plus loudness.
  - Utterances are credited to the player who is acting. They are dropped when the dealer camera shows the dealer's jaw moving.
  - **SER:** `python -m scripts.fetch_ser_model` installs `models/ser.onnx` + `models/ser_labels.json` once over HTTPS: `onnx-community/wav2vec2-base-superb-er-ONNX` (wav2vec2-base on IEMOCAP: neu/hap/ang/sad, Apache-2.0), pinned and checksum-verified, then int8-quantized (MatMul only; 116 MB).
    - Feature per utterance: arousal = log-odds of {happy, angry} vs {neutral, sad}, last 6 s only, 2 ONNX threads so the face workers keep the other cores.
    - Measured on the T14: 0.5–1.2 s per 2–4 s utterance, off the UI thread. On 12 CREMA-D clips run through the app's VAD, high-arousal clips averaged +8.2 and low-arousal clips −0.3; every clip landed on the right side. Exact 4-class accuracy is weak across datasets (5/12), so only arousal is used.
    - Without the model, voice uses pitch and loudness only, and the setup page says so.
- **Timing:** each player's decision time compared with their own history.
- **Scoring** (`tells.py`):
  - Every channel keeps a per-player baseline. Face baselines are learned only while it is *not* that player's turn.
  - Score = `sigmoid(2·(mean positive z − 1))`, so a player at their own baseline reads about 12%.
  - The channels are combined with weights (face 0.5, voice 0.3, timing 0.2) and by confidence.
  - A hollow dot means the read is still calibrating. A slash through the dot means the player's face isn't visible.
- **Honesty note:** this measures *arousal relative to the player's own baseline*, not lies. It is a party trick that nudges the AI, not a detector.

---

## 6. Repository Layout

```text
CV-SER-Poker/
├── pokertell/
│   ├── __main__.py      # python -m pokertell [--no-camera-gate] [--no-devices] [--no-log]
│   ├── config.py        # config/settings.json (created on first run)
│   ├── poker/           # cards, evaluator, equity, chips, table engine, ai
│   ├── telemetry/       # devices, camera workers, face, audio, tells, hub
│   └── ui/              # theme, table view, card picker, dialogs, camera panel, main window
├── models/                      # face_landmarker.task; ser.onnx + ser_labels.json via fetch_ser_model
├── assets/fonts/Manrope-Variable.ttf
├── scripts/probe_cams.py        # python -m scripts.probe_cams
├── scripts/fetch_ser_model.py   # python -m scripts.fetch_ser_model (one-time, HTTPS)
├── sessions/                    # one JSONL log per session
└── tests/                       # engine, AI, telemetry, offscreen UI smoke test
```

---

## 7. Open Items

- [ ] Run `python -m scripts.probe_cams` with all 4 HBV cameras on the event USB hub. If fps drops, lower the resolution or fps in Settings.
- [ ] Check face detection and seat mapping from where the cameras are actually mounted (Cameras window).
- [x] Ship a working offline SER model (`scripts/fetch_ser_model.py`).
- [ ] Check SER arousal on real table talk in the event room; acted clips are louder than poker chat.
- [ ] Dry-run a few hands at home with `--no-camera-gate`.
