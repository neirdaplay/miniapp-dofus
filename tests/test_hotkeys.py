"""Tests de l'analyse des raccourcis clavier."""

from __future__ import annotations

import pytest

from dofus_focus.hotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    HotkeyError,
    parse_hotkey,
)
from dofus_focus.config import DEFAULT_HOTKEYS


def test_parses_modifiers_and_key():
    mods, key = parse_hotkey("ctrl+alt+1")
    assert mods & MOD_CONTROL and mods & MOD_ALT
    assert key == ord("1")


def test_repeat_is_disabled_by_default():
    """Sans MOD_NOREPEAT, garder la touche enfoncee declencherait en rafale."""
    mods, _key = parse_hotkey("ctrl+alt+p")
    assert mods & MOD_NOREPEAT


def test_named_keys_are_supported():
    assert parse_hotkey("ctrl+alt+right")[1] == 0x27
    assert parse_hotkey("f5")[1] == 0x74
    assert parse_hotkey("pause")[1] == 0x13


def test_is_case_and_space_insensitive():
    assert parse_hotkey(" Ctrl + Shift + A ") == (MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("A"))


@pytest.mark.parametrize("spec", ["", "ctrl+alt", "ctrl+alt+inconnue", "a+b"])
def test_invalid_specs_are_rejected(spec):
    with pytest.raises(HotkeyError):
        parse_hotkey(spec)


def test_every_default_hotkey_is_valid():
    for name, spec in DEFAULT_HOTKEYS.items():
        mods, key = parse_hotkey(spec)
        assert key > 0, name
        assert mods & MOD_CONTROL and mods & MOD_ALT, name


def test_default_hotkeys_are_all_distinct():
    parsed = [parse_hotkey(spec) for spec in DEFAULT_HOTKEYS.values()]
    assert len(set(parsed)) == len(parsed)
