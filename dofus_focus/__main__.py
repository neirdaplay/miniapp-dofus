"""Point d'entree : interface graphique, diagnostic ou liste des fenetres."""

from __future__ import annotations

import argparse
import re
import sys
import time

from . import APP_NAME, __version__


def _fail_not_windows(exc: ImportError) -> int:
    print(f"{APP_NAME} necessite Windows.\n{exc}", file=sys.stderr)
    return 2


def cmd_list() -> int:
    from . import winapi

    winapi.enable_dpi_awareness()
    windows = winapi.list_windows()
    print(f"{len(windows)} fenetre(s) visible(s) :\n")
    for win in windows:
        print(f"  hwnd={win.hwnd:<10} pid={win.pid:<7} classe={win.class_name:<28} {win.title}")
    return 0


def cmd_diag(pattern: str) -> int:
    """Verifie que la capture des fenetres en arriere-plan fonctionne."""
    from . import winapi

    mode = winapi.enable_dpi_awareness()
    print(f"{APP_NAME} {__version__} — diagnostic")
    print(f"Conscience DPI : {mode}\n")

    try:
        regex = re.compile(pattern)
    except re.error as exc:
        print(f"Filtre invalide : {exc}", file=sys.stderr)
        return 2

    matching = [w for w in winapi.list_windows() if regex.search(w.title)]
    matching.sort(key=lambda w: w.hwnd)
    if not matching:
        print(f"Aucune fenetre ne correspond au filtre {pattern!r}.")
        print("Lance `python -m dofus_focus --list` pour voir tous les titres disponibles.")
        return 1

    foreground = winapi.get_foreground_window()
    print(f"{len(matching)} fenetre(s) correspondent au filtre {pattern!r} :\n")
    blank_count = 0
    for index, win in enumerate(matching, start=1):
        geom = winapi.get_geometry(win.hwnd)
        flag = " (premier plan)" if win.hwnd == foreground else ""
        print(f"[{index}] hwnd={win.hwnd} pid={win.pid}{flag}")
        print(f"    titre  : {win.title}")
        if geom is None or not geom.valid:
            print("    ERREUR : geometrie illisible\n")
            continue
        print(f"    taille : fenetre {geom.win_w}x{geom.win_h}, client {geom.client_w}x{geom.client_h}")
        if winapi.is_minimized(win.hwnd):
            print("    ATTENTION : fenetre reduite, capture impossible en l'etat\n")
            continue
        grabber = winapi.WindowGrabber(win.hwnd)
        try:
            started = time.perf_counter()
            image = grabber.grab_full()
            elapsed = (time.perf_counter() - started) * 1000.0
            if image is None:
                print(f"    CAPTURE : ECHEC ({grabber.last_error})")
            elif winapi.looks_blank(image):
                blank_count += 1
                print(f"    CAPTURE : NOIRE en {elapsed:.0f} ms (ecart-type {image.std():.2f})")
            else:
                print(f"    CAPTURE : OK en {elapsed:.0f} ms (ecart-type {image.std():.2f})")
        finally:
            grabber.close()
        print()

    if blank_count:
        print(
            f"{blank_count} fenetre(s) renvoient une capture noire.\n"
            "La detection automatique ne peut pas lire ces fenetres tant qu'elles sont masquees.\n"
            "Pistes : passer le client en mode fenetre (plutot que plein ecran exclusif),\n"
            "desactiver l'acceleration materielle du client, ou utiliser les raccourcis\n"
            "clavier (Ctrl+Alt+1..8) qui ne dependent d'aucune capture."
        )
    else:
        print("Toutes les fenetres sont capturables : la detection automatique peut fonctionner.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="dofus_focus", description=f"{APP_NAME} {__version__}")
    parser.add_argument("--diag", action="store_true", help="tester la capture des fenetres Dofus")
    parser.add_argument("--list", action="store_true", help="lister toutes les fenetres visibles")
    parser.add_argument(
        "--pattern", default=r"(?i)dofus", help="filtre de titre utilise par --diag"
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args(argv)

    try:
        if args.list:
            return cmd_list()
        if args.diag:
            return cmd_diag(args.pattern)
        from .ui import run

        return run()
    except ImportError as exc:
        return _fail_not_windows(exc)


if __name__ == "__main__":
    raise SystemExit(main())
