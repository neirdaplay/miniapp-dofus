"""Faux module Win32 : permet de tester le moteur hors de Windows.

`dofus_focus.winapi` est remplace par un simulateur avant tout import du moteur.
Les tests decrivent un "monde" (fenetres, images, fenetre au premier plan) et
verifient les decisions prises par le moteur.
"""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass
from typing import List, Optional

import numpy as np
import pytest

import dofus_focus
from dofus_focus.detector import looks_blank  # la vraie regle, pas une copie

fake = types.ModuleType("dofus_focus.winapi")


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    pid: int

    @property
    def short_title(self) -> str:
        return self.title


@dataclass(frozen=True)
class Geometry:
    win_x: int
    win_y: int
    win_w: int
    win_h: int
    client_w: int
    client_h: int
    client_dx: int
    client_dy: int
    client_screen_x: int
    client_screen_y: int

    @property
    def valid(self) -> bool:
        return self.win_w > 0 and self.win_h > 0 and self.client_w > 0 and self.client_h > 0


@dataclass
class FakeWindow:
    hwnd: int
    title: str = "Dofus Retro"
    client_w: int = 400
    client_h: int = 300
    border: int = 0  # epaisseur du cadre : decale la zone client dans la fenetre
    origin: tuple = (0, 0)  # position a l'ecran
    minimized: bool = False
    closed: bool = False
    capturable: bool = True  # False = PrintWindow renvoie du noir
    image: Optional[np.ndarray] = None

    def client_image(self) -> np.ndarray:
        if self.image is not None:
            return self.image
        return np.zeros((self.client_h, self.client_w, 3), dtype=np.uint8)


class World:
    """Etat simule, pilote par les tests."""

    def __init__(self):
        self.windows: List[FakeWindow] = []
        self.foreground: int = 0
        self.focus_calls: List[int] = []
        self.focus_succeeds: bool = True
        self.closed_grabbers: List[int] = []

    def reset(self):
        self.__init__()

    def by_hwnd(self, hwnd: int) -> Optional[FakeWindow]:
        return next((w for w in self.windows if w.hwnd == hwnd and not w.closed), None)

    def add(self, **kwargs) -> FakeWindow:
        window = FakeWindow(**kwargs)
        self.windows.append(window)
        return window


WORLD = World()


def _crop(image: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    return np.ascontiguousarray(image[y : y + h, x : x + w])


def list_windows(include_hidden: bool = False) -> List[WindowInfo]:
    return [
        WindowInfo(hwnd=w.hwnd, title=w.title, class_name="ApolloRuntimeContentWindow", pid=1000 + w.hwnd)
        for w in WORLD.windows
        if not w.closed
    ]


def get_geometry(hwnd: int) -> Optional[Geometry]:
    win = WORLD.by_hwnd(hwnd)
    if win is None:
        return None
    return Geometry(
        win_x=win.origin[0],
        win_y=win.origin[1],
        win_w=win.client_w + 2 * win.border,
        win_h=win.client_h + 2 * win.border,
        client_w=win.client_w,
        client_h=win.client_h,
        client_dx=win.border,
        client_dy=win.border,
        client_screen_x=win.origin[0] + win.border,
        client_screen_y=win.origin[1] + win.border,
    )


def is_window(hwnd: int) -> bool:
    return WORLD.by_hwnd(hwnd) is not None


def is_minimized(hwnd: int) -> bool:
    win = WORLD.by_hwnd(hwnd)
    return bool(win and win.minimized)


def get_foreground_window() -> int:
    return WORLD.foreground


def focus_window(hwnd: int, use_alt_trick: bool = True) -> bool:
    WORLD.focus_calls.append(hwnd)
    if not WORLD.focus_succeeds:
        return False
    WORLD.foreground = hwnd
    return True


def relax_foreground_lock() -> None:
    pass


def enable_dpi_awareness() -> str:
    return "test"


class WindowGrabber:
    """Rend la zone demandee en coordonnees *fenetre* (cadre inclus)."""

    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self.last_error = None

    def _full_window_image(self) -> Optional[np.ndarray]:
        win = WORLD.by_hwnd(self.hwnd)
        if win is None or win.minimized:
            return None
        geom = get_geometry(self.hwnd)
        canvas = np.zeros((geom.win_h, geom.win_w, 3), dtype=np.uint8)
        if not win.capturable:
            return canvas  # PrintWindow qui rend du noir
        canvas[
            win.border : win.border + win.client_h, win.border : win.border + win.client_w
        ] = win.client_image()
        return canvas

    def grab_full(self):
        image = self._full_window_image()
        if image is None:
            self.last_error = "fenetre indisponible"
        return image

    def grab_region(self, x: int, y: int, w: int, h: int):
        image = self._full_window_image()
        if image is None:
            self.last_error = "fenetre indisponible"
            return None
        return _crop(image, x, y, w, h)

    def close(self) -> None:
        WORLD.closed_grabbers.append(self.hwnd)


class ScreenGrabber:
    """Rend ce qui est visible : uniquement la fenetre au premier plan."""

    def grab_region(self, x: int, y: int, w: int, h: int):
        win = WORLD.by_hwnd(WORLD.foreground)
        if win is None or win.minimized:
            return None
        geom = get_geometry(win.hwnd)
        screen = np.zeros((4000, 4000, 3), dtype=np.uint8)
        screen[
            geom.client_screen_y : geom.client_screen_y + win.client_h,
            geom.client_screen_x : geom.client_screen_x + win.client_w,
        ] = win.client_image()
        return _crop(screen, x, y, w, h)

    def close(self) -> None:
        pass


class _FakeFunction:
    """Fonction Win32 simulee : acceptes les affectations argtypes/restype."""

    def __init__(self, name: str):
        self.name = name
        self.argtypes = None
        self.restype = None

    def __call__(self, *args, **kwargs):
        return 0


class _FakeDll:
    def __getattr__(self, name):
        function = _FakeFunction(name)
        setattr(self, name, function)
        return function


for _name in (
    "WindowInfo",
    "Geometry",
    "list_windows",
    "get_geometry",
    "is_window",
    "is_minimized",
    "get_foreground_window",
    "focus_window",
    "relax_foreground_lock",
    "enable_dpi_awareness",
    "WindowGrabber",
    "ScreenGrabber",
):
    setattr(fake, _name, globals()[_name])

fake.looks_blank = looks_blank

# Utilises par dofus_focus.hotkeys au moment de l'import.
fake.user32 = _FakeDll()
fake.kernel32 = _FakeDll()

sys.modules["dofus_focus.winapi"] = fake
dofus_focus.winapi = fake


@pytest.fixture
def world():
    WORLD.reset()
    yield WORLD
    WORLD.reset()
