"""Configuration persistante (JSON) de l'application."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Raccourcis globaux par defaut. Volontairement en Ctrl+Alt+... pour ne pas
# entrer en conflit avec les raccourcis du jeu (barre de sorts, etc.).
DEFAULT_HOTKEYS: Dict[str, str] = {
    "toggle_auto": "ctrl+alt+p",
    "next": "ctrl+alt+right",
    "prev": "ctrl+alt+left",
    "slot_1": "ctrl+alt+1",
    "slot_2": "ctrl+alt+2",
    "slot_3": "ctrl+alt+3",
    "slot_4": "ctrl+alt+4",
    "slot_5": "ctrl+alt+5",
    "slot_6": "ctrl+alt+6",
    "slot_7": "ctrl+alt+7",
    "slot_8": "ctrl+alt+8",
}


def config_dir() -> Path:
    """Dossier de configuration (%APPDATA% sous Windows, ~/.config ailleurs)."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "DofusAutoFocus"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "dofus-auto-focus"


def config_path() -> Path:
    override = os.environ.get("DOFUS_FOCUS_CONFIG")
    if override:
        return Path(override)
    return config_dir() / "config.json"


@dataclass
class Calibration:
    """Zone surveillee + empreintes des deux etats (mon tour / pas mon tour).

    `roi` est exprime en coordonnees normalisees (0..1) relatives a la zone
    client de la fenetre, ce qui rend la calibration valable pour toutes les
    fenetres de meme mise en page, quelle que soit leur resolution.
    """

    roi: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    grid: int = 12
    on_samples: List[List[float]] = field(default_factory=list)
    off_samples: List[List[float]] = field(default_factory=list)
    threshold: float = 0.14
    margin: float = 0.75

    def has_roi(self) -> bool:
        return self.roi[2] > 0.001 and self.roi[3] > 0.001

    def is_ready(self) -> bool:
        return self.has_roi() and len(self.on_samples) > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "roi": list(self.roi),
            "grid": self.grid,
            "on_samples": self.on_samples,
            "off_samples": self.off_samples,
            "threshold": self.threshold,
            "margin": self.margin,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Calibration":
        roi = data.get("roi") or [0.0, 0.0, 0.0, 0.0]
        roi = tuple(float(v) for v in (list(roi) + [0.0, 0.0, 0.0, 0.0])[:4])
        return cls(
            roi=roi,  # type: ignore[arg-type]
            grid=int(data.get("grid", 12)),
            on_samples=[[float(v) for v in s] for s in data.get("on_samples", [])],
            off_samples=[[float(v) for v in s] for s in data.get("off_samples", [])],
            threshold=float(data.get("threshold", 0.14)),
            margin=float(data.get("margin", 0.75)),
        )


@dataclass
class AppConfig:
    # Detection des fenetres
    title_pattern: str = r"(?i)dofus"
    # Cadence
    poll_interval: float = 0.35
    confirm_frames: int = 2
    release_frames: int = 3
    min_switch_interval: float = 1.0
    # Comportement
    auto_switch: bool = True
    use_alt_trick: bool = True
    screen_grab_foreground: bool = True
    hotkeys_enabled: bool = True
    always_on_top: bool = False
    # Donnees
    calibration: Calibration = field(default_factory=Calibration)
    window_names: Dict[str, str] = field(default_factory=dict)
    disabled_keys: List[str] = field(default_factory=list)
    hotkeys: Dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title_pattern": self.title_pattern,
            "poll_interval": self.poll_interval,
            "confirm_frames": self.confirm_frames,
            "release_frames": self.release_frames,
            "min_switch_interval": self.min_switch_interval,
            "auto_switch": self.auto_switch,
            "use_alt_trick": self.use_alt_trick,
            "screen_grab_foreground": self.screen_grab_foreground,
            "hotkeys_enabled": self.hotkeys_enabled,
            "always_on_top": self.always_on_top,
            "calibration": self.calibration.to_dict(),
            "window_names": self.window_names,
            "disabled_keys": self.disabled_keys,
            "hotkeys": self.hotkeys,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        defaults = cls()

        def num(key: str, cast, lo=None, hi=None):
            try:
                value = cast(data[key])
            except (KeyError, TypeError, ValueError):
                return getattr(defaults, key)
            if lo is not None:
                value = max(lo, value)
            if hi is not None:
                value = min(hi, value)
            return value

        def flag(key: str) -> bool:
            value = data.get(key, getattr(defaults, key))
            return bool(value)

        hotkeys = dict(DEFAULT_HOTKEYS)
        if isinstance(data.get("hotkeys"), dict):
            hotkeys.update({str(k): str(v) for k, v in data["hotkeys"].items()})

        return cls(
            title_pattern=str(data.get("title_pattern", defaults.title_pattern)),
            poll_interval=num("poll_interval", float, 0.05, 5.0),
            confirm_frames=num("confirm_frames", int, 1, 20),
            release_frames=num("release_frames", int, 1, 20),
            min_switch_interval=num("min_switch_interval", float, 0.0, 30.0),
            auto_switch=flag("auto_switch"),
            use_alt_trick=flag("use_alt_trick"),
            screen_grab_foreground=flag("screen_grab_foreground"),
            hotkeys_enabled=flag("hotkeys_enabled"),
            always_on_top=flag("always_on_top"),
            calibration=Calibration.from_dict(data.get("calibration") or {}),
            window_names={str(k): str(v) for k, v in (data.get("window_names") or {}).items()},
            disabled_keys=[str(v) for v in (data.get("disabled_keys") or [])],
            hotkeys=hotkeys,
        )

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "AppConfig":
        path = path or config_path()
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return cls()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return cls()
        if not isinstance(data, dict):
            return cls()
        return cls.from_dict(data)

    def save(self, path: Optional[Path] = None) -> Path:
        path = path or config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Ecriture atomique : on ne veut pas perdre une calibration sur un crash.
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return path
