# * Persisted settings (``config/settings.json``)

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .poker.chips import DEFAULT_CHIPS

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "settings.json"
MODELS_DIR = ROOT / "models"
SESSIONS_DIR = ROOT / "sessions"
FONT_PATH = ROOT / "assets" / "fonts" / "Manrope-Variable.ttf"


@dataclass
class Settings:
    accent: str = "#F59E0B"
    chips: dict = field(
        default_factory=lambda: {str(k): v for k, v in DEFAULT_CHIPS.items()}
    )
    small_blind: int = 5
    big_blind: int = 10
    starting_stack: int = 1000
    ai_name: str = "AI"
    mood: str = "NEUTRAL"
    required_cameras: int = 4
    camera_width: int = 640
    camera_height: int = 480
    camera_fps: int = 10
    weight_vision: float = 0.5
    weight_voice: float = 0.3
    weight_tempo: float = 0.2
    mc_iterations: int = 3000
    mc_seconds: float = 0.6
    audio_enabled: bool = True

    @property
    def chip_values(self) -> list:
        return sorted(int(k) for k in self.chips)

    @property
    def weights(self) -> dict:
        return {
            "vision": self.weight_vision,
            "voice": self.weight_voice,
            "tempo": self.weight_tempo,
        }

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "Settings":
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2) + "\n")
