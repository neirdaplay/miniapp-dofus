"""Identification stable des fenetres (independant de Windows, donc testable)."""

from __future__ import annotations

from collections import Counter
from typing import List


def normalize_title(title: str) -> str:
    return (title or "").strip() or "(sans titre)"


def build_keys(titles: List[str]) -> List[str]:
    """Cle stable par fenetre : titre + numero d'occurrence.

    Les 8 clients Dofus portent souvent exactement le meme titre ; le compteur
    d'occurrence (dans un ordre de tri stable) permet malgre tout de retenir un
    nom par fenetre d'une session a l'autre.
    """
    counter: Counter = Counter()
    keys = []
    for title in titles:
        base = normalize_title(title)
        keys.append(f"{base}#{counter[base]}")
        counter[base] += 1
    return keys
