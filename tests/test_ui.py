"""Tests de l'interface et de l'assistant de calibration.

Ignores automatiquement si Tkinter ou un affichage ne sont pas disponibles.
"""

from __future__ import annotations

import types

import numpy as np
import pytest

tk = pytest.importorskip("tkinter")

from dofus_focus.config import AppConfig, Calibration  # noqa: E402
from dofus_focus.ui import App, CalibrationDialog, _downscale, to_photo  # noqa: E402

from test_engine import OFF_COLOR, ROI, client_image, make_config, play  # noqa: E402


@pytest.fixture
def display():
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover
        pytest.skip(f"pas d'affichage : {exc}")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


@pytest.fixture
def app(world, tmp_path, display, monkeypatch):
    monkeypatch.setenv("DOFUS_FOCUS_CONFIG", str(tmp_path / "config.json"))
    for index in range(3):
        window = world.add(hwnd=100 + index, title="Dofus Retro")
        window.image = client_image(window.client_w, window.client_h, OFF_COLOR)
    config = make_config()
    config.hotkeys_enabled = False  # pas de raccourcis globaux pendant les tests
    application = App(config)
    application.withdraw()
    # Le thread de surveillance est arrete : les tests declenchent les cycles
    # eux-memes, sinon les assertions courent contre lui.
    application.engine.stop()
    application.update()
    yield application
    try:
        application._on_close()
    except tk.TclError:  # pragma: no cover
        pass


def refresh(application) -> None:
    """Force un rafraichissement de l'affichage (sans attendre le timer Tk)."""
    application._tick()
    application.update()


def drag(dialog, x0, y0, x1, y1):
    """Simule un trace a la souris sur l'apercu."""
    dialog._on_press(types.SimpleNamespace(x=x0, y=y0))
    dialog._on_drag(types.SimpleNamespace(x=(x0 + x1) // 2, y=(y0 + y1) // 2))
    dialog._on_release(types.SimpleNamespace(x=x1, y=y1))


# --- Conversion d'images ----------------------------------------------------


def test_to_photo_preserves_dimensions(display):
    image = np.zeros((40, 90, 3), dtype=np.uint8)
    image[:, :] = (10, 200, 30)
    photo = to_photo(image)
    assert (photo.width(), photo.height()) == (90, 40)


def test_to_photo_preserves_colours(display):
    image = np.zeros((4, 4, 3), dtype=np.uint8)
    image[:, :] = (12, 34, 56)
    photo = to_photo(image)
    assert photo.get(1, 1) in ((12, 34, 56), "12 34 56")


def test_downscale_fits_within_bounds():
    small, step = _downscale(np.zeros((1080, 1920, 3), dtype=np.uint8), 880, 520)
    assert small.shape[1] <= 880 and small.shape[0] <= 520
    assert step >= 3


def test_downscale_leaves_small_images_untouched():
    image = np.zeros((100, 200, 3), dtype=np.uint8)
    small, step = _downscale(image, 880, 520)
    assert step == 1 and small.shape == image.shape


# --- Fenetre principale -----------------------------------------------------


def test_window_list_is_populated(app):
    refresh(app)
    rows = app.tree.get_children()
    assert len(rows) == 3
    assert app.tree.set(rows[0], "nom") == "Perso 1"


def test_turn_holder_is_highlighted(app, world):
    play(world, 101)
    app.engine.poll_once()
    refresh(app)
    holder = [row for row in app.tree.get_children() if app.tree.set(row, "etat") == "C'EST SON TOUR"]
    assert len(holder) == 1
    assert "holder" in app.tree.item(holder[0], "tags")


def test_status_line_reports_the_team_size(app):
    refresh(app)
    assert "3 fenetre(s)" in app.status.cget("text")


def test_banner_warns_when_not_calibrated(world, tmp_path, display, monkeypatch):
    monkeypatch.setenv("DOFUS_FOCUS_CONFIG", str(tmp_path / "config.json"))
    world.add(hwnd=100, title="Dofus Retro")
    config = make_config()
    config.calibration = Calibration()
    config.hotkeys_enabled = False
    application = App(config)
    application.withdraw()
    application.engine.stop()
    application._tick()
    application.update()
    try:
        assert "Calibrer" in application.banner.cget("text")
    finally:
        application._on_close()


def test_toggle_updates_the_engine(app):
    app.auto_var.set(False)
    app._on_toggle_auto()
    assert app.engine.config.auto_switch is False
    app._hotkey_toggle()
    assert app.engine.config.auto_switch is True
    assert app.auto_var.get() is True


def test_applying_settings_writes_the_config_file(app, tmp_path):
    app.poll_var.set(0.6)
    app.confirm_var.set(3.0)
    app.pattern_var.set("(?i)retro")
    app._apply_settings()
    assert app.config_data.poll_interval == 0.6
    assert app.config_data.confirm_frames == 3
    saved = AppConfig.load(tmp_path / "config.json")
    assert saved.poll_interval == 0.6
    assert saved.title_pattern == "(?i)retro"


def test_empty_pattern_falls_back_to_the_default(app):
    app.pattern_var.set("   ")
    app._apply_settings()
    assert app.config_data.title_pattern == r"(?i)dofus"


# --- Assistant de calibration -----------------------------------------------


def test_calibration_flow_produces_a_usable_calibration(app, world, tmp_path):
    app._open_calibration()
    dialog = [w for w in app.winfo_children() if isinstance(w, CalibrationDialog)][0]
    try:
        assert app.engine.config.auto_switch is False  # pas de vol de focus pendant l'assistant

        dialog.working = Calibration()  # on repart de zero
        dialog._capture_preview()
        assert dialog._preview is not None
        assert dialog._scale == 1  # client 400x300 : pas de reduction

        drag(dialog, 200, 240, 280, 270)
        assert dialog.working.roi == pytest.approx((0.5, 0.8, 0.2, 0.1))

        play(world, 100)  # le perso selectionne (slot 1) joue
        dialog._sample(True)
        play(world, 0)
        dialog._sample(False)
        assert len(dialog.working.on_samples) == 1
        assert len(dialog.working.off_samples) == 1

        dialog._save()
    finally:
        if dialog.winfo_exists():
            dialog._cancel()

    calibration = app.engine.config.calibration
    assert calibration.is_ready()
    assert AppConfig.load(tmp_path / "config.json").calibration.is_ready()
    assert app.engine.config.auto_switch is True  # etat restaure a la fermeture


def test_calibration_detects_the_turn_after_being_saved(app, world):
    app._open_calibration()
    dialog = [w for w in app.winfo_children() if isinstance(w, CalibrationDialog)][0]
    dialog.working = Calibration()
    dialog._capture_preview()
    drag(dialog, 200, 240, 280, 270)
    play(world, 100)
    dialog._sample(True)
    play(world, 0)
    dialog._sample(False)
    dialog._save()

    play(world, 102)
    app.engine.poll_once()
    assert world.focus_calls == [102]


def test_changing_the_zone_discards_stale_samples(app, world):
    """Les empreintes ne veulent plus rien dire si la zone change."""
    app._open_calibration()
    dialog = [w for w in app.winfo_children() if isinstance(w, CalibrationDialog)][0]
    try:
        dialog._capture_preview()
        drag(dialog, 200, 240, 280, 270)
        play(world, 100)
        dialog._sample(True)
        assert len(dialog.working.on_samples) == 1
        drag(dialog, 10, 10, 90, 40)
        assert dialog.working.on_samples == []
        assert dialog.working.off_samples == []
    finally:
        dialog._cancel()


def test_tiny_selection_is_ignored(app):
    """Un clic sans glisser ne doit ni creer ni ecraser une zone."""
    app._open_calibration()
    dialog = [w for w in app.winfo_children() if isinstance(w, CalibrationDialog)][0]
    try:
        dialog._capture_preview()

        dialog.working = Calibration()
        drag(dialog, 200, 240, 201, 241)
        assert dialog.working.has_roi() is False
        assert "trop petite" in dialog.roi_label.cget("text")

        drag(dialog, 200, 240, 280, 270)
        drag(dialog, 50, 50, 51, 51)  # clic accidentel apres une vraie selection
        assert dialog.working.roi == pytest.approx(ROI)
    finally:
        dialog._cancel()


def test_live_test_reports_the_zone_quality(app, world):
    app._open_calibration()
    dialog = [w for w in app.winfo_children() if isinstance(w, CalibrationDialog)][0]
    try:
        dialog._capture_preview()
        drag(dialog, 200, 240, 280, 270)
        play(world, 100)
        dialog._sample(True)
        play(world, 0)
        dialog._sample(False)
        play(world, 100)
        dialog._live_test()
        text = dialog.verdict.cget("text")
        assert "MON TOUR" in text and "zone fiable" in text
    finally:
        dialog._cancel()


def test_roi_preview_scales_up_a_small_zone(app):
    app._open_calibration()
    dialog = [w for w in app.winfo_children() if isinstance(w, CalibrationDialog)][0]
    try:
        dialog._capture_preview()
        drag(dialog, 200, 240, 280, 270)
        assert dialog._roi_photo is not None
        assert "80 x 30 px" in dialog.roi_label.cget("text")
    finally:
        dialog._cancel()
