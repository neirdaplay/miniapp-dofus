"""Boucle de surveillance : capture -> detection -> bascule de fenetre."""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, List, Optional, Tuple

import numpy as np

from . import winapi
from .config import AppConfig
from .detector import Debouncer, RoiClassifier, SwitchPolicy, pick_turn_holder
from .naming import build_keys

DISCOVERY_INTERVAL = 2.0  # s : re-scan des fenetres Dofus


@dataclass
class TrackedWindow:
    """Une fenetre Dofus suivie, avec son dernier etat de detection."""

    key: str
    hwnd: int
    title: str
    slot: int
    name: str
    enabled: bool = True
    status: str = "en attente"
    d_on: float = float("inf")
    d_off: float = float("inf")
    raw_on: bool = False
    stable_on: bool = False
    is_holder: bool = False

    def display_name(self) -> str:
        return self.name or f"Perso {self.slot}"


@dataclass
class Snapshot:
    windows: List[TrackedWindow] = field(default_factory=list)
    holder_key: Optional[str] = None
    auto_enabled: bool = True
    running: bool = False
    calibrated: bool = False
    sweep_ms: float = 0.0
    foreground_hwnd: int = 0
    log: List[Tuple[float, str]] = field(default_factory=list)


class FocusEngine:
    def __init__(self, config: AppConfig, on_event: Optional[Callable[[str], None]] = None):
        self.config = config
        self._on_event = on_event
        self._lock = threading.RLock()
        # Les captures GDI sont serialisees : l'assistant de calibration et la
        # boucle de surveillance visent parfois la meme fenetre en meme temps.
        self._capture_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._windows: List[TrackedWindow] = []
        self._grabbers: Dict[int, winapi.WindowGrabber] = {}
        self._doomed: List[winapi.WindowGrabber] = []
        self._screen = winapi.ScreenGrabber()
        self._debouncer = Debouncer(config.confirm_frames, config.release_frames)
        self._policy = SwitchPolicy(config.min_switch_interval)
        self._log: Deque[Tuple[float, str]] = deque(maxlen=200)
        self._last_discovery = 0.0
        self._sweep_ms = 0.0
        self._holder_key: Optional[str] = None
        self._foreground = 0

    # --- Journal ------------------------------------------------------------

    def log(self, message: str) -> None:
        with self._lock:
            self._log.append((time.time(), message))
        if self._on_event:
            try:
                self._on_event(message)
            except Exception:  # pragma: no cover - le journal ne doit jamais casser la boucle
                pass

    # --- Cycle de vie -------------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="focus-engine", daemon=True)
        self._thread.start()
        self.log("Surveillance demarree.")

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None
        self._release_grabbers()
        self._screen.close()

    def _release_grabbers(self) -> None:
        with self._capture_lock:
            with self._lock:
                doomed = list(self._grabbers.values()) + self._doomed
                self._grabbers.clear()
                self._doomed.clear()
            for grabber in doomed:
                grabber.close()

    # --- Etat ---------------------------------------------------------------

    def snapshot(self) -> Snapshot:
        with self._lock:
            return Snapshot(
                windows=[TrackedWindow(**vars(w)) for w in self._windows],
                holder_key=self._holder_key,
                auto_enabled=self.config.auto_switch,
                running=bool(self._thread and self._thread.is_alive()),
                calibrated=self.config.calibration.is_ready(),
                sweep_ms=self._sweep_ms,
                foreground_hwnd=self._foreground,
                log=list(self._log)[-30:],
            )

    def set_auto(self, enabled: bool) -> None:
        self.config.auto_switch = bool(enabled)
        self.log("Auto-focus " + ("active." if enabled else "en pause."))

    def toggle_auto(self) -> bool:
        self.set_auto(not self.config.auto_switch)
        return self.config.auto_switch

    def set_window_enabled(self, key: str, enabled: bool) -> None:
        with self._lock:
            for win in self._windows:
                if win.key == key:
                    win.enabled = enabled
            disabled = set(self.config.disabled_keys)
            if enabled:
                disabled.discard(key)
            else:
                disabled.add(key)
                self._debouncer.forget(key)
            self.config.disabled_keys = sorted(disabled)

    def rename_window(self, key: str, name: str) -> None:
        name = name.strip()
        with self._lock:
            for win in self._windows:
                if win.key == key:
                    win.name = name
            if name:
                self.config.window_names[key] = name
            else:
                self.config.window_names.pop(key, None)

    def windows(self) -> List[TrackedWindow]:
        with self._lock:
            return list(self._windows)

    # --- Bascule manuelle ---------------------------------------------------

    def focus_slot(self, slot: int) -> bool:
        with self._lock:
            target = next((w for w in self._windows if w.slot == slot), None)
        return self._focus(target, manual=True)

    def focus_key(self, key: str) -> bool:
        with self._lock:
            target = next((w for w in self._windows if w.key == key), None)
        return self._focus(target, manual=True)

    def focus_relative(self, step: int) -> bool:
        with self._lock:
            wins = list(self._windows)
            current = winapi.get_foreground_window()
        if not wins:
            return False
        index = next((i for i, w in enumerate(wins) if w.hwnd == current), None)
        if index is None:
            index = 0 if step > 0 else len(wins) - 1
        else:
            index = (index + step) % len(wins)
        return self._focus(wins[index], manual=True)

    def _focus(self, window: Optional[TrackedWindow], manual: bool = False) -> bool:
        if window is None:
            return False
        ok = winapi.focus_window(window.hwnd, self.config.use_alt_trick)
        if manual:
            self._policy.note_manual_switch(time.time())
        if not ok:
            self.log(f"Impossible de passer au premier plan : {window.display_name()}")
        return ok

    # --- Decouverte ---------------------------------------------------------

    def discover(self) -> None:
        try:
            pattern = re.compile(self.config.title_pattern)
        except re.error:
            pattern = re.compile(r"(?i)dofus")
        try:
            found = winapi.list_windows()
        except OSError as exc:  # pragma: no cover
            self.log(f"Enumeration des fenetres impossible : {exc}")
            return

        matching = [w for w in found if pattern.search(w.title)]
        # Tri par HWND : ordre stable pendant toute la session (contrairement au
        # Z-order, qui change des qu'on bascule de fenetre).
        matching.sort(key=lambda w: w.hwnd)
        keys = build_keys([w.title for w in matching])

        with self._lock:
            previous = {w.key: w for w in self._windows}
            fresh: List[TrackedWindow] = []
            for slot, (info, key) in enumerate(zip(matching, keys), start=1):
                old = previous.get(key)
                fresh.append(
                    TrackedWindow(
                        key=key,
                        hwnd=info.hwnd,
                        title=info.title,
                        slot=slot,
                        name=self.config.window_names.get(key, ""),
                        enabled=key not in set(self.config.disabled_keys),
                        status=old.status if old and old.hwnd == info.hwnd else "en attente",
                        d_on=old.d_on if old and old.hwnd == info.hwnd else float("inf"),
                        d_off=old.d_off if old and old.hwnd == info.hwnd else float("inf"),
                        stable_on=old.stable_on if old and old.hwnd == info.hwnd else False,
                    )
                )
            alive_hwnds = {w.hwnd for w in fresh}
            for hwnd in list(self._grabbers):
                if hwnd not in alive_hwnds:
                    # Liberation differee : un autre thread peut etre en train de
                    # capturer avec ce grabber.
                    self._doomed.append(self._grabbers.pop(hwnd))
            self._debouncer.keep_only([w.key for w in fresh])
            changed = [w.key for w in fresh] != [w.key for w in self._windows]
            self._windows = fresh
        if changed:
            self.log(f"{len(fresh)} fenetre(s) Dofus detectee(s).")

    def _grabber(self, hwnd: int) -> winapi.WindowGrabber:
        with self._lock:
            grabber = self._grabbers.get(hwnd)
            if grabber is None:
                grabber = winapi.WindowGrabber(hwnd)
                self._grabbers[hwnd] = grabber
            return grabber

    def _collect_doomed(self) -> None:
        """Ferme les captureurs des fenetres disparues (depuis le thread moteur)."""
        with self._capture_lock:
            with self._lock:
                doomed, self._doomed = self._doomed, []
            for grabber in doomed:
                grabber.close()

    # --- Capture ------------------------------------------------------------

    @staticmethod
    def roi_pixels(
        geom: winapi.Geometry, roi: Tuple[float, float, float, float], in_screen_coords: bool
    ) -> Tuple[int, int, int, int]:
        """Convertit la ROI normalisee (relative a la zone client) en pixels."""
        rx, ry, rw, rh = roi
        width = max(1, int(round(rw * geom.client_w)))
        height = max(1, int(round(rh * geom.client_h)))
        if in_screen_coords:
            x = geom.client_screen_x + int(round(rx * geom.client_w))
            y = geom.client_screen_y + int(round(ry * geom.client_h))
        else:
            x = geom.client_dx + int(round(rx * geom.client_w))
            y = geom.client_dy + int(round(ry * geom.client_h))
        return x, y, width, height

    def capture_roi(
        self,
        hwnd: int,
        roi: Tuple[float, float, float, float],
        foreground_hwnd: Optional[int] = None,
    ) -> Tuple[Optional[np.ndarray], str]:
        """Capture la ROI d'une fenetre. Utilise par la boucle et par la calibration."""
        geom = winapi.get_geometry(hwnd)
        if geom is None or not geom.valid:
            return None, "geometrie invalide"
        if winapi.is_minimized(hwnd):
            return None, "minimisee"
        if foreground_hwnd is None:
            foreground_hwnd = winapi.get_foreground_window()
        # Un ecran place a gauche/au-dessus du principal a des coordonnees
        # negatives, que le DC d'ecran ne couvre pas : on repasse par PrintWindow.
        on_screen_dc = geom.client_screen_x >= 0 and geom.client_screen_y >= 0
        grabber = self._grabber(hwnd)
        with self._capture_lock:
            # La fenetre au premier plan est integralement visible : une capture
            # d'ecran directe est bien moins couteuse qu'un PrintWindow complet.
            if self.config.screen_grab_foreground and hwnd == foreground_hwnd and on_screen_dc:
                x, y, w, h = self.roi_pixels(geom, roi, in_screen_coords=True)
                image = self._screen.grab_region(x, y, w, h)
                if image is not None:
                    return image, "ok (ecran)"
            x, y, w, h = self.roi_pixels(geom, roi, in_screen_coords=False)
            image = grabber.grab_region(x, y, w, h)
        if image is None:
            return None, grabber.last_error or "capture impossible"
        if winapi.looks_blank(image):
            return image, "capture noire"
        return image, "ok"

    # --- Boucle -------------------------------------------------------------

    def _run(self) -> None:
        winapi.relax_foreground_lock()
        while not self._stop.is_set():
            started = time.perf_counter()
            try:
                self.poll_once()
            except Exception as exc:  # pragma: no cover - la boucle doit survivre
                self.log(f"Erreur pendant le cycle : {exc}")
            self._sweep_ms = (time.perf_counter() - started) * 1000.0
            delay = max(0.02, self.config.poll_interval - (time.perf_counter() - started))
            self._stop.wait(delay)

    def poll_once(self) -> None:
        """Un cycle complet : capture, detection, arbitrage, bascule eventuelle."""
        now = time.time()
        self._collect_doomed()
        if now - self._last_discovery >= DISCOVERY_INTERVAL:
            self._last_discovery = now
            self.discover()

        self._debouncer.configure(self.config.confirm_frames, self.config.release_frames)
        self._policy.configure(self.config.min_switch_interval)
        classifier = RoiClassifier(self.config.calibration)
        foreground = winapi.get_foreground_window()
        self._foreground = foreground

        if not self.config.calibration.is_ready():
            with self._lock:
                for win in self._windows:
                    win.status = "non calibre"
                    win.stable_on = False
                self._holder_key = None
            return

        candidates: List[Tuple[str, bool, float]] = []
        with self._lock:
            targets = [w for w in self._windows if w.enabled]

        for window in targets:
            if not winapi.is_window(window.hwnd):
                window.status = "fermee"
                continue
            image, status = self.capture_roi(
                window.hwnd, self.config.calibration.roi, foreground
            )
            verdict = classifier.evaluate(image)
            stable = self._debouncer.update(window.key, verdict.is_on)
            window.status = status
            window.d_on = verdict.d_on
            window.d_off = verdict.d_off
            window.raw_on = verdict.is_on
            window.stable_on = stable
            candidates.append((window.key, stable, verdict.d_on))

        holder = pick_turn_holder(candidates)
        with self._lock:
            self._holder_key = holder
            for window in self._windows:
                window.is_holder = window.key == holder

        target_key = self._policy.decide(holder, now, self.config.auto_switch)
        if target_key is None:
            return
        with self._lock:
            target = next((w for w in self._windows if w.key == target_key), None)
        if target is None:
            return
        if target.hwnd == foreground:
            self.log(f"Au tour de {target.display_name()} (deja au premier plan).")
            return
        if self._focus(target):
            self.log(f"Bascule sur {target.display_name()}.")
