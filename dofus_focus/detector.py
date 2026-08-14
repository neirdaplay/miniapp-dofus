"""Detection "c'est mon tour" par comparaison de pixels.

Principe : on reduit la zone surveillee (ROI) a une petite grille de couleurs
moyennes -> une "empreinte" de quelques centaines de valeurs. On compare cette
empreinte aux echantillons enregistres pendant la calibration (etat MON TOUR et
etat PAS MON TOUR) et on prend le plus proche voisin.

Cette approche est independante de la resolution, tolerante au bruit de
compression / d'antialiasing, et coute quelques microsecondes par fenetre.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np

from .config import Calibration


def block_mean(img: np.ndarray, gy: int, gx: int) -> np.ndarray:
    """Moyenne l'image par blocs vers une grille gy x gx (sans dependance externe)."""
    h, w = img.shape[:2]
    gy = max(1, min(gy, h))
    gx = max(1, min(gx, w))
    yedges = np.linspace(0, h, gy + 1).astype(np.intp)
    xedges = np.linspace(0, w, gx + 1).astype(np.intp)
    acc = np.add.reduceat(img.astype(np.float32), yedges[:-1], axis=0)
    acc = np.add.reduceat(acc, xedges[:-1], axis=1)
    counts = (np.diff(yedges)[:, None] * np.diff(xedges)[None, :]).astype(np.float32)
    if acc.ndim == 3:
        counts = counts[..., None]
    return acc / counts


def signature(img: np.ndarray, grid: int = 12) -> np.ndarray:
    """Empreinte normalisee (valeurs 0..1) d'une image RGB HxWx3."""
    if img.ndim != 3 or img.shape[2] < 3:
        raise ValueError("image RGB HxWx3 attendue")
    small = block_mean(img[:, :, :3], grid, grid)
    return (small.reshape(-1) / 255.0).astype(np.float32)


def looks_blank(image: Optional[np.ndarray]) -> bool:
    """Detecte une capture entierement noire, symptome d'un PrintWindow refuse.

    Le critere porte sur le noir et non sur l'uniformite : la zone surveillee est
    typiquement un bouton de couleur unie, qu'il ne faut surtout pas confondre
    avec une capture ratee.
    """
    if image is None or image.size == 0:
        return True
    return float(image.max()) <= 8.0


def distance(a: Sequence[float], b: Sequence[float]) -> float:
    """Distance RMS entre deux empreintes (0 = identique, ~1.7 = oppose)."""
    va = np.asarray(a, dtype=np.float32)
    vb = np.asarray(b, dtype=np.float32)
    if va.shape != vb.shape or va.size == 0:
        return float("inf")
    return float(np.sqrt(np.mean((va - vb) ** 2)))


def _min_distance(sig: np.ndarray, samples: Iterable[Sequence[float]]) -> float:
    best = float("inf")
    for sample in samples:
        d = distance(sig, sample)
        if d < best:
            best = d
    return best


@dataclass
class Verdict:
    """Resultat brut d'une evaluation de ROI."""

    is_on: bool
    d_on: float
    d_off: float
    threshold: float = 0.14

    @property
    def confidence(self) -> float:
        """0..1 : marge du verdict, rapportee a la tolerance.

        Volontairement absolue et non relative : deux etats separes de 10/255
        donnent un verdict tranche mais fragile (le moindre bruit de capture le
        fait basculer). Cette valeur sert a dire a l'utilisateur, pendant la
        calibration, si la zone qu'il a choisie est un bon choix.
        """
        if self.d_on == float("inf"):
            return 0.0
        scale = max(self.threshold, 1e-6)
        if self.d_off == float("inf"):
            gap = scale - self.d_on  # sans reference "pas mon tour"
        else:
            gap = abs(self.d_off - self.d_on)
        return max(0.0, min(1.0, gap / scale))


class RoiClassifier:
    """Classifie une ROI en MON TOUR / PAS MON TOUR a partir d'une calibration."""

    def __init__(self, calibration: Calibration):
        self.calibration = calibration

    def evaluate(self, roi_image: Optional[np.ndarray]) -> Verdict:
        cal = self.calibration
        if roi_image is None or not cal.is_ready():
            return Verdict(False, float("inf"), float("inf"), cal.threshold)
        try:
            sig = signature(roi_image, cal.grid)
        except ValueError:
            return Verdict(False, float("inf"), float("inf"), cal.threshold)
        d_on = _min_distance(sig, cal.on_samples)
        d_off = _min_distance(sig, cal.off_samples)
        if d_on == float("inf"):
            return Verdict(False, d_on, d_off, cal.threshold)
        close_enough = d_on <= cal.threshold
        # Si des echantillons "pas mon tour" existent, on exige en plus que
        # l'etat MON TOUR soit nettement le plus proche : c'est ce qui evite
        # les faux positifs quand les deux etats se ressemblent.
        clearly_closer = d_off == float("inf") or d_on < d_off * cal.margin
        return Verdict(bool(close_enough and clearly_closer), d_on, d_off, cal.threshold)


class Debouncer:
    """Anti-rebond : exige N detections consecutives avant de changer d'etat.

    Evite qu'une animation, une infobulle ou un curseur qui passe sur la zone ne
    declenche un basculement de fenetre intempestif.
    """

    def __init__(self, confirm_frames: int = 2, release_frames: int = 3):
        self.confirm_frames = max(1, confirm_frames)
        self.release_frames = max(1, release_frames)
        self._streak: Dict[str, int] = {}
        self._state: Dict[str, bool] = {}

    def configure(self, confirm_frames: int, release_frames: int) -> None:
        self.confirm_frames = max(1, confirm_frames)
        self.release_frames = max(1, release_frames)

    def update(self, key: str, raw_on: bool) -> bool:
        """Injecte une mesure brute, renvoie l'etat stabilise."""
        state = self._state.get(key, False)
        streak = self._streak.get(key, 0)
        if raw_on == state:
            streak = 0
        else:
            streak += 1
            needed = self.confirm_frames if raw_on else self.release_frames
            if streak >= needed:
                state = raw_on
                streak = 0
        self._state[key] = state
        self._streak[key] = streak
        return state

    def state(self, key: str) -> bool:
        return self._state.get(key, False)

    def forget(self, key: str) -> None:
        self._state.pop(key, None)
        self._streak.pop(key, None)

    def keep_only(self, keys: Iterable[str]) -> None:
        alive = set(keys)
        for key in list(self._state):
            if key not in alive:
                self.forget(key)

    def reset(self) -> None:
        self._state.clear()
        self._streak.clear()


class SwitchPolicy:
    """Decide quand basculer de fenetre.

    Regle centrale : on ne bascule que sur *changement* de detenteur du tour.
    Consequence voulue : si tu reprends la main manuellement au milieu d'un tour
    (Alt+Tab, raccourci), l'appli ne te ramene pas de force sur le personnage
    actif -- elle attendra le tour suivant.
    """

    def __init__(self, min_interval: float = 1.0):
        self.min_interval = max(0.0, min_interval)
        self.current_holder: Optional[str] = None
        self.last_switch_ts: float = float("-inf")

    def configure(self, min_interval: float) -> None:
        self.min_interval = max(0.0, min_interval)

    def decide(self, holder: Optional[str], now: float, auto_enabled: bool = True) -> Optional[str]:
        """Renvoie la cle de la fenetre a activer, ou None s'il n'y a rien a faire."""
        if holder is None or holder == self.current_holder:
            return None
        if not auto_enabled:
            # En pause on suit quand meme l'etat du combat, pour ne pas declencher
            # un basculement rattrapage au moment de la reprise.
            self.current_holder = holder
            return None
        if now - self.last_switch_ts < self.min_interval:
            return None  # trop rapproche : on retentera au prochain tick
        self.current_holder = holder
        self.last_switch_ts = now
        return holder

    def note_manual_switch(self, now: float) -> None:
        """Bascule declenchee par l'utilisateur (raccourci, clic).

        On n'ecrit volontairement pas `current_holder` : le detenteur du tour n'a
        pas change, donc l'appli ne doit pas te renvoyer sur lui juste apres.
        Seul le delai anti-rebond est arme.
        """
        self.last_switch_ts = now

    def reset(self) -> None:
        self.current_holder = None
        self.last_switch_ts = float("-inf")


def pick_turn_holder(candidates: List[tuple]) -> Optional[str]:
    """Choisit le detenteur du tour parmi (key, stable_on, d_on).

    En cas d'egalite (deux fenetres detectees en meme temps, typiquement du
    bruit), on garde celle dont l'empreinte colle le mieux a l'etat MON TOUR.
    """
    best_key = None
    best_d = float("inf")
    for key, stable_on, d_on in candidates:
        if not stable_on:
            continue
        if d_on < best_d:
            best_d = d_on
            best_key = key
    return best_key
