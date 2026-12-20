"""Offscreen smoke test: build the window and play a full hand through the UI layer."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
cv2 = pytest.importorskip("cv2")
os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)
os.environ.pop("QT_QPA_FONTDIR", None)
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from pokertell.config import FONT_PATH, MODELS_DIR, Settings  # noqa: E402
from pokertell.poker.cards import parse_cards  # noqa: E402
from pokertell.poker.table import Act, Phase  # noqa: E402
from pokertell.telemetry.hub import TelemetryHub  # noqa: E402
from pokertell.ui import theme  # noqa: E402
from pokertell.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    instance = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    theme.load_font(FONT_PATH)
    return instance


def test_full_hand(app, monkeypatch):
    monkeypatch.setattr(Settings, "save", lambda self, path=None: None)
    settings = Settings(mc_iterations=400, mc_seconds=0.2)
    hub = TelemetryHub(MODELS_DIR, enable_audio=False)
    window = MainWindow(settings, hub, camera_gate=False, devices=False)
    window.resize(1280, 800)
    window.show()
    for name in ("Ana", "Ben", "Cat"):
        window.new_name.setText(name)
        window._setup_add()
    assert window.start_button.isEnabled()
    assert [p.camera_slot for p in window.table.players[1:]] == [0, 1, 2]
    window.start_game()
    assert window.pages.currentWidget() is window.game_page

    window.next_hand()
    t = window.table
    assert t.phase == Phase.HOLE
    window.apply_hole(parse_cards("As Ah"))
    assert t.phase == Phase.BETTING and t.to_act == 3
    window.human_act(Act.CALL)
    window._think()
    assert t.to_act == 0 and window.decision is not None
    assert window.banner_title.text() == window.decision.label
    window.execute_ai()
    while t.phase == Phase.BETTING and t.to_act != 0:
        window.human_act(Act.CALL)
    if t.phase == Phase.BETTING:
        window._think()
        window.execute_ai()

    boards = iter([parse_cards("2c 7d 9h"), parse_cards("Jc"), parse_cards("3s")])
    for _ in range(30):
        if t.phase == Phase.BOARD:
            window.apply_board(next(boards))
        elif t.phase == Phase.BETTING:
            if t.to_act == 0:
                window._think()
                window.execute_ai()
            else:
                window.human_act(Act.CALL)
        else:
            break
    if t.phase == Phase.SHOWDOWN:
        shown = {p.pid: None for p in t.showdown_contenders() if not p.is_ai}
        window.apply_showdown(shown)
    assert t.phase == Phase.HAND_OVER
    assert sum(p.stack for p in t.players) == 4 * settings.starting_stack
    window.grab()  # forces a paint of the table view

    window.undo()
    assert window.table.phase != Phase.HAND_OVER
    window.close()
