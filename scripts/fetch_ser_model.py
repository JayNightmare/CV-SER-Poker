# * One-time download of the speech-emotion model, quantized to int8 for CPU

"""
Source: onnx-community/wav2vec2-base-superb-er-ONNX (Apache-2.0), an ONNX export of superb/wav2vec2-base-superb-er (wav2vec2-base fine-tuned on IEMOCAP: neu/hap/ang/sad). Run it at home or anywhere with HTTPS; the event itself needs no network.
"""

import argparse
import hashlib
import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np

REPO = "onnx-community/wav2vec2-base-superb-er-ONNX"
REVISION = "e2191e9e8b692c19c7d96e2a1d789ab1df5b7259"
MODEL_SHA256 = "158cff05806c3e99a949414da4fa199051534dc1ef0fcaf361d6244571f54f7d"
BASE = f"https://huggingface.co/{REPO}/resolve/{REVISION}"


def download(url: str, dest: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as response, dest.open("wb") as out:
        total = int(response.headers.get("Content-Length", 0))
        done = 0
        while chunk := response.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {done >> 20}/{total >> 20} MB", end="", flush=True)
    print()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-dir", type=Path, default=Path("models"))
    parser.add_argument(
        "--fp32",
        action="store_true",
        help="keep the full-precision model (378 MB, ~25%% slower)",
    )
    args = parser.parse_args()
    args.models_dir.mkdir(parents=True, exist_ok=True)
    target = args.models_dir / "ser.onnx"

    with urllib.request.urlopen(f"{BASE}/config.json", timeout=60) as response:
        config = json.load(response)
    id2label = config["id2label"]
    labels = [id2label[str(i)] for i in range(len(id2label))]

    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "model.onnx"
        print(f"Downloading {REPO}@{REVISION[:7]} (378 MB)")
        download(f"{BASE}/onnx/model.onnx", raw)
        if sha256(raw) != MODEL_SHA256:
            print("Checksum mismatch; refusing to install", file=sys.stderr)
            return 1
        if args.fp32:
            raw.replace(target)
        else:
            from onnxruntime.quantization import QuantType, quantize_dynamic

            print("Quantizing to int8")
            # The weight-normed positional conv cannot be quantized dynamically.
            quantize_dynamic(
                raw,
                target,
                weight_type=QuantType.QInt8,
                op_types_to_quantize=["MatMul"],
            )
    (args.models_dir / "ser_labels.json").write_text(json.dumps(labels) + "\n")

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pokertell.telemetry.audio import RATE, SerModel

    model = SerModel.load(args.models_dir)
    if model is None:
        print("Installed model failed to load", file=sys.stderr)
        return 1
    clip = (0.05 * np.random.default_rng(0).standard_normal(3 * RATE)).astype(
        np.float32
    )
    start = time.perf_counter()
    value = model.arousal(clip)
    elapsed = (time.perf_counter() - start) * 1000
    print(
        f"Installed {target} ({target.stat().st_size >> 20} MB), labels {labels}; "
        f"3 s clip -> arousal {value:+.2f} in {elapsed:.0f} ms"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
