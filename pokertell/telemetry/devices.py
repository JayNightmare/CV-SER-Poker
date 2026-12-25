# * Find UVC cameras through sysfs and split them into the dealer camera and player cameras

import os
import re
from dataclasses import dataclass
from pathlib import Path

SYSFS = Path("/sys/class/video4linux")


@dataclass(frozen=True)
class CameraDevice:
    node: str
    index: int
    name: str
    usb_path: str
    is_dealer: bool

    @property
    def label(self) -> str:
        return f"{self.name} ({self.node}, usb {self.usb_path})"


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _usb_path(device_dir: Path) -> str:
    """Physical USB port path (e.g. ``1-2.3``) of the camera's interface."""
    try:
        real = os.path.realpath(device_dir / "device")
    except OSError:
        return ""
    ports = re.findall(r"/(\d+-[\d.]+)(?=:|/)", real)
    return ports[-1] if ports else ""


def _port_key(usb_path: str) -> tuple:
    return tuple(int(part) for part in re.split(r"[-.]", usb_path) if part.isdigit())


def discover(
    sysfs: Path = SYSFS, dealer_hint: str = "integrated"
) -> list[CameraDevice]:
    """One capture node per physical camera; IR sensors are skipped."""
    found: dict[tuple, CameraDevice] = {}
    if not sysfs.exists():
        return []
    for entry in sorted(sysfs.glob("video*"), key=lambda p: int(p.name[5:] or 0)):
        if _read(entry / "index") not in ("", "0"):
            continue
        name = _read(entry / "name")
        if re.search(r"\b(IR|Integrated I)\b", name):
            continue
        usb = _usb_path(entry)
        key = (usb, name) if usb else (entry.name,)
        if key in found:
            continue
        found[key] = CameraDevice(
            node=f"/dev/{entry.name}",
            index=int(entry.name[5:]),
            name=name or entry.name,
            usb_path=usb,
            is_dealer=dealer_hint.lower() in name.lower(),
        )
    return list(found.values())


def split(devices: list[CameraDevice]) -> tuple:
    """Return ``(dealer_camera_or_None, player_cameras_sorted_by_port)``."""
    dealer = next((d for d in devices if d.is_dealer), None)
    players = sorted(
        (d for d in devices if not d.is_dealer),
        key=lambda d: (_port_key(d.usb_path), d.index),
    )
    return dealer, players
