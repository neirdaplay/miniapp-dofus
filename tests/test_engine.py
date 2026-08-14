"""Tests du moteur, contre un Win32 simule (voir conftest.py)."""

from __future__ import annotations

import numpy as np
import pytest

from dofus_focus.config import AppConfig, Calibration
from dofus_focus.detector import signature
from dofus_focus.engine import FocusEngine

# La zone surveillee : en bas au centre, comme un bouton "Passer le tour".
ROI = (0.5, 0.8, 0.2, 0.1)
ON_COLOR = (240, 200, 60)   # bouton allume
OFF_COLOR = (60, 60, 60)    # bouton eteint


def client_image(width, height, roi_color, background=(20, 40, 60)):
    """Image de client Dofus simulee : un fond, et la zone du bouton coloree."""
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:, :] = background
    x, y = int(ROI[0] * width), int(ROI[1] * height)
    w, h = int(ROI[2] * width), int(ROI[3] * height)
    image[y : y + h, x : x + w] = roi_color
    # Un peu de texture ailleurs pour que la capture ne soit pas jugee "noire".
    image[0:5, 0:5] = (255, 255, 255)
    return image


def make_config(**kwargs) -> AppConfig:
    cal = Calibration(roi=ROI, threshold=0.14, margin=0.75)
    patch = np.zeros((30, 80, 3), dtype=np.uint8)
    patch[:, :] = ON_COLOR
    cal.on_samples = [[float(v) for v in signature(patch, cal.grid)]]
    patch[:, :] = OFF_COLOR
    cal.off_samples = [[float(v) for v in signature(patch, cal.grid)]]
    config = AppConfig(calibration=cal, confirm_frames=1, release_frames=1,
                       min_switch_interval=0.0, **kwargs)
    return config


@pytest.fixture
def setup(world):
    """Trois clients Dofus, aucun ne joue."""
    def build(count=3, config=None):
        for index in range(count):
            window = world.add(hwnd=100 + index, title="Dofus Retro")
            window.image = client_image(window.client_w, window.client_h, OFF_COLOR)
        engine = FocusEngine(config or make_config())
        engine.discover()
        return engine

    return build


def play(world, hwnd):
    """Fait passer un client en etat "c'est mon tour"."""
    for window in world.windows:
        color = ON_COLOR if window.hwnd == hwnd else OFF_COLOR
        window.image = client_image(window.client_w, window.client_h, color)


# --- Decouverte -------------------------------------------------------------


def test_discover_lists_matching_windows_in_stable_order(world, setup):
    engine = setup()
    windows = engine.windows()
    assert [w.slot for w in windows] == [1, 2, 3]
    assert [w.hwnd for w in windows] == [100, 101, 102]
    assert len(set(w.key for w in windows)) == 3


def test_discover_ignores_non_dofus_windows(world, setup):
    engine = setup()
    world.add(hwnd=500, title="Bloc-notes")
    engine.discover()
    assert all("Dofus" in w.title for w in engine.windows())
    assert len(engine.windows()) == 3


def test_saved_names_and_exclusions_are_reapplied(world, setup):
    config = make_config()
    config.window_names = {"Dofus Retro#0": "Iop", "Dofus Retro#2": "Eni"}
    config.disabled_keys = ["Dofus Retro#1"]
    engine = setup(config=config)
    windows = {w.slot: w for w in engine.windows()}
    assert windows[1].display_name() == "Iop"
    assert windows[3].display_name() == "Eni"
    assert windows[2].enabled is False
    assert windows[2].display_name() == "Perso 2"  # nom par defaut


def test_closed_windows_disappear_and_release_their_grabber(world, setup):
    engine = setup()
    engine.poll_once()
    world.by_hwnd(101).closed = True
    engine.discover()
    engine.poll_once()  # les captureurs condamnes sont liberes ici
    assert [w.hwnd for w in engine.windows()] == [100, 102]
    assert 101 in world.closed_grabbers


# --- Detection --------------------------------------------------------------


def test_no_detection_when_nobody_plays(world, setup):
    engine = setup()
    engine.poll_once()
    assert engine.snapshot().holder_key is None
    assert world.focus_calls == []


def test_engine_switches_to_the_character_whose_turn_it_is(world, setup):
    engine = setup()
    play(world, 101)
    engine.poll_once()
    assert world.focus_calls == [101]
    assert world.foreground == 101


def test_engine_does_not_switch_again_during_the_same_turn(world, setup):
    engine = setup()
    play(world, 101)
    engine.poll_once()
    engine.poll_once()
    engine.poll_once()
    assert world.focus_calls == [101]


def test_engine_follows_the_turn_order(world, setup):
    engine = setup()
    for hwnd in (100, 101, 102, 100):
        play(world, hwnd)
        engine.poll_once()
    assert world.focus_calls == [100, 101, 102, 100]


def test_switch_is_skipped_when_the_window_is_already_in_front(world, setup):
    engine = setup()
    world.foreground = 101
    play(world, 101)
    engine.poll_once()
    assert world.focus_calls == []
    assert engine.snapshot().holder_key is not None


def test_a_turn_ending_alone_does_not_trigger_a_switch(world, setup):
    """Fin de tour sans successeur detecte : on reste ou on est."""
    engine = setup()
    play(world, 101)
    engine.poll_once()
    play(world, 0)  # plus personne ne joue
    engine.poll_once()
    assert world.focus_calls == [101]


def test_manual_focus_is_not_undone_mid_turn(world, setup):
    engine = setup()
    play(world, 101)
    engine.poll_once()
    engine.focus_slot(3)  # l'utilisateur reprend la main
    engine.poll_once()
    engine.poll_once()
    assert world.focus_calls == [101, 102]
    assert world.foreground == 102


# --- Pause et exclusions ----------------------------------------------------


def test_paused_engine_never_switches(world, setup):
    engine = setup()
    engine.set_auto(False)
    play(world, 101)
    engine.poll_once()
    assert world.focus_calls == []


def test_resuming_does_not_jump_to_an_ongoing_turn(world, setup):
    engine = setup()
    engine.set_auto(False)
    play(world, 101)
    engine.poll_once()
    engine.set_auto(True)
    engine.poll_once()
    assert world.focus_calls == []
    play(world, 102)
    engine.poll_once()
    assert world.focus_calls == [102]


def test_disabled_windows_are_never_focused(world, setup):
    engine = setup()
    key = engine.windows()[1].key
    engine.set_window_enabled(key, False)
    play(world, 101)
    engine.poll_once()
    assert world.focus_calls == []


def test_uncalibrated_engine_reports_and_does_nothing(world, setup):
    config = make_config()
    config.calibration = Calibration()
    engine = setup(config=config)
    play(world, 101)
    engine.poll_once()
    assert world.focus_calls == []
    assert all(w.status == "non calibre" for w in engine.snapshot().windows)


# --- Cas degrades -----------------------------------------------------------


def test_minimized_window_is_reported_and_skipped(world, setup):
    engine = setup()
    world.by_hwnd(101).minimized = True
    play(world, 101)
    engine.poll_once()
    states = {w.hwnd: w.status for w in engine.snapshot().windows}
    assert states[101] == "minimisee"
    assert world.focus_calls == []


def test_black_capture_is_reported_as_such(world, setup):
    """Symptome classique d'un PrintWindow refuse par le client."""
    engine = setup()
    world.by_hwnd(101).capturable = False
    engine.poll_once()
    states = {w.hwnd: w.status for w in engine.snapshot().windows}
    assert states[101] == "capture noire"
    assert states[100] == "ok"


def test_failed_focus_is_logged_and_retried_next_turn(world, setup):
    engine = setup()
    world.focus_succeeds = False
    play(world, 101)
    engine.poll_once()
    assert world.focus_calls == [101]
    assert any("Impossible" in message for _ts, message in engine.snapshot().log)


def test_confirm_frames_delay_the_switch(world, setup):
    config = make_config()
    config.confirm_frames = 3
    engine = setup(config=config)
    play(world, 101)
    engine.poll_once()
    engine.poll_once()
    assert world.focus_calls == []
    engine.poll_once()
    assert world.focus_calls == [101]


def test_min_switch_interval_is_respected(world, setup):
    config = make_config()
    config.min_switch_interval = 60.0
    engine = setup(config=config)
    play(world, 100)
    engine.poll_once()
    play(world, 101)
    engine.poll_once()
    assert world.focus_calls == [100]


# --- Geometrie --------------------------------------------------------------


def test_roi_pixels_accounts_for_the_window_frame(world, setup):
    """La ROI est relative a la zone client, pas au cadre de la fenetre."""
    from dofus_focus import winapi

    window = world.add(hwnd=900, title="Dofus Retro", border=8, origin=(100, 50))
    geom = winapi.get_geometry(window.hwnd)
    engine = setup()

    x, y, w, h = engine.roi_pixels(geom, ROI, in_screen_coords=False)
    assert (x, y, w, h) == (8 + 200, 8 + 240, 80, 30)

    x, y, w, h = engine.roi_pixels(geom, ROI, in_screen_coords=True)
    assert (x, y, w, h) == (108 + 200, 58 + 240, 80, 30)


def test_detection_works_through_the_screen_path(world, setup):
    """La fenetre au premier plan est lue via l'ecran, pas via PrintWindow."""
    engine = setup()
    window = world.by_hwnd(101)
    window.border = 8
    window.origin = (300, 120)
    window.capturable = False  # force le passage par la capture d'ecran
    world.foreground = 101
    play(world, 101)
    engine.poll_once()
    states = {w.hwnd: w.status for w in engine.snapshot().windows}
    assert states[101] == "ok (ecran)"
    assert engine.snapshot().holder_key is not None


def test_a_window_on_a_left_hand_monitor_falls_back_to_printwindow(world, setup):
    """Coordonnees negatives : le DC d'ecran ne les couvre pas."""
    engine = setup()
    window = world.by_hwnd(101)
    window.origin = (-1920, 0)
    world.foreground = 101
    play(world, 101)
    engine.poll_once()
    states = {w.hwnd: w.status for w in engine.snapshot().windows}
    assert states[101] == "ok"  # et non "ok (ecran)"
    assert engine.snapshot().holder_key is not None


def test_windows_of_different_resolutions_share_one_calibration(world, setup):
    engine = setup()
    big = world.by_hwnd(102)
    big.client_w, big.client_h = 1600, 900
    play(world, 102)
    engine.poll_once()
    assert world.focus_calls == [102]


# --- Bascule manuelle -------------------------------------------------------


def test_focus_slot_targets_the_right_window(world, setup):
    engine = setup()
    assert engine.focus_slot(2) is True
    assert world.focus_calls == [101]


def test_focus_slot_ignores_unknown_slots(world, setup):
    engine = setup()
    assert engine.focus_slot(9) is False
    assert world.focus_calls == []


def test_focus_relative_cycles_through_the_team(world, setup):
    engine = setup()
    world.foreground = 100
    engine.focus_relative(1)
    assert world.focus_calls[-1] == 101
    engine.focus_relative(1)
    assert world.focus_calls[-1] == 102
    engine.focus_relative(1)
    assert world.focus_calls[-1] == 100  # boucle
    engine.focus_relative(-1)
    assert world.focus_calls[-1] == 102


def test_focus_relative_starts_from_the_first_window_when_outside(world, setup):
    engine = setup()
    world.foreground = 999  # une autre application a le focus
    engine.focus_relative(1)
    assert world.focus_calls == [100]


def test_rename_is_stored_in_the_config(world, setup):
    engine = setup()
    key = engine.windows()[0].key
    engine.rename_window(key, "Sacri")
    assert engine.config.window_names[key] == "Sacri"
    assert engine.windows()[0].display_name() == "Sacri"
    engine.rename_window(key, "")
    assert key not in engine.config.window_names
