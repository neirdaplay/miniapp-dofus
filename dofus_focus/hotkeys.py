"""Raccourcis clavier globaux (RegisterHotKey + boucle de messages dediee)."""

from __future__ import annotations

import ctypes
import threading
from ctypes import byref, wintypes
from typing import Callable, Dict, List, Optional, Tuple

from .winapi import kernel32, user32

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
}

_NAMED_KEYS = {
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "escape": 0x1B,
    "esc": 0x1B,
    "pause": 0x13,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "numlock": 0x90,
    "multiply": 0x6A,
    "add": 0x6B,
    "subtract": 0x6D,
    "divide": 0x6F,
}
for _i in range(1, 25):
    _NAMED_KEYS[f"f{_i}"] = 0x70 + _i - 1
for _i in range(10):
    _NAMED_KEYS[f"num{_i}"] = 0x60 + _i

user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL


class HotkeyError(ValueError):
    pass


def parse_hotkey(spec: str) -> Tuple[int, int]:
    """'ctrl+alt+1' -> (modificateurs, code de touche virtuel)."""
    parts = [p.strip().lower() for p in str(spec).split("+") if p.strip()]
    if not parts:
        raise HotkeyError("raccourci vide")
    mods = 0
    key: Optional[int] = None
    for part in parts:
        if part in _MODIFIERS:
            mods |= _MODIFIERS[part]
            continue
        if key is not None:
            raise HotkeyError(f"raccourci invalide : {spec}")
        if part in _NAMED_KEYS:
            key = _NAMED_KEYS[part]
        elif len(part) == 1 and (part.isalnum()):
            key = ord(part.upper())
        else:
            raise HotkeyError(f"touche inconnue : {part}")
    if key is None:
        raise HotkeyError(f"aucune touche dans : {spec}")
    return mods | MOD_NOREPEAT, key


class HotkeyManager:
    """Enregistre les raccourcis dans un thread dedie (impose par RegisterHotKey)."""

    def __init__(self):
        self._bindings: Dict[str, Tuple[str, Callable[[], None]]] = {}
        self._thread: Optional[threading.Thread] = None
        self._tid = 0
        self._ready = threading.Event()
        self.failures: List[str] = []

    def bind(self, name: str, spec: str, callback: Callable[[], None]) -> None:
        self._bindings[name] = (spec, callback)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._ready.clear()
        self.failures = []
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        self._tid = 0

    def _run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        registered: Dict[int, Callable[[], None]] = {}
        for index, (name, (spec, callback)) in enumerate(sorted(self._bindings.items()), start=1):
            try:
                mods, vk = parse_hotkey(spec)
            except HotkeyError as exc:
                self.failures.append(f"{name} ({spec}) : {exc}")
                continue
            if user32.RegisterHotKey(None, index, mods, vk):
                registered[index] = callback
            else:
                # Cas courant : le raccourci est deja pris par une autre appli.
                self.failures.append(f"{name} ({spec}) : deja utilise par une autre application")
        self._ready.set()

        msg = wintypes.MSG()
        try:
            while True:
                res = user32.GetMessageW(byref(msg), None, 0, 0)
                if res in (0, -1):
                    break
                if msg.message == WM_HOTKEY:
                    callback = registered.get(int(msg.wParam))
                    if callback:
                        try:
                            callback()
                        except Exception:  # pragma: no cover
                            pass
        finally:
            for index in registered:
                user32.UnregisterHotKey(None, index)
