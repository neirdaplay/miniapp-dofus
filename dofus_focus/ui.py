"""Interface Tkinter : liste des fenetres, calibration, reglages."""

from __future__ import annotations

import base64
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import APP_NAME, winapi
from .config import AppConfig, Calibration, config_path
from .detector import RoiClassifier, signature
from .engine import FocusEngine
from .hotkeys import HotkeyManager

PREVIEW_MAX_W = 880
PREVIEW_MAX_H = 520


def _downscale(image: np.ndarray, max_w: int, max_h: int) -> Tuple[np.ndarray, int]:
    """Sous-echantillonne par pas entier (rapide, suffisant pour un apercu)."""
    h, w = image.shape[:2]
    step = 1
    while (w // step) > max_w or (h // step) > max_h:
        step += 1
    return image[::step, ::step], step


def to_photo(image: np.ndarray, master: Optional[tk.Misc] = None) -> tk.PhotoImage:
    """Convertit un tableau RGB en PhotoImage via le format PPM.

    `master` est explicite a dessein : une image creee sur un autre interpreteur
    Tk que le widget qui l'affiche donne un « image doesn't exist » a l'affichage.
    """
    image = np.ascontiguousarray(image[:, :, :3].astype(np.uint8))
    h, w = image.shape[:2]
    ppm = f"P6 {w} {h} 255\n".encode("ascii") + image.tobytes()
    try:
        return tk.PhotoImage(master=master, data=base64.b64encode(ppm).decode("ascii"))
    except tk.TclError:
        # Repli : certains builds de Tk n'acceptent le PPM que depuis un fichier.
        tmp = Path(tempfile.gettempdir()) / "dofus_focus_preview.ppm"
        tmp.write_bytes(ppm)
        return tk.PhotoImage(master=master, file=str(tmp))


class CalibrationDialog(tk.Toplevel):
    """Assistant : choisir la zone a surveiller puis enregistrer les deux etats."""

    def __init__(self, master: "App", engine: FocusEngine):
        super().__init__(master)
        self.title("Calibration de la detection de tour")
        self.transient(master)
        self.engine = engine
        self.app = master
        self.working = Calibration.from_dict(engine.config.calibration.to_dict())
        self._photo: Optional[tk.PhotoImage] = None
        self._roi_photo: Optional[tk.PhotoImage] = None
        self._preview: Optional[np.ndarray] = None
        self._scale = 1
        self._client_size = (0, 0)
        self._drag_origin: Optional[Tuple[int, int]] = None
        self._rect_id: Optional[int] = None
        self._hwnd_by_label: Dict[str, int] = {}
        self._alive = True
        self._after_id: Optional[str] = None

        self._build()
        self._refresh_sources()
        self._update_counts()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self._after_id = self.after(600, self._live_test)

    # --- Construction -------------------------------------------------------

    def _build(self) -> None:
        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)

        step1 = ttk.LabelFrame(root, text="1. Choisis une fenetre et capture un apercu", padding=8)
        step1.pack(fill="x")
        self.source = ttk.Combobox(step1, state="readonly", width=52)
        self.source.pack(side="left", padx=(0, 8))
        ttk.Button(step1, text="Rafraichir", command=self._refresh_sources).pack(side="left")
        ttk.Button(step1, text="Capturer l'apercu", command=self._capture_preview).pack(
            side="left", padx=6
        )

        step2 = ttk.LabelFrame(
            root, text="2. Trace la zone a surveiller (glisse la souris sur l'apercu)", padding=8
        )
        step2.pack(fill="both", expand=True, pady=8)
        ttk.Label(
            step2,
            text=(
                "Choisis une zone qui change nettement selon que c'est ton tour ou non, et qui est\n"
                "identique sur tous tes personnages : le bouton \"Passer le tour\" est le meilleur choix.\n"
                "Evite les zones animees (chronometre qui defile, sorts, points de vie, nom du perso)."
            ),
            justify="left",
        ).pack(anchor="w", pady=(0, 6))

        body = ttk.Frame(step2)
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, width=PREVIEW_MAX_W, height=PREVIEW_MAX_H, bg="#1e1e1e",
                                highlightthickness=1, highlightbackground="#555")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        side = ttk.Frame(body, padding=(10, 0, 0, 0))
        side.pack(side="left", fill="y")
        ttk.Label(side, text="Zone selectionnee").pack(anchor="w")
        self.roi_canvas = tk.Canvas(side, width=220, height=140, bg="#1e1e1e",
                                    highlightthickness=1, highlightbackground="#555")
        self.roi_canvas.pack(pady=4)
        self.roi_label = ttk.Label(side, text="aucune zone", width=30)
        self.roi_label.pack(anchor="w")

        step3 = ttk.LabelFrame(root, text="3. Enregistre les deux etats, en combat", padding=8)
        step3.pack(fill="x")
        ttk.Label(
            step3,
            text=(
                "Lance un combat. Quand c'est au tour du personnage selectionne ci-dessus, clique\n"
                "\"C'est mon tour\". Quand ce n'est pas son tour, clique \"Ce n'est pas mon tour\".\n"
                "2 a 3 echantillons de chaque suffisent ; tu peux en prendre sur plusieurs personnages."
            ),
            justify="left",
        ).pack(anchor="w", pady=(0, 6))
        buttons = ttk.Frame(step3)
        buttons.pack(fill="x")
        self.btn_on = ttk.Button(buttons, text="C'est mon tour", command=lambda: self._sample(True))
        self.btn_on.pack(side="left")
        self.btn_off = ttk.Button(
            buttons, text="Ce n'est pas mon tour", command=lambda: self._sample(False)
        )
        self.btn_off.pack(side="left", padx=6)
        ttk.Button(buttons, text="Tout effacer", command=self._clear_samples).pack(side="left")
        self.counts = ttk.Label(buttons, text="")
        self.counts.pack(side="left", padx=12)

        tune = ttk.Frame(step3)
        tune.pack(fill="x", pady=(8, 0))
        ttk.Label(tune, text="Tolerance").pack(side="left")
        self.threshold = tk.DoubleVar(value=self.working.threshold)
        ttk.Scale(tune, from_=0.02, to=0.40, variable=self.threshold, length=200,
                  command=lambda _v: self._on_threshold()).pack(side="left", padx=6)
        self.threshold_label = ttk.Label(tune, text="", width=8)
        self.threshold_label.pack(side="left")
        self.verdict = ttk.Label(tune, text="Test en direct : -", font=("Segoe UI", 9, "bold"))
        self.verdict.pack(side="left", padx=16)

        footer = ttk.Frame(root)
        footer.pack(fill="x", pady=(10, 0))
        ttk.Button(footer, text="Annuler", command=self._cancel).pack(side="right")
        ttk.Button(footer, text="Enregistrer", command=self._save).pack(side="right", padx=6)
        self._on_threshold()

    # --- Sources ------------------------------------------------------------

    def _refresh_sources(self) -> None:
        self.engine.discover()
        labels = []
        self._hwnd_by_label.clear()
        for win in self.engine.windows():
            label = f"{win.slot}. {win.display_name()} — {win.title}"
            labels.append(label)
            self._hwnd_by_label[label] = win.hwnd
        self.source["values"] = labels
        if labels and not self.source.get():
            self.source.current(0)
        elif self.source.get() not in labels:
            self.source.set(labels[0] if labels else "")

    def _selected_hwnd(self) -> Optional[int]:
        return self._hwnd_by_label.get(self.source.get())

    # --- Apercu -------------------------------------------------------------

    def _capture_preview(self) -> None:
        hwnd = self._selected_hwnd()
        if not hwnd:
            messagebox.showwarning(APP_NAME, "Aucune fenetre Dofus selectionnee.", parent=self)
            return
        geom = winapi.get_geometry(hwnd)
        grabber = winapi.WindowGrabber(hwnd)
        try:
            full = grabber.grab_full()
            error = grabber.last_error
        finally:
            grabber.close()
        if full is None or geom is None:
            messagebox.showerror(
                APP_NAME,
                "Capture impossible : " + (error or "raison inconnue") + "\n\n"
                "Si la fenetre est reduite, restaure-la puis reessaie.",
                parent=self,
            )
            return
        # On ne garde que la zone client : la ROI est normalisee par rapport a elle.
        client = full[
            geom.client_dy : geom.client_dy + geom.client_h,
            geom.client_dx : geom.client_dx + geom.client_w,
        ]
        if client.size == 0:
            client = full
        if winapi.looks_blank(client):
            messagebox.showwarning(
                APP_NAME,
                "La capture est entierement noire.\n\n"
                "Cette fenetre refuse d'etre capturee en arriere-plan. Mets-la au premier plan\n"
                "et recommence, ou lance le diagnostic (python -m dofus_focus --diag).",
                parent=self,
            )
        self._client_size = (geom.client_w, geom.client_h)
        small, step = _downscale(client, PREVIEW_MAX_W, PREVIEW_MAX_H)
        self._preview = client
        self._scale = step
        self._photo = to_photo(small, master=self.canvas)
        self.canvas.delete("all")
        self.canvas.config(width=small.shape[1], height=small.shape[0])
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
        self._rect_id = None
        self._draw_saved_roi()
        self._update_roi_preview()

    def _draw_saved_roi(self) -> None:
        if not self.working.has_roi() or self._client_size == (0, 0):
            return
        rx, ry, rw, rh = self.working.roi
        cw, ch = self._client_size
        x0 = rx * cw / self._scale
        y0 = ry * ch / self._scale
        x1 = (rx + rw) * cw / self._scale
        y1 = (ry + rh) * ch / self._scale
        self._rect_id = self.canvas.create_rectangle(x0, y0, x1, y1, outline="#00e676", width=2)

    # --- Selection ----------------------------------------------------------

    def _on_press(self, event) -> None:
        if self._preview is None:
            return
        self._drag_origin = (event.x, event.y)
        if self._rect_id:
            self.canvas.delete(self._rect_id)
        self._rect_id = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline="#00e676", width=2
        )

    def _on_drag(self, event) -> None:
        if self._drag_origin and self._rect_id:
            x0, y0 = self._drag_origin
            self.canvas.coords(self._rect_id, x0, y0, event.x, event.y)

    def _on_release(self, event) -> None:
        if not self._drag_origin or self._preview is None:
            return
        x0, y0 = self._drag_origin
        self._drag_origin = None
        x1, y1 = event.x, event.y
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        cw, ch = self._client_size
        if cw == 0 or ch == 0 or right - left < 3 or bottom - top < 3:
            self.roi_label.config(text="zone trop petite")
            return
        self.working.roi = (
            max(0.0, left * self._scale / cw),
            max(0.0, top * self._scale / ch),
            min(1.0, (right - left) * self._scale / cw),
            min(1.0, (bottom - top) * self._scale / ch),
        )
        # Changer de zone invalide les empreintes deja prises.
        if self.working.on_samples or self.working.off_samples:
            self.working.on_samples.clear()
            self.working.off_samples.clear()
            self._update_counts()
        self._update_roi_preview()

    def _update_roi_preview(self) -> None:
        cw, ch = self._client_size
        if self._preview is None or not self.working.has_roi() or cw == 0:
            self.roi_label.config(text="aucune zone")
            return
        rx, ry, rw, rh = self.working.roi
        x, y = int(rx * cw), int(ry * ch)
        w, h = max(1, int(rw * cw)), max(1, int(rh * ch))
        crop = self._preview[y : y + h, x : x + w]
        self.roi_label.config(text=f"{w} x {h} px  (x={x}, y={y})")
        if crop.size == 0:
            return
        zoom = max(1, min(220 // max(1, crop.shape[1]), 140 // max(1, crop.shape[0])))
        if zoom > 1:
            crop = np.repeat(np.repeat(crop, zoom, axis=0), zoom, axis=1)
        else:
            crop, _ = _downscale(crop, 220, 140)
        self._roi_photo = to_photo(crop, master=self.roi_canvas)
        self.roi_canvas.delete("all")
        self.roi_canvas.create_image(110, 70, anchor="center", image=self._roi_photo)

    # --- Echantillons -------------------------------------------------------

    def _grab_signature(self) -> Optional[np.ndarray]:
        hwnd = self._selected_hwnd()
        if not hwnd or not self.working.has_roi():
            messagebox.showwarning(
                APP_NAME, "Selectionne d'abord une fenetre et trace une zone.", parent=self
            )
            return None
        image, status = self.engine.capture_roi(hwnd, self.working.roi)
        if image is None:
            messagebox.showerror(APP_NAME, f"Capture impossible ({status}).", parent=self)
            return None
        return signature(image, self.working.grid)

    def _sample(self, is_on: bool) -> None:
        sig = self._grab_signature()
        if sig is None:
            return
        target = self.working.on_samples if is_on else self.working.off_samples
        target.append([float(v) for v in sig])
        self._update_counts()
        self._update_roi_preview()

    def _clear_samples(self) -> None:
        self.working.on_samples.clear()
        self.working.off_samples.clear()
        self._update_counts()

    def _update_counts(self) -> None:
        self.counts.config(
            text=f"mon tour : {len(self.working.on_samples)}   |   "
            f"pas mon tour : {len(self.working.off_samples)}"
        )

    def _on_threshold(self) -> None:
        self.working.threshold = round(float(self.threshold.get()), 3)
        self.threshold_label.config(text=f"{self.working.threshold:.3f}")

    # --- Test en direct -----------------------------------------------------

    def _live_test(self) -> None:
        if not self._alive:
            return
        hwnd = self._selected_hwnd()
        if hwnd and self.working.is_ready():
            image, status = self.engine.capture_roi(hwnd, self.working.roi)
            if image is None:
                self.verdict.config(text=f"Test en direct : {status}", foreground="#b71c1c")
            else:
                verdict = RoiClassifier(self.working).evaluate(image)
                label = "MON TOUR" if verdict.is_on else "pas mon tour"
                # La marge dit si la zone choisie est un bon choix : une marge
                # faible = detection qui basculera au moindre bruit de capture.
                if verdict.confidence >= 0.6:
                    quality, color = "zone fiable", "#1b5e20"
                elif verdict.confidence >= 0.3:
                    quality, color = "zone limite", "#e65100"
                else:
                    quality, color = "zone trop peu contrastee", "#b71c1c"
                self.verdict.config(
                    text=f"Test en direct : {label}  —  marge {verdict.confidence:.0%} ({quality})",
                    foreground=color,
                )
        elif hwnd:
            self.verdict.config(
                text="Test en direct : en attente d'echantillons", foreground="#37474f"
            )
        self._after_id = self.after(700, self._live_test)

    # --- Sortie -------------------------------------------------------------

    def _save(self) -> None:
        if not self.working.is_ready():
            messagebox.showwarning(
                APP_NAME,
                "Il manque la zone a surveiller ou au moins un echantillon \"c'est mon tour\".",
                parent=self,
            )
            return
        if not self.working.off_samples:
            proceed = messagebox.askyesno(
                APP_NAME,
                "Aucun echantillon \"pas mon tour\" enregistre.\n\n"
                "La detection fonctionnera mais sera plus sujette aux faux positifs.\n"
                "Enregistrer quand meme ?",
                parent=self,
            )
            if not proceed:
                return
        self.engine.config.calibration = self.working
        self.app.on_calibration_saved()
        self._close()

    def _cancel(self) -> None:
        self._close()

    def _close(self) -> None:
        self._alive = False
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        self.app.on_calibration_closed()
        self.destroy()


class App(tk.Tk):
    def __init__(self, config: AppConfig):
        super().__init__()
        self.config_data = config
        self.engine = FocusEngine(config)
        self.hotkeys = HotkeyManager()
        self._known_keys: List[str] = []
        self._log_len = 0
        self._auto_before_dialog = config.auto_switch
        self._after_id: Optional[str] = None

        self.title(APP_NAME)
        self.geometry("900x620")
        self.minsize(780, 560)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build()
        self._apply_topmost()
        self.engine.start()
        self._setup_hotkeys()
        self._tick()

    # --- Construction -------------------------------------------------------

    def _build(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        header = ttk.Frame(self, padding=(10, 10, 10, 4))
        header.pack(fill="x")
        self.auto_var = tk.BooleanVar(value=self.config_data.auto_switch)
        self.toggle = ttk.Checkbutton(
            header,
            text="Auto-focus actif",
            variable=self.auto_var,
            command=self._on_toggle_auto,
            style="Toolbutton",
        )
        self.toggle.pack(side="left")
        self.status = ttk.Label(header, text="")
        self.status.pack(side="left", padx=14)
        ttk.Button(header, text="Calibrer...", command=self._open_calibration).pack(side="right")
        ttk.Button(header, text="Rafraichir", command=self.engine.discover).pack(
            side="right", padx=6
        )

        notebook = ttk.Notebook(self, padding=6)
        notebook.pack(fill="both", expand=True)
        notebook.add(self._build_windows_tab(notebook), text="Personnages")
        notebook.add(self._build_settings_tab(notebook), text="Reglages")

        self.banner = ttk.Label(self, text="", padding=(10, 4), foreground="#b71c1c")
        self.banner.pack(fill="x")

    def _build_windows_tab(self, parent) -> ttk.Frame:
        frame = ttk.Frame(parent, padding=6)
        columns = ("slot", "nom", "etat", "ecart", "suivi", "titre")
        self.tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "slot": ("#", 36),
            "nom": ("Personnage", 150),
            "etat": ("Detection", 130),
            "ecart": ("Ecart", 110),
            "suivi": ("Suivi", 60),
            "titre": ("Fenetre", 260),
        }
        for col, (label, width) in headings.items():
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, anchor="w", stretch=(col == "titre"))
        self.tree.tag_configure("holder", background="#c8e6c9")
        self.tree.tag_configure("off", foreground="#9e9e9e")
        self.tree.pack(fill="both", expand=True, side="top")
        self.tree.bind("<Double-1>", lambda _e: self._rename_selected())

        actions = ttk.Frame(frame, padding=(0, 8, 0, 0))
        actions.pack(fill="x")
        ttk.Button(actions, text="Renommer", command=self._rename_selected).pack(side="left")
        ttk.Button(actions, text="Activer / desactiver le suivi", command=self._toggle_selected).pack(
            side="left", padx=6
        )
        ttk.Button(actions, text="Tester la bascule", command=self._focus_selected).pack(side="left")

        ttk.Label(frame, text="Journal", padding=(0, 8, 0, 2)).pack(anchor="w")
        self.log = tk.Text(frame, height=7, state="disabled", wrap="none",
                           background="#fafafa", relief="solid", borderwidth=1)
        self.log.pack(fill="x")
        return frame

    def _build_settings_tab(self, parent) -> ttk.Frame:
        frame = ttk.Frame(parent, padding=10)
        cfg = self.config_data

        detection = ttk.LabelFrame(frame, text="Detection", padding=8)
        detection.pack(fill="x")

        self.threshold_var = tk.DoubleVar(value=cfg.calibration.threshold)
        self._slider(
            detection, 0, "Tolerance", self.threshold_var, 0.02, 0.40,
            "Plus haut = detecte plus facilement, mais risque de faux positifs.",
        )
        self.poll_var = tk.DoubleVar(value=cfg.poll_interval)
        self._slider(
            detection, 1, "Cadence (s)", self.poll_var, 0.10, 1.50,
            "Delai entre deux verifications. 0,35 s est un bon compromis a 8 clients.",
        )
        # DoubleVar meme pour un entier : ttk.Scale ecrit des flottants dans la
        # variable, ce qui ferait echouer IntVar.get().
        self.confirm_var = tk.DoubleVar(value=cfg.confirm_frames)
        self._slider(
            detection, 2, "Confirmations", self.confirm_var, 1, 6,
            "Nombre de mesures identiques exigees avant de basculer (anti-rebond).",
            integer=True,
        )
        self.interval_var = tk.DoubleVar(value=cfg.min_switch_interval)
        self._slider(
            detection, 3, "Delai mini entre bascules (s)", self.interval_var, 0.0, 5.0, "",
        )

        behaviour = ttk.LabelFrame(frame, text="Comportement", padding=8)
        behaviour.pack(fill="x", pady=8)
        self.hotkeys_var = tk.BooleanVar(value=cfg.hotkeys_enabled)
        ttk.Checkbutton(
            behaviour, text="Raccourcis clavier globaux", variable=self.hotkeys_var
        ).grid(row=0, column=0, sticky="w")
        self.alt_var = tk.BooleanVar(value=cfg.use_alt_trick)
        ttk.Checkbutton(
            behaviour,
            text="Autoriser l'astuce ALT (bascule plus fiable, simule un appui sur ALT)",
            variable=self.alt_var,
        ).grid(row=1, column=0, sticky="w")
        self.topmost_var = tk.BooleanVar(value=cfg.always_on_top)
        ttk.Checkbutton(
            behaviour, text="Garder cette fenetre au premier plan", variable=self.topmost_var,
            command=self._apply_topmost,
        ).grid(row=2, column=0, sticky="w")

        filtre = ttk.LabelFrame(frame, text="Fenetres surveillees", padding=8)
        filtre.pack(fill="x")
        ttk.Label(filtre, text="Filtre sur le titre (expression reguliere)").grid(
            row=0, column=0, sticky="w"
        )
        self.pattern_var = tk.StringVar(value=cfg.title_pattern)
        ttk.Entry(filtre, textvariable=self.pattern_var, width=40).grid(row=0, column=1, padx=8)

        keys = ttk.LabelFrame(frame, text="Raccourcis", padding=8)
        keys.pack(fill="x", pady=8)
        ttk.Label(
            keys,
            justify="left",
            text=(
                f"{cfg.hotkeys.get('toggle_auto')} : activer / mettre en pause l'auto-focus\n"
                f"{cfg.hotkeys.get('slot_1')} ... {cfg.hotkeys.get('slot_8')} : aller directement sur un personnage\n"
                f"{cfg.hotkeys.get('prev')} / {cfg.hotkeys.get('next')} : personnage precedent / suivant"
            ),
        ).pack(anchor="w")

        footer = ttk.Frame(frame)
        footer.pack(fill="x", pady=8)
        ttk.Button(footer, text="Appliquer et enregistrer", command=self._apply_settings).pack(
            side="left"
        )
        ttk.Label(footer, text=f"Configuration : {config_path()}", foreground="#616161").pack(
            side="left", padx=12
        )
        return frame

    def _slider(self, parent, row, label, var, lo, hi, help_text, integer: bool = False) -> None:
        ttk.Label(parent, text=label, width=28).grid(row=row, column=0, sticky="w", pady=3)
        ttk.Scale(parent, from_=lo, to=hi, variable=var, length=220, orient="horizontal").grid(
            row=row, column=1, sticky="w"
        )
        value = ttk.Label(parent, width=6)
        value.grid(row=row, column=2, padx=6)

        def sync(*_args):
            try:
                current = float(var.get())
            except (tk.TclError, ValueError):
                return
            value.config(text=str(int(round(current))) if integer else f"{current:.2f}")

        var.trace_add("write", sync)
        sync()
        if help_text:
            ttk.Label(parent, text=help_text, foreground="#616161").grid(
                row=row, column=3, sticky="w"
            )

    # --- Actions ------------------------------------------------------------

    def _apply_topmost(self) -> None:
        self.config_data.always_on_top = bool(self.topmost_var.get())
        self.attributes("-topmost", self.config_data.always_on_top)

    def _on_toggle_auto(self) -> None:
        self.engine.set_auto(bool(self.auto_var.get()))

    def _apply_settings(self) -> None:
        cfg = self.config_data
        cfg.calibration.threshold = round(float(self.threshold_var.get()), 3)
        cfg.poll_interval = round(float(self.poll_var.get()), 2)
        cfg.confirm_frames = max(1, int(round(float(self.confirm_var.get()))))
        cfg.min_switch_interval = round(float(self.interval_var.get()), 2)
        cfg.use_alt_trick = bool(self.alt_var.get())
        cfg.always_on_top = bool(self.topmost_var.get())
        cfg.title_pattern = self.pattern_var.get().strip() or r"(?i)dofus"
        hotkeys_changed = cfg.hotkeys_enabled != bool(self.hotkeys_var.get())
        cfg.hotkeys_enabled = bool(self.hotkeys_var.get())
        self._apply_topmost()
        if hotkeys_changed:
            self.hotkeys.stop()
            self._setup_hotkeys()
        self.engine.discover()
        self._save_config()
        self.engine.log("Reglages appliques.")

    def _save_config(self) -> None:
        try:
            self.config_data.save()
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Enregistrement impossible : {exc}", parent=self)

    def _selected_key(self) -> Optional[str]:
        selection = self.tree.selection()
        return selection[0] if selection else None

    def _rename_selected(self) -> None:
        key = self._selected_key()
        if not key:
            return
        current = self.config_data.window_names.get(key, "")
        name = simpledialog.askstring(
            APP_NAME, "Nom du personnage :", initialvalue=current, parent=self
        )
        if name is None:
            return
        self.engine.rename_window(key, name)
        self._save_config()

    def _toggle_selected(self) -> None:
        key = self._selected_key()
        if not key:
            return
        current = key not in set(self.config_data.disabled_keys)
        self.engine.set_window_enabled(key, not current)
        self._save_config()

    def _focus_selected(self) -> None:
        key = self._selected_key()
        if key:
            self.engine.focus_key(key)

    def _open_calibration(self) -> None:
        self._auto_before_dialog = self.config_data.auto_switch
        # Pendant la calibration on ne veut pas se faire voler le focus.
        self.engine.set_auto(False)
        self.auto_var.set(False)
        CalibrationDialog(self, self.engine)

    def on_calibration_saved(self) -> None:
        self._save_config()
        self.engine.log("Calibration enregistree.")

    def on_calibration_closed(self) -> None:
        self.engine.set_auto(self._auto_before_dialog)
        self.auto_var.set(self._auto_before_dialog)
        if hasattr(self, "threshold_var"):
            self.threshold_var.set(self.config_data.calibration.threshold)

    # --- Raccourcis ---------------------------------------------------------

    def _setup_hotkeys(self) -> None:
        if not self.config_data.hotkeys_enabled:
            return
        keys = self.config_data.hotkeys
        self.hotkeys.bind("toggle_auto", keys.get("toggle_auto", "ctrl+alt+p"), self._hotkey_toggle)
        self.hotkeys.bind("next", keys.get("next", "ctrl+alt+right"),
                          lambda: self.engine.focus_relative(1))
        self.hotkeys.bind("prev", keys.get("prev", "ctrl+alt+left"),
                          lambda: self.engine.focus_relative(-1))
        for slot in range(1, 9):
            spec = keys.get(f"slot_{slot}")
            if spec:
                self.hotkeys.bind(f"slot_{slot}", spec,
                                  lambda s=slot: self.engine.focus_slot(s))
        self.hotkeys.start()
        if self.hotkeys.failures:
            self.engine.log("Raccourcis non enregistres : " + " ; ".join(self.hotkeys.failures))

    def _hotkey_toggle(self) -> None:
        state = self.engine.toggle_auto()
        self.auto_var.set(state)

    # --- Boucle d'affichage -------------------------------------------------

    def _tick(self) -> None:
        snap = self.engine.snapshot()
        keys = [w.key for w in snap.windows]
        if keys != self._known_keys:
            self.tree.delete(*self.tree.get_children())
            for win in snap.windows:
                self.tree.insert("", "end", iid=win.key, values=("", "", "", "", "", ""))
            self._known_keys = keys

        for win in snap.windows:
            if win.d_on == float("inf"):
                ecart = "-"
            else:
                other = "-" if win.d_off == float("inf") else f"{win.d_off:.3f}"
                ecart = f"{win.d_on:.3f} / {other}"
            state = "C'EST SON TOUR" if win.is_holder else ("detecte" if win.stable_on else win.status)
            values = (
                win.slot,
                win.display_name(),
                state,
                ecart,
                "oui" if win.enabled else "non",
                win.title,
            )
            for col, value in zip(("slot", "nom", "etat", "ecart", "suivi", "titre"), values):
                if self.tree.exists(win.key):
                    self.tree.set(win.key, col, value)
            if self.tree.exists(win.key):
                tags = []
                if win.is_holder:
                    tags.append("holder")
                elif not win.enabled:
                    tags.append("off")
                self.tree.item(win.key, tags=tags)

        holder = next((w for w in snap.windows if w.is_holder), None)
        parts = [f"{len(snap.windows)} fenetre(s)"]
        parts.append(f"tour de : {holder.display_name()}" if holder else "aucun tour detecte")
        parts.append(f"cycle {snap.sweep_ms:.0f} ms")
        self.status.config(text="   |   ".join(parts))

        if not snap.calibrated:
            self.banner.config(
                text="Pas encore calibre : clique sur \"Calibrer...\" pour indiquer la zone "
                     "qui signale ton tour.",
                foreground="#b71c1c",
            )
        elif not snap.windows:
            self.banner.config(
                text="Aucune fenetre Dofus detectee. Verifie le filtre de titre dans Reglages.",
                foreground="#b71c1c",
            )
        else:
            self.banner.config(text="", foreground="#1b5e20")

        if len(snap.log) != self._log_len:
            self._log_len = len(snap.log)
            self.log.config(state="normal")
            self.log.delete("1.0", "end")
            for timestamp, message in snap.log:
                stamp = time.strftime("%H:%M:%S", time.localtime(timestamp))
                self.log.insert("end", f"{stamp}  {message}\n")
            self.log.see("end")
            self.log.config(state="disabled")

        self._after_id = self.after(300, self._tick)

    # --- Fermeture ----------------------------------------------------------

    def _on_close(self) -> None:
        # Annule le rafraichissement en attente : sans ca, Tk tente d'executer
        # le rappel apres la destruction des widgets et affiche une erreur.
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        try:
            self._save_config()
        finally:
            self.hotkeys.stop()
            self.engine.stop()
            self.destroy()


def run() -> int:
    winapi.enable_dpi_awareness()
    winapi.relax_foreground_lock()
    config = AppConfig.load()
    app = App(config)
    app.mainloop()
    return 0
