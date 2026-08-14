"""Tests de la configuration persistante."""

from __future__ import annotations

import json

import pytest

from dofus_focus.config import DEFAULT_HOTKEYS, AppConfig, Calibration


def test_roundtrip_preserves_everything(tmp_path):
    cfg = AppConfig()
    cfg.poll_interval = 0.5
    cfg.auto_switch = False
    cfg.window_names = {"Dofus Retro#0": "Iop"}
    cfg.disabled_keys = ["Dofus Retro#3"]
    cfg.calibration = Calibration(
        roi=(0.1, 0.2, 0.3, 0.4), on_samples=[[0.1, 0.2]], off_samples=[[0.9, 0.8]]
    )
    path = tmp_path / "config.json"
    cfg.save(path)

    loaded = AppConfig.load(path)
    assert loaded.poll_interval == 0.5
    assert loaded.auto_switch is False
    assert loaded.window_names == {"Dofus Retro#0": "Iop"}
    assert loaded.disabled_keys == ["Dofus Retro#3"]
    assert loaded.calibration.roi == (0.1, 0.2, 0.3, 0.4)
    assert loaded.calibration.on_samples == [[0.1, 0.2]]
    assert loaded.calibration.is_ready() is True


def test_missing_file_gives_defaults(tmp_path):
    cfg = AppConfig.load(tmp_path / "absent.json")
    assert cfg.poll_interval == AppConfig().poll_interval
    assert cfg.calibration.is_ready() is False


def test_corrupt_file_does_not_crash(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{ceci n'est pas du json", encoding="utf-8")
    assert AppConfig.load(path).title_pattern == AppConfig().title_pattern


def test_partial_file_keeps_defaults_for_missing_keys(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval": 0.8}), encoding="utf-8")
    cfg = AppConfig.load(path)
    assert cfg.poll_interval == 0.8
    assert cfg.confirm_frames == AppConfig().confirm_frames
    assert cfg.hotkeys == DEFAULT_HOTKEYS


def test_out_of_range_values_are_clamped(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"poll_interval": 999.0, "confirm_frames": 0, "min_switch_interval": -5}),
        encoding="utf-8",
    )
    cfg = AppConfig.load(path)
    assert cfg.poll_interval == 5.0
    assert cfg.confirm_frames == 1
    assert cfg.min_switch_interval == 0.0


def test_invalid_types_fall_back_to_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"poll_interval": "vite", "confirm_frames": None}), encoding="utf-8")
    cfg = AppConfig.load(path)
    assert cfg.poll_interval == AppConfig().poll_interval
    assert cfg.confirm_frames == AppConfig().confirm_frames


def test_custom_hotkeys_are_merged_over_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"hotkeys": {"toggle_auto": "ctrl+alt+m"}}), encoding="utf-8")
    cfg = AppConfig.load(path)
    assert cfg.hotkeys["toggle_auto"] == "ctrl+alt+m"
    assert cfg.hotkeys["slot_1"] == DEFAULT_HOTKEYS["slot_1"]


def test_save_creates_parent_directory(tmp_path):
    path = tmp_path / "profond" / "config.json"
    AppConfig().save(path)
    assert path.exists()


def test_save_leaves_no_temporary_file(tmp_path):
    path = tmp_path / "config.json"
    AppConfig().save(path)
    assert list(tmp_path.iterdir()) == [path]


def test_calibration_needs_roi_and_on_samples():
    assert Calibration().is_ready() is False
    assert Calibration(roi=(0, 0, 0.2, 0.2)).is_ready() is False
    assert Calibration(roi=(0, 0, 0.2, 0.2), on_samples=[[0.5]]).is_ready() is True


@pytest.mark.parametrize("roi", [(0, 0, 0, 0), (0.1, 0.1, 0.0005, 0.5)])
def test_degenerate_roi_is_rejected(roi):
    assert Calibration(roi=roi).has_roi() is False
