# * `python -m pokertell` launches the dealer console

import argparse
import logging
import os
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="pokertell", description="CV + SER poker tell HUD"
    )
    parser.add_argument(
        "--no-camera-gate",
        action="store_true",
        help="allow Start game without the required player cameras (home testing)",
    )
    parser.add_argument(
        "--no-devices",
        action="store_true",
        help="do not open cameras or the microphone",
    )
    parser.add_argument(
        "--no-log", action="store_true", help="do not write sessions/*.jsonl"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    os.environ.setdefault("GLOG_minloglevel", "2")

    import cv2  # noqa: F401 - must import before Qt so its plugin path can be undone

    # opencv-contrib ships its own Qt plugins and points Qt at them, which breaks PySide6.
    os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
    os.environ.pop("QT_QPA_FONTDIR", None)

    from PySide6.QtWidgets import QApplication

    from .config import FONT_PATH, MODELS_DIR, Settings
    from .telemetry.hub import TelemetryHub
    from .ui import theme
    from .ui.main_window import MainWindow, SessionLog

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Poker Tell")
    theme.load_font(FONT_PATH)
    settings = Settings.load()
    settings.save()
    hub = TelemetryHub(
        MODELS_DIR,
        settings.weights,
        settings.camera_width,
        settings.camera_height,
        settings.camera_fps,
        enable_audio=settings.audio_enabled and not args.no_devices,
    )
    if not args.no_devices:
        hub.scan()
    log = None if args.no_log else SessionLog()
    window = MainWindow(
        settings,
        hub,
        camera_gate=not args.no_camera_gate,
        log=log,
        devices=not args.no_devices,
    )
    if not args.no_devices:
        window.sync_seats()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
