"""Couche Win32 (ctypes) : enumeration des fenetres, capture, mise au premier plan.

Aucune dependance externe (pas de pywin32) : uniquement ctypes + numpy.
Ce module est le seul a dependre de Windows ; tout le reste est testable ailleurs.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import byref, wintypes
from dataclasses import dataclass
from typing import List, Optional

import numpy as np

from .detector import looks_blank as _looks_blank

if sys.platform != "win32":  # pragma: no cover - garde-fou explicite
    raise ImportError(
        "dofus_focus.winapi ne fonctionne que sous Windows "
        f"(plateforme detectee : {sys.platform})"
    )

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# --- Constantes Win32 -------------------------------------------------------

PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002  # indispensable pour les fenetres accelerees
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
BI_RGB = 0
SW_RESTORE = 9
SW_SHOW = 5
SPI_SETFOREGROUNDLOCKTIMEOUT = 0x2001
SPIF_SENDCHANGE = 0x0002
KEYEVENTF_KEYUP = 0x0002
VK_MENU = 0x12
DWMWA_CLOAKED = 14
GW_OWNER = 4
WS_EX_TOOLWINDOW = 0x00000080
GWL_EXSTYLE = -20

# --- Structures -------------------------------------------------------------


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

# --- Prototypes (obligatoire en 64 bits : sans restype les HANDLE sont tronques)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetWindowDC.argtypes = [wintypes.HWND]
user32.GetWindowDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.SystemParametersInfoW.argtypes = [
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    wintypes.UINT,
]
user32.SystemParametersInfoW.restype = wintypes.BOOL
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
user32.keybd_event.restype = None
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.BitBlt.argtypes = [
    wintypes.HDC,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HDC,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.DWORD,
]
gdi32.BitBlt.restype = wintypes.BOOL
gdi32.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.POINTER(BITMAPINFO),
    wintypes.UINT,
]
gdi32.GetDIBits.restype = ctypes.c_int

try:
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _get_exstyle = user32.GetWindowLongPtrW
except AttributeError:  # 32 bits
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    _get_exstyle = user32.GetWindowLongW

try:
    _dwmapi = ctypes.WinDLL("dwmapi")
    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
except OSError:  # pragma: no cover
    _dwmapi = None


# --- Initialisation ---------------------------------------------------------


def enable_dpi_awareness() -> str:
    """Rend le process conscient du DPI.

    Sans ca, sur un ecran a 125 %, Windows ment sur les coordonnees et les
    captures reviennent redimensionnees : la calibration serait decalee.
    """
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wintypes.BOOL
        if fn(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return "per-monitor-v2"
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        if shcore.SetProcessDpiAwareness(2) == 0:  # PROCESS_PER_MONITOR_DPI_AWARE
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    try:
        if user32.SetProcessDPIAware():
            return "system"
    except (AttributeError, OSError):
        pass
    return "none"


def relax_foreground_lock() -> None:
    """Met le ForegroundLockTimeout a 0 : SetForegroundWindow devient fiable."""
    try:
        user32.SystemParametersInfoW(
            SPI_SETFOREGROUNDLOCKTIMEOUT, 0, ctypes.c_void_p(0), SPIF_SENDCHANGE
        )
    except OSError:  # pragma: no cover
        pass


# --- Enumeration ------------------------------------------------------------


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    pid: int

    @property
    def short_title(self) -> str:
        return self.title if len(self.title) <= 48 else self.title[:45] + "..."


def _is_cloaked(hwnd: int) -> bool:
    if _dwmapi is None:
        return False
    value = wintypes.DWORD(0)
    res = _dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), DWMWA_CLOAKED, byref(value), ctypes.sizeof(value)
    )
    return res == 0 and value.value != 0


def list_windows(include_hidden: bool = False) -> List[WindowInfo]:
    """Enumere les fenetres de haut niveau, dans l'ordre de Z-order."""
    results: List[WindowInfo] = []

    def callback(hwnd, _lparam):
        if not include_hidden:
            if not user32.IsWindowVisible(hwnd):
                return True
            if user32.GetWindow(hwnd, GW_OWNER):
                return True
            if _get_exstyle(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            if _is_cloaked(hwnd):
                return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0 and not include_hidden:
            return True
        buf = ctypes.create_unicode_buffer(length + 2)
        user32.GetWindowTextW(hwnd, buf, length + 2)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, byref(pid))
        results.append(
            WindowInfo(
                hwnd=int(hwnd),
                title=buf.value,
                class_name=cls.value,
                pid=int(pid.value),
            )
        )
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return results


def is_window(hwnd: int) -> bool:
    return bool(user32.IsWindow(wintypes.HWND(hwnd)))


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(wintypes.HWND(hwnd)))


def get_foreground_window() -> int:
    return int(user32.GetForegroundWindow() or 0)


@dataclass(frozen=True)
class Geometry:
    win_x: int
    win_y: int
    win_w: int
    win_h: int
    client_w: int
    client_h: int
    client_dx: int  # decalage de la zone client dans la fenetre
    client_dy: int
    client_screen_x: int
    client_screen_y: int

    @property
    def valid(self) -> bool:
        return self.win_w > 0 and self.win_h > 0 and self.client_w > 0 and self.client_h > 0


def get_geometry(hwnd: int) -> Optional[Geometry]:
    h = wintypes.HWND(hwnd)
    wr = wintypes.RECT()
    cr = wintypes.RECT()
    if not user32.GetWindowRect(h, byref(wr)) or not user32.GetClientRect(h, byref(cr)):
        return None
    pt = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(h, byref(pt)):
        return None
    return Geometry(
        win_x=wr.left,
        win_y=wr.top,
        win_w=wr.right - wr.left,
        win_h=wr.bottom - wr.top,
        client_w=cr.right - cr.left,
        client_h=cr.bottom - cr.top,
        client_dx=pt.x - wr.left,
        client_dy=pt.y - wr.top,
        client_screen_x=pt.x,
        client_screen_y=pt.y,
    )


# --- Capture ----------------------------------------------------------------


def _dib_to_array(hdc: int, hbmp: int, width: int, height: int, buf) -> np.ndarray:
    info = BITMAPINFO()
    info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    info.bmiHeader.biWidth = width
    info.bmiHeader.biHeight = -height  # negatif = image dans le bon sens
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32
    info.bmiHeader.biCompression = BI_RGB
    copied = gdi32.GetDIBits(hdc, hbmp, 0, height, buf, byref(info), DIB_RGB_COLORS)
    if copied == 0:
        raise OSError("GetDIBits a echoue")
    raw = np.frombuffer(buf, dtype=np.uint8, count=width * height * 4)
    bgra = raw.reshape(height, width, 4)
    return np.ascontiguousarray(bgra[:, :, 2::-1])  # BGRA -> RGB


class _DibSurface:
    """Un DC memoire + son bitmap + son buffer de lecture, recycles."""

    def __init__(self):
        self.dc = None
        self.bmp = None
        self.old = None
        self.buf = None
        self.size = (0, 0)

    def ensure(self, ref_dc: int, width: int, height: int) -> bool:
        if width <= 0 or height <= 0:
            return False
        if self.dc and self.size == (width, height):
            return True
        self.release()
        dc = gdi32.CreateCompatibleDC(ref_dc)
        if not dc:
            return False
        bmp = gdi32.CreateCompatibleBitmap(ref_dc, width, height)
        if not bmp:
            gdi32.DeleteDC(dc)
            return False
        self.dc = dc
        self.bmp = bmp
        self.old = gdi32.SelectObject(dc, bmp)
        self.buf = ctypes.create_string_buffer(width * height * 4)
        self.size = (width, height)
        return True

    def read(self) -> np.ndarray:
        width, height = self.size
        # GetDIBits exige que le bitmap ne soit pas selectionne dans le DC.
        gdi32.SelectObject(self.dc, self.old)
        try:
            return _dib_to_array(self.dc, self.bmp, width, height, self.buf)
        finally:
            self.old = gdi32.SelectObject(self.dc, self.bmp)

    def release(self) -> None:
        if self.dc:
            if self.old:
                gdi32.SelectObject(self.dc, self.old)
            if self.bmp:
                gdi32.DeleteObject(self.bmp)
            gdi32.DeleteDC(self.dc)
        self.dc = self.bmp = self.old = self.buf = None
        self.size = (0, 0)


class WindowGrabber:
    """Capture une fenetre, meme masquee par une autre.

    `PrintWindow(PW_RENDERFULLCONTENT)` demande a la fenetre de se redessiner
    dans un DC memoire : c'est ce qui permet de lire une fenetre entierement
    recouverte, contrairement a une capture d'ecran classique.
    """

    def __init__(self, hwnd: int):
        self.hwnd = hwnd
        self._win_dc = None
        self._full = _DibSurface()
        self._crop = _DibSurface()
        self.last_error: Optional[str] = None

    def _ensure_dc(self) -> Optional[int]:
        if self._win_dc is None:
            dc = user32.GetWindowDC(wintypes.HWND(self.hwnd))
            self._win_dc = dc or None
        return self._win_dc

    def _render(self, geom: Geometry) -> bool:
        win_dc = self._ensure_dc()
        if not win_dc:
            self.last_error = "GetWindowDC a echoue"
            return False
        if not self._full.ensure(win_dc, geom.win_w, geom.win_h):
            self.last_error = "allocation du bitmap impossible"
            return False
        ok = user32.PrintWindow(
            wintypes.HWND(self.hwnd), self._full.dc, PW_RENDERFULLCONTENT
        )
        if not ok:
            # Certaines fenetres refusent PW_RENDERFULLCONTENT : on retente nu.
            ok = user32.PrintWindow(wintypes.HWND(self.hwnd), self._full.dc, 0)
        if not ok:
            self.last_error = "PrintWindow a echoue"
            return False
        self.last_error = None
        return True

    def grab_full(self) -> Optional[np.ndarray]:
        """Capture toute la fenetre (utilise pour la calibration)."""
        geom = get_geometry(self.hwnd)
        if geom is None or not geom.valid:
            self.last_error = "geometrie de fenetre invalide"
            return None
        if not self._render(geom):
            return None
        try:
            return self._full.read()
        except OSError as exc:
            self.last_error = str(exc)
            return None

    def grab_region(self, x: int, y: int, width: int, height: int) -> Optional[np.ndarray]:
        """Capture une sous-zone en coordonnees fenetre.

        On rend toute la fenetre (impose par PrintWindow) mais on ne rapatrie en
        memoire Python que la zone utile : c'est ce qui rend la boucle viable a
        8 clients.
        """
        geom = get_geometry(self.hwnd)
        if geom is None or not geom.valid:
            self.last_error = "geometrie de fenetre invalide"
            return None
        x = max(0, min(x, geom.win_w - 1))
        y = max(0, min(y, geom.win_h - 1))
        width = max(1, min(width, geom.win_w - x))
        height = max(1, min(height, geom.win_h - y))
        if not self._render(geom):
            return None
        if not self._crop.ensure(self._win_dc, width, height):
            self.last_error = "allocation du bitmap de decoupe impossible"
            return None
        if not gdi32.BitBlt(self._crop.dc, 0, 0, width, height, self._full.dc, x, y, SRCCOPY):
            self.last_error = "BitBlt a echoue"
            return None
        try:
            return self._crop.read()
        except OSError as exc:
            self.last_error = str(exc)
            return None

    def close(self) -> None:
        self._full.release()
        self._crop.release()
        if self._win_dc:
            user32.ReleaseDC(wintypes.HWND(self.hwnd), self._win_dc)
            self._win_dc = None


class ScreenGrabber:
    """Capture directe de l'ecran : rapide, mais valable seulement pour ce qui est visible."""

    def __init__(self):
        self._screen_dc = None
        self._crop = _DibSurface()

    def _ensure_dc(self) -> Optional[int]:
        if self._screen_dc is None:
            dc = user32.GetDC(None)
            self._screen_dc = dc or None
        return self._screen_dc

    def grab_region(self, x: int, y: int, width: int, height: int) -> Optional[np.ndarray]:
        screen_dc = self._ensure_dc()
        if not screen_dc or width <= 0 or height <= 0:
            return None
        if not self._crop.ensure(screen_dc, width, height):
            return None
        if not gdi32.BitBlt(self._crop.dc, 0, 0, width, height, screen_dc, x, y, SRCCOPY):
            return None
        try:
            return self._crop.read()
        except OSError:
            return None

    def close(self) -> None:
        self._crop.release()
        if self._screen_dc:
            user32.ReleaseDC(None, self._screen_dc)
            self._screen_dc = None


# Reexporte depuis le module pur, pour que la regle soit testable hors Windows.
looks_blank = _looks_blank


# --- Mise au premier plan ---------------------------------------------------


def _tap_alt() -> None:
    """Simule un appui ALT : debloque SetForegroundWindow quand Windows le refuse."""
    user32.keybd_event(VK_MENU, 0, 0, None)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, None)


def focus_window(hwnd: int, use_alt_trick: bool = True) -> bool:
    """Force une fenetre au premier plan, avec les contournements habituels.

    Windows refuse SetForegroundWindow a un process qui n'a pas le focus. Les
    parades usuelles, dans l'ordre : rattacher notre file d'entree a celle de la
    fenetre active, puis simuler un ALT, puis SwitchToThisWindow.
    """
    h = wintypes.HWND(hwnd)
    if not user32.IsWindow(h):
        return False
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return True

    fg = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tgt_tid = user32.GetWindowThreadProcessId(h, None)

    attached = []
    try:
        for tid in {fg_tid, tgt_tid}:
            if tid and tid != cur_tid and user32.AttachThreadInput(cur_tid, tid, True):
                attached.append(tid)
        user32.BringWindowToTop(h)
        user32.ShowWindow(h, SW_SHOW)
        ok = bool(user32.SetForegroundWindow(h))
    finally:
        for tid in attached:
            user32.AttachThreadInput(cur_tid, tid, False)

    if not ok and use_alt_trick:
        _tap_alt()
        ok = bool(user32.SetForegroundWindow(h))

    if not ok:
        try:
            user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
            user32.SwitchToThisWindow(h, True)
            ok = int(user32.GetForegroundWindow() or 0) == hwnd
        except (AttributeError, OSError):
            ok = False
    return ok
