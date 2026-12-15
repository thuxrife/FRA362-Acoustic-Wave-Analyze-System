"""
Blockage Assessment G5 — Local Python Desktop Application
=========================================================
Self-contained desktop demo application under `app/`.
Run from repository root:
    .venv\\Scripts\\python.exe app\\main.py

Features:
  - Analyze Model selector loading all exported models from `app/models/registry.json`
    (switching models re-runs inference instantaneously on the active session)
  - Conditional Sediment Type selector (`Clay / Leaf / Stone`) for `Set B` & `By-Sediment` models
  - Live Test with full Mic/Speaker selection, Rescan Devices, Repeats (1-10), Run Test,
    and Record Baseline (44.1 kHz full-duplex via `sounddevice`, saved strictly in `app/sessions/`)
  - Post-Processing File Session supporting both `.csv` and `.wav` inputs
  - Real-time Matplotlib visualization matching the Blockage Assessment G5 mockup:
      Top: ToF Pipe Diagram (0.0 m -> 2.0 m) with dynamic red `X`
      Bottom-Left: 5-Level Blockage (%) display (`0%`, `25%`, `50%`, `75%`, `100%`)
      Bottom-Right: Dynamic Cross-Sectional Area circular fill
"""

from __future__ import annotations

import argparse
import math
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import matplotlib
import numpy as np

# Ensure repository root is importable when launched as `python app/main.py`
APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.acoustic_engine import (  # noqa: E402
    ALL_LEVELS,
    DEFAULT_BASELINE_CSV,
    extract_features_from_df,
    list_audio_devices,
    load_input_file_to_df,
    load_model_registry,
    precompute_baseline_stats,
    record_live_session,
    run_inference,
)


def solve_circle_chord_y(area_fraction: float) -> float:
    """
    Solve for normalized chord height y in [-1, 1] of a unit circle (R = 1)
    such that the lower circular segment has area fraction `p = area_fraction` in [0, 1].
    Using (theta - sin(theta)) / (2*pi) = p, y = -cos(theta/2).
    """
    p = max(0.0, min(1.0, float(area_fraction)))
    if p <= 0.0:
        return -1.0
    if p >= 1.0:
        return 1.0
    lo, hi = 0.0, 2.0 * math.pi
    target = 2.0 * math.pi * p
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if (mid - math.sin(mid)) < target:
            lo = mid
        else:
            hi = mid
    theta = 0.5 * (lo + hi)
    return -math.cos(0.5 * theta)


def draw_assessment_figure(
    fig,
    result: dict[str, Any] | None,
    model_label: str = "",
    pipe_length_m: float = 2.4,
    pipe_id_mm: float = 90.0,
) -> None:
    """Render the 3-panel Blockage Assessment G5 visual onto a Matplotlib Figure."""
    fig.clear()
    fig.patch.set_facecolor("white")

    pipe_len = max(0.5, float(pipe_length_m))
    pipe_id = max(10.0, float(pipe_id_mm))

    # -------------------------------------------------------------------------
    # 1. TOP PANEL: ToF Pipe Diagram (0.0 m -> L m)
    # -------------------------------------------------------------------------
    ax_tof = fig.add_axes([0.04, 0.50, 0.92, 0.44])
    ax_tof.set_facecolor("white")
    pad_l = 0.175 * pipe_len
    pad_r = 0.15 * pipe_len
    ax_tof.set_xlim(-pad_l, pipe_len + pad_r)
    ax_tof.set_ylim(-0.55, 1.15)
    ax_tof.axis("off")

    ax_tof.text(-0.14 * pipe_len, 1.04, "ToF", fontsize=14, fontweight="bold", color="#111111", va="top")

    # Pipe geometry (x from 0.0 to pipe_len, y from -0.22 to +0.22)
    y_bot, y_top = -0.22, 0.22

    # Top & bottom pipe walls
    ax_tof.plot([0.0, pipe_len], [y_top, y_top], color="#111111", lw=1.8)
    ax_tof.plot([0.0, pipe_len], [y_bot, y_bot], color="#111111", lw=1.8)

    # Left & right circular pipe ends (ellipses scaled proportionally to pipe_len)
    t_ang = np.linspace(0, 2 * np.pi, 120)
    rx, ry = 0.065 * pipe_len, 0.22
    for x_end in (0.0, pipe_len):
        ax_tof.plot(x_end + rx * np.cos(t_ang), ry * np.sin(t_ang), color="#111111", lw=1.5)
        ax_tof.plot([x_end - rx, x_end + rx], [0.0, 0.0], color="#444444", lw=0.9, ls=":")
        ax_tof.plot([x_end, x_end], [y_bot, y_top], color="#444444", lw=0.9, ls=":")

    # Coordinate triad {0}
    x_tri = -0.13 * pipe_len
    ax_tof.annotate("", xy=(x_tri + 0.08 * pipe_len, 0.34), xytext=(x_tri, 0.34),
                    arrowprops=dict(arrowstyle="->", color="#C62828", lw=1.6))
    ax_tof.annotate("", xy=(x_tri, 0.58), xytext=(x_tri, 0.34),
                    arrowprops=dict(arrowstyle="->", color="#1565C0", lw=1.6))
    ax_tof.text(x_tri + 0.09 * pipe_len, 0.34, r"$x_0$", fontsize=9.5, color="#111111", va="center")
    ax_tof.text(x_tri, 0.62, r"$z_0$", fontsize=9.5, color="#111111", ha="center")
    ax_tof.text(x_tri + 0.025 * pipe_len, 0.43, r"$\{0\}$", fontsize=9.5, color="#111111")

    # Speaker & Microphone schematic icons at x = 0.0 m
    ax_tof.plot([-0.12 * pipe_len, 0.02 * pipe_len], [0.08, 0.08], color="#616161", lw=4.0, solid_capstyle="round")
    ax_tof.plot([-0.12 * pipe_len, -0.05 * pipe_len], [0.08, 0.08], color="#9E9E9E", lw=2.0, solid_capstyle="round")
    spk_w = 0.06 * pipe_len
    spk_rect = matplotlib.patches.FancyBboxPatch(
        (-0.5 * spk_w, -0.17), spk_w, 0.13, boxstyle="round,pad=0.01", facecolor="#212121", edgecolor="#111111"
    )
    ax_tof.add_patch(spk_rect)
    ax_tof.scatter([0.0], [-0.105], s=28, color="#BDBDBD", zorder=5)

    # Full pipe dimension bar L
    ax_tof.plot([0.0, 0.0], [y_top, 0.90], color="#444444", lw=1.0, ls=":")
    ax_tof.plot([pipe_len, pipe_len], [y_top, 0.90], color="#444444", lw=1.0, ls=":")
    ax_tof.annotate("", xy=(pipe_len, 0.85), xytext=(0.0, 0.85),
                    arrowprops=dict(arrowstyle="<->", color="#111111", lw=1.3))
    ax_tof.text(0.5 * pipe_len, 0.91, rf"$L = {pipe_len:.2f}\ \mathrm{{m}}$", fontsize=11.5, fontweight="bold", ha="center", color="#111111")

    # Bottom axis reference labels
    ax_tof.text(0.0, -0.36, "0.0 m", fontsize=11, ha="center", color="#222222")
    ax_tof.text(pipe_len, -0.36, f"{pipe_len:.2f} m", fontsize=11, ha="center", color="#222222")

    # Dynamic Obstacle Marker (Red X) or Empty Pipe Badge
    if result is None:
        ax_tof.text(0.5 * pipe_len, 0.0, "Ready — Run Live Test or Load File Session",
                    fontsize=11, color="#757575", ha="center", va="center", style="italic")
    elif result.get("is_empty_pipe"):
        ax_tof.text(0.5 * pipe_len, 0.0, "CLEAR PIPE (0% BLOCKAGE)",
                    fontsize=12.5, fontweight="bold", color="#2E7D32", ha="center", va="center",
                    bbox=dict(boxstyle="round,pad=0.35", facecolor="#E8F5E9", edgecolor="#2E7D32", lw=1.4))
    else:
        tof_m = float(result.get("tof_m", 0.0))
        x_draw = max(0.08 * pipe_len, min(0.92 * pipe_len, tof_m))
        ax_tof.text(x_draw, 0.0, "X", fontsize=28, fontweight="bold", color="#C62828", ha="center", va="center", zorder=6)
        ax_tof.plot([x_draw, x_draw], [y_top, 0.64], color="#444444", lw=1.0, ls=":")
        ax_tof.annotate("", xy=(x_draw, 0.58), xytext=(0.0, 0.58),
                        arrowprops=dict(arrowstyle="<->", color="#111111", lw=1.3))
        ax_tof.text(0.5 * x_draw, 0.64, rf"$x_s = {tof_m:.2f}\ \mathrm{{m}}$",
                    fontsize=11.5, fontweight="bold", ha="center", color="#C62828")
        ax_tof.text(x_draw, -0.36, f"{tof_m:.2f} m", fontsize=11.5, fontweight="bold", ha="center", color="#C62828")

    # -------------------------------------------------------------------------
    # 2. BOTTOM-LEFT PANEL: Single-Row Blockage (%) Readout
    # -------------------------------------------------------------------------
    ax_blk = fig.add_axes([0.04, 0.04, 0.45, 0.43])
    ax_blk.set_facecolor("white")
    ax_blk.set_xlim(0.0, 1.0)
    ax_blk.set_ylim(0.0, 1.0)
    ax_blk.axis("off")

    ax_blk.text(0.02, 0.94, "Blockage (%)", fontsize=14, fontweight="bold", color="#111111", va="top")

    level_colors = {
        "0%": "#2E7D32",
        "25%": "#D97706",
        "50%": "#C62828",
        "75%": "#B71C1C",
        "100%": "#8E0000",
    }
    level_bg = {
        "0%": "#E8F5E9",
        "25%": "#FFF3E0",
        "50%": "#FFEBEE",
        "75%": "#FFEBEE",
        "100%": "#FFCDD2",
    }

    if result is None:
        ax_blk.text(0.04, 0.54, "—", fontsize=34, fontweight="bold", color="#9E9E9E", va="center")
    else:
        pred_lvl = str(result.get("predicted_level", "0%"))
        pct_num = float(result.get("predicted_pct", 0.0))
        col = level_colors.get(pred_lvl, "#C62828")
        bg = level_bg.get(pred_lvl, "#FFEBEE")

        main_val = f"{pct_num:.1f}%" if (result.get("task") == "regression" and not result.get("is_empty_pipe")) else pred_lvl
        pill = matplotlib.patches.FancyBboxPatch(
            (0.02, 0.36), 0.88, 0.38,
            boxstyle="round,pad=0.02",
            facecolor=bg,
            edgecolor=col,
            linewidth=2.0,
        )
        ax_blk.add_patch(pill)
        ax_blk.text(0.46, 0.55, main_val, fontsize=34, fontweight="bold", color=col, ha="center", va="center")

        if result.get("is_empty_pipe"):
            sub_txt = "Clear Pipe (Empty-Pipe Gate)"
        elif result.get("task") == "regression":
            sub_txt = f"Nearest Level: {pred_lvl}"
        else:
            prob_str = result.get("level_scores", {}).get(pred_lvl, "")
            sub_txt = f"Confidence: {prob_str}" if prob_str else "Classification"
        ax_blk.text(0.46, 0.25, sub_txt, fontsize=10.5, fontweight="bold", color="#444444", ha="center", va="center")

    if model_label:
        ax_blk.text(0.02, 0.03, f"Model: {model_label}", fontsize=8.5, color="#616161", va="bottom")

    # -------------------------------------------------------------------------
    # 3. BOTTOM-RIGHT PANEL: Cross-Sectional Area Circle
    # -------------------------------------------------------------------------
    ax_area = fig.add_axes([0.52, 0.04, 0.44, 0.43])
    ax_area.set_facecolor("white")
    ax_area.set_aspect("equal", adjustable="box")
    ax_area.set_xlim(-1.25, 1.25)
    ax_area.set_ylim(-1.18, 1.38)
    ax_area.axis("off")

    ax_area.text(0.0, 1.26, f"Cross-Sectional Area (ID = {pipe_id:.0f} mm)", fontsize=12.8, fontweight="bold", color="#111111", ha="center", va="center")

    theta = np.linspace(0, 2 * np.pi, 240)
    cx, cy = np.cos(theta), np.sin(theta)

    pct_val = float(result.get("predicted_pct", 0.0)) if result else 0.0
    disp_lvl = result.get("predicted_level", "—") if result else "—"
    fill_color = "#C62828" if pct_val >= 50 else ("#D97706" if pct_val >= 25 else "#2E7D32")
    fill_tint = "#FFEBEE" if pct_val >= 50 else ("#FFF3E0" if pct_val >= 25 else "#E8F5E9")

    if result is not None and pct_val > 0.0:
        y_chord = solve_circle_chord_y(pct_val / 100.0)
        # Fill lower segment of circle (y <= y_chord)
        mask = cy <= y_chord
        if np.any(mask):
            # Build ordered polygon along the lower arc + chord
            x_edge = math.sqrt(max(0.0, 1.0 - y_chord * y_chord))
            a_right = math.atan2(y_chord, x_edge)
            a_left = math.atan2(y_chord, -x_edge)
            # Sweep clockwise from right intersection through bottom (-pi/2) to left intersection
            if a_left < a_right:
                a_left += 2.0 * math.pi
            arc_angles = np.linspace(a_right, a_left - 2.0 * math.pi, 160)
            ax_area.fill(np.cos(arc_angles), np.sin(arc_angles), facecolor=fill_tint, edgecolor="none", zorder=2)
            ax_area.plot([-x_edge, x_edge], [y_chord, y_chord], color="#111111", lw=1.8, zorder=4)

        # Position label cleanly inside filled region (or center if very small)
        y_text = max(-0.62, min(0.0, 0.5 * (y_chord - 1.0))) if pct_val >= 20 else 0.0
        txt_str = f"{pct_val:.0f}%" if result.get("task") == "regression" else disp_lvl
        ax_area.text(0.0, y_text, txt_str, fontsize=24, fontweight="bold", color=fill_color, ha="center", va="center", zorder=5)
    else:
        txt_str = "0%" if (result is not None) else "—"
        ax_area.text(0.0, 0.0, txt_str, fontsize=24, fontweight="bold",
                     color="#2E7D32" if result is not None else "#9E9E9E", ha="center", va="center", zorder=5)

    # Outer pipe circle outline
    ax_area.plot(cx, cy, color="#111111", lw=2.0, zorder=6)


class BlockageAssessmentApp:
    """Tkinter + Matplotlib Desktop Application for Blockage Assessment G5."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Blockage Assessment G5 — FRA362 Acoustic Wave Analyzer")
        self.root.geometry("1260x720")
        self.root.minsize(1060, 620)
        self.root.configure(bg="#F5F6FA")

        # Application state
        self.registry: list[dict[str, Any]] = load_model_registry()
        self.base_stats: dict[str, Any] | None = None
        self.baseline_path: Path | None = None
        self.current_features: dict[str, float] | None = None
        self.current_source_label: str = "None"
        self.current_result: dict[str, Any] | None = None
        self.mic_devices: list[tuple[int, str]] = []
        self.spk_devices: list[tuple[int, str]] = []
        self.is_busy: bool = False

        self._build_ui()
        self._load_default_baseline()
        self._refresh_audio_devices(rescan=False)
        self._redraw_canvas()

    def _build_ui(self) -> None:
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Sidebar.TFrame", background="#FFFFFF")
        style.configure("Section.TLabel", background="#FFFFFF", foreground="#111111", font=("Segoe UI", 11, "bold"))
        style.configure("Sub.TLabel", background="#FFFFFF", foreground="#444444", font=("Segoe UI", 9))
        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"), padding=6)
        style.configure("Secondary.TButton", font=("Segoe UI", 9), padding=4)

        # Main horizontal container
        main_pane = tk.Frame(self.root, bg="#F5F6FA")
        main_pane.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        # --- LEFT SIDEBAR (Blockage Assessment G5) ---
        sidebar = tk.Frame(main_pane, bg="#FFFFFF", width=335, highlightbackground="#CCCCCC", highlightthickness=1)
        sidebar.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        sidebar.pack_propagate(False)

        tk.Label(sidebar, text="Blockage Assessment G5", bg="#FFFFFF", fg="#111111",
                 font=("Segoe UI", 14, "bold")).pack(pady=(16, 12), padx=14)

        # 1. Analyze Model Section
        tk.Label(sidebar, text="Analyze Model", bg="#FFFFFF", fg="#111111",
                 font=("Segoe UI", 11, "bold"), anchor="w").pack(fill=tk.X, padx=16)

        self.model_var = tk.StringVar()
        model_names = [m["display_name"] for m in self.registry] if self.registry else ["[No exported models found]"]
        self.cmb_model = ttk.Combobox(sidebar, textvariable=self.model_var, values=model_names, state="readonly", font=("Segoe UI", 9))
        self.cmb_model.pack(fill=tk.X, padx=16, pady=(4, 4))
        self.cmb_model.current(0)
        self.cmb_model.bind("<<ComboboxSelected>>", self._on_model_changed)

        self.lbl_model_info = tk.Label(sidebar, text="", bg="#FFFFFF", fg="#555555",
                                       font=("Segoe UI", 8), anchor="w", justify=tk.LEFT, wraplength=295)
        self.lbl_model_info.pack(fill=tk.X, padx=16, pady=(0, 6))

        # Conditional Sediment selector (hidden unless Set B / By-Sediment is selected)
        self.sed_row = tk.Frame(sidebar, bg="#FFFFFF")
        tk.Label(self.sed_row, text="Sediment (Set B):", bg="#FFFFFF", fg="#444444", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.sed_var = tk.StringVar(value="Clay")
        self.cmb_sed = ttk.Combobox(self.sed_row, textvariable=self.sed_var, values=["Clay", "Leaf", "Stone"],
                                    state="readonly", width=12, font=("Segoe UI", 9))
        self.cmb_sed.pack(side=tk.RIGHT)
        self.cmb_sed.bind("<<ComboboxSelected>>", lambda _e: self._rerun_inference_if_loaded())

        self.sep_model = ttk.Separator(sidebar, orient=tk.HORIZONTAL)
        self.sep_model.pack(fill=tk.X, padx=16, pady=6)

        # 1b. Pipe Parameters (L & ID for physical scaling)
        tk.Label(sidebar, text="Pipe Parameters", bg="#FFFFFF", fg="#111111",
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(fill=tk.X, padx=16)

        pipe_row = tk.Frame(sidebar, bg="#FFFFFF")
        pipe_row.pack(fill=tk.X, padx=16, pady=(4, 2))
        tk.Label(pipe_row, text="L (m):", bg="#FFFFFF", fg="#444444", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.pipe_l_var = tk.StringVar(value="2.40")
        ent_l = ttk.Entry(pipe_row, textvariable=self.pipe_l_var, width=6, font=("Segoe UI", 9))
        ent_l.pack(side=tk.LEFT, padx=(4, 12))

        tk.Label(pipe_row, text="ID (mm):", bg="#FFFFFF", fg="#444444", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.pipe_id_var = tk.StringVar(value="90.0")
        ent_id = ttk.Entry(pipe_row, textvariable=self.pipe_id_var, width=6, font=("Segoe UI", 9))
        ent_id.pack(side=tk.LEFT, padx=(4, 6))

        ttk.Button(pipe_row, text="Set", width=4, style="Secondary.TButton",
                   command=self._on_pipe_params_changed).pack(side=tk.RIGHT)
        for ent in (ent_l, ent_id):
            ent.bind("<Return>", lambda _e: self._on_pipe_params_changed())
            ent.bind("<FocusOut>", lambda _e: self._on_pipe_params_changed())

        self.lbl_pipe_phys = tk.Label(sidebar, text="", bg="#FFFFFF", fg="#555555",
                                      font=("Segoe UI", 8), anchor="w")
        self.lbl_pipe_phys.pack(fill=tk.X, padx=16, pady=(0, 4))

        ttk.Separator(sidebar, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=16, pady=6)

        # 2. Live Test Section (full Mic/Speaker parity with record_acoustic_sample.m)
        tk.Label(sidebar, text="Live Test", bg="#FFFFFF", fg="#111111",
                 font=("Segoe UI", 11, "bold"), anchor="w").pack(fill=tk.X, padx=16)

        tk.Label(sidebar, text="Microphone Input:", bg="#FFFFFF", fg="#555555",
                 font=("Segoe UI", 8), anchor="w").pack(fill=tk.X, padx=16, pady=(4, 0))
        self.mic_var = tk.StringVar()
        self.cmb_mic = ttk.Combobox(sidebar, textvariable=self.mic_var, state="readonly", font=("Segoe UI", 8))
        self.cmb_mic.pack(fill=tk.X, padx=16, pady=(2, 4))

        tk.Label(sidebar, text="Speaker Output:", bg="#FFFFFF", fg="#555555",
                 font=("Segoe UI", 8), anchor="w").pack(fill=tk.X, padx=16, pady=(2, 0))
        self.spk_var = tk.StringVar()
        self.cmb_spk = ttk.Combobox(sidebar, textvariable=self.spk_var, state="readonly", font=("Segoe UI", 8))
        self.cmb_spk.pack(fill=tk.X, padx=16, pady=(2, 6))

        hw_row = tk.Frame(sidebar, bg="#FFFFFF")
        hw_row.pack(fill=tk.X, padx=16, pady=(0, 8))
        self.btn_rescan = ttk.Button(hw_row, text="Rescan Devices", style="Secondary.TButton",
                                     command=lambda: self._refresh_audio_devices(rescan=True))
        self.btn_rescan.pack(side=tk.LEFT)
        tk.Label(hw_row, text="Repeats:", bg="#FFFFFF", fg="#444444", font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(14, 4))
        self.rep_var = tk.IntVar(value=1)
        self.spn_rep = ttk.Spinbox(hw_row, from_=1, to=10, textvariable=self.rep_var, width=4, font=("Segoe UI", 9))
        self.spn_rep.pack(side=tk.RIGHT)

        self.btn_run_live = ttk.Button(sidebar, text="Run Test", style="Primary.TButton", command=self._on_run_live_test)
        self.btn_run_live.pack(fill=tk.X, padx=26, pady=(2, 6))

        self.btn_rec_base = ttk.Button(sidebar, text="Record New Baseline", style="Secondary.TButton",
                                       command=self._on_record_baseline)
        self.btn_rec_base.pack(fill=tk.X, padx=26, pady=(0, 6))

        ttk.Separator(sidebar, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=16, pady=8)

        # 3. Post-Processing Section
        tk.Label(sidebar, text="Post-Processing", bg="#FFFFFF", fg="#111111",
                 font=("Segoe UI", 11, "bold"), anchor="w").pack(fill=tk.X, padx=16)

        self.btn_file = ttk.Button(sidebar, text="File Session (input file)", style="Primary.TButton",
                                   command=self._on_open_file_session)
        self.btn_file.pack(fill=tk.X, padx=26, pady=(8, 6))

        self.btn_load_base = ttk.Button(sidebar, text="Load Custom Baseline...", style="Secondary.TButton",
                                        command=self._on_load_custom_baseline)
        self.btn_load_base.pack(fill=tk.X, padx=26, pady=(0, 6))

        # Status Footer
        status_frame = tk.Frame(sidebar, bg="#F5F6FA", highlightbackground="#E0E0E0", highlightthickness=1)
        status_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=12, pady=12)

        self.lbl_base = tk.Label(status_frame, text="Baseline: —", bg="#F5F6FA", fg="#333333",
                                 font=("Segoe UI", 8), anchor="w", wraplength=295)
        self.lbl_base.pack(fill=tk.X, padx=8, pady=(6, 2))

        self.lbl_source = tk.Label(status_frame, text="Input: —", bg="#F5F6FA", fg="#333333",
                                   font=("Segoe UI", 8), anchor="w", wraplength=295)
        self.lbl_source.pack(fill=tk.X, padx=8, pady=2)

        self.lbl_status = tk.Label(status_frame, text="Status: Ready", bg="#F5F6FA", fg="#1565C0",
                                   font=("Segoe UI", 9, "bold"), anchor="w", wraplength=295)
        self.lbl_status.pack(fill=tk.X, padx=8, pady=(2, 6))

        # --- RIGHT MAIN VISUALIZATION PANEL ---
        right_panel = tk.Frame(main_pane, bg="#FFFFFF", highlightbackground="#CCCCCC", highlightthickness=1)
        right_panel.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.fig = Figure(figsize=(8.6, 6.4), dpi=100, facecolor="white")
        self.canvas = FigureCanvasTkAgg(self.fig, master=right_panel)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self._on_model_changed()
        self._update_pipe_physics_label()

    def _get_pipe_params(self) -> tuple[float, float]:
        try:
            L = max(0.5, min(20.0, float(self.pipe_l_var.get())))
        except ValueError:
            L = 2.40
        try:
            ID = max(10.0, min(1000.0, float(self.pipe_id_var.get())))
        except ValueError:
            ID = 90.0
        return L, ID

    def _update_pipe_physics_label(self) -> None:
        L, ID = self._get_pipe_params()
        c = 346.0
        fc_hz = (1.8412 * c) / (math.pi * (ID / 1000.0))
        t_rt_ms = (2.0 * L / c) * 1000.0
        self.lbl_pipe_phys.config(text=f"Cutoff fc = {fc_hz:.0f} Hz | Pipe round-trip 2L/c = {t_rt_ms:.1f} ms")

    def _on_pipe_params_changed(self) -> None:
        L, ID = self._get_pipe_params()
        self.pipe_l_var.set(f"{L:.2f}")
        self.pipe_id_var.set(f"{ID:.1f}")
        self._update_pipe_physics_label()
        self._redraw_canvas()

    def _selected_model_meta(self) -> dict[str, Any] | None:
        if not self.registry:
            return None
        idx = max(0, self.cmb_model.current())
        return self.registry[min(idx, len(self.registry) - 1)]

    def _on_model_changed(self, _event=None) -> None:
        meta = self._selected_model_meta()
        if not meta:
            self.lbl_model_info.config(text="No exported models in app/models/")
            return
        info = f"{meta.get('cv_metric', '')} | {meta.get('test_metric', '')}"
        self.lbl_model_info.config(text=info)
        if meta.get("requires_sediment"):
            self.sed_row.pack(fill=tk.X, padx=16, pady=(0, 8), before=self.sep_model)
        else:
            self.sed_row.pack_forget()
        self._rerun_inference_if_loaded()

    def _load_default_baseline(self) -> None:
        if DEFAULT_BASELINE_CSV.exists():
            try:
                df_b, fs_b = load_input_file_to_df(DEFAULT_BASELINE_CSV)
                self.base_stats = precompute_baseline_stats(df_b, fs_b)
                self.baseline_path = DEFAULT_BASELINE_CSV
                self.lbl_base.config(text=f"Baseline: {DEFAULT_BASELINE_CSV.name}")
            except Exception as exc:
                self.lbl_base.config(text=f"Baseline error: {exc}")
        else:
            self.lbl_base.config(text="Baseline: Not found (load or record one)")

    def _refresh_audio_devices(self, rescan: bool = False) -> None:
        try:
            mics, spks = list_audio_devices(rescan=rescan)
            self.mic_devices, self.spk_devices = mics, spks
            mic_labels = [m[1] for m in mics] if mics else ["[None] No Microphone"]
            spk_labels = [s[1] for s in spks] if spks else ["[None] No Speaker"]
            self.cmb_mic["values"] = mic_labels
            self.cmb_spk["values"] = spk_labels
            self.cmb_mic.current(0)
            self.cmb_spk.current(0)
            if rescan:
                self.lbl_status.config(text=f"Status: Rescanned ({len(mics)} mic, {len(spks)} spk)", fg="#2E7D32")
        except Exception as exc:
            self.cmb_mic["values"] = ["[Audio driver unavailable]"]
            self.cmb_spk["values"] = ["[Audio driver unavailable]"]
            self.cmb_mic.current(0)
            self.cmb_spk.current(0)
            self.lbl_status.config(text=f"Audio warning: {exc}", fg="#D97706")

    def _set_busy(self, busy: bool, msg: str = "") -> None:
        self.is_busy = busy
        state = "disabled" if busy else "normal"
        for btn in (self.btn_run_live, self.btn_rec_base, self.btn_file, self.btn_load_base, self.btn_rescan):
            btn.config(state=state)
        if msg:
            self.lbl_status.config(text=f"Status: {msg}", fg="#D97706" if busy else "#1565C0")

    def _on_load_custom_baseline(self) -> None:
        fpath = filedialog.askopenfilename(
            title="Select Baseline Audio or CSV",
            initialdir=str(APP_DIR / "calibration"),
            filetypes=[("Acoustic Files", "*.csv *.wav"), ("CSV Files", "*.csv"), ("WAV Files", "*.wav")],
        )
        if not fpath:
            return
        try:
            p = Path(fpath)
            df_b, fs_b = load_input_file_to_df(p)
            self.base_stats = precompute_baseline_stats(df_b, fs_b)
            self.baseline_path = p
            self.lbl_base.config(text=f"Baseline: {p.name}")
            self.lbl_status.config(text="Status: Custom baseline loaded", fg="#2E7D32")
        except Exception as exc:
            messagebox.showerror("Baseline Load Error", str(exc))

    def _on_open_file_session(self) -> None:
        if self.base_stats is None:
            messagebox.showwarning("Baseline Required", "Please load or record a Baseline first.")
            return
        fpath = filedialog.askopenfilename(
            title="Select Acoustic Session File (.wav or .csv)",
            initialdir=str(REPO_ROOT),
            filetypes=[("Acoustic Files", "*.csv *.wav"), ("CSV Files", "*.csv"), ("WAV Files", "*.wav")],
        )
        if not fpath:
            return
        p = Path(fpath)
        self._set_busy(True, f"Analyzing {p.name}...")

        def worker():
            try:
                df_in, fs_in = load_input_file_to_df(p)
                feats = extract_features_from_df(df_in, self.base_stats, fs_in)
                self.root.after(0, lambda: self._finish_feature_load(feats, p.name))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._handle_worker_error("File Analysis Error", e))

        threading.Thread(target=worker, daemon=True).start()

    def _get_selected_device_ids(self) -> tuple[int | None, int | None]:
        mic_id = self.mic_devices[self.cmb_mic.current()][0] if self.mic_devices else None
        spk_id = self.spk_devices[self.cmb_spk.current()][0] if self.spk_devices else None
        return mic_id, spk_id

    def _on_run_live_test(self) -> None:
        if self.base_stats is None:
            messagebox.showwarning("Baseline Required", "Please load or record a Baseline first.")
            return
        mic_id, spk_id = self._get_selected_device_ids()
        if mic_id is None or spk_id is None:
            messagebox.showerror("Hardware Missing", "No Microphone or Speaker detected. Click 'Rescan Devices'.")
            return
        n_rep = int(self.rep_var.get())
        self._set_busy(True, f"Live Test running ({n_rep} repeat)...")

        def worker():
            try:
                df_live, fs_live, saved_csv = record_live_session(
                    mic_id, spk_id, num_repeats=n_rep, is_baseline=False,
                    progress_cb=lambda m: self.root.after(0, lambda msg=m: self.lbl_status.config(text=f"Status: {msg}", fg="#D97706")),
                )
                feats = extract_features_from_df(df_live, self.base_stats, fs_live)
                rel_lbl = str(saved_csv.relative_to(APP_DIR))
                self.root.after(0, lambda: self._finish_feature_load(feats, f"Live: {rel_lbl}"))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._handle_worker_error("Live Test Error", e))

        threading.Thread(target=worker, daemon=True).start()

    def _on_record_baseline(self) -> None:
        mic_id, spk_id = self._get_selected_device_ids()
        if mic_id is None or spk_id is None:
            messagebox.showerror("Hardware Missing", "No Microphone or Speaker detected. Click 'Rescan Devices'.")
            return
        n_rep = int(self.rep_var.get())
        self._set_busy(True, f"Recording Baseline ({n_rep} repeat)...")

        def worker():
            try:
                df_b, fs_b, saved_csv = record_live_session(
                    mic_id, spk_id, num_repeats=n_rep, is_baseline=True,
                    progress_cb=lambda m: self.root.after(0, lambda msg=m: self.lbl_status.config(text=f"Status: {msg}", fg="#D97706")),
                )
                stats = precompute_baseline_stats(df_b, fs_b)

                def on_done():
                    self.base_stats = stats
                    self.baseline_path = saved_csv
                    self.lbl_base.config(text=f"Baseline: {saved_csv.name}")
                    self._set_busy(False, f"Baseline saved -> {saved_csv.name}")
                    self.lbl_status.config(fg="#2E7D32")

                self.root.after(0, on_done)
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._handle_worker_error("Baseline Recording Error", e))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_worker_error(self, title: str, exc: Exception) -> None:
        self._set_busy(False, f"Error: {exc}")
        self.lbl_status.config(fg="#C62828")
        messagebox.showerror(title, str(exc))

    def _finish_feature_load(self, feats: dict[str, float], source_label: str) -> None:
        self.current_features = feats
        self.current_source_label = source_label
        self.lbl_source.config(text=f"Input: {source_label}")
        self._set_busy(False)
        self._rerun_inference_if_loaded()

    def _rerun_inference_if_loaded(self) -> None:
        if self.current_features is None:
            self._redraw_canvas()
            return
        meta = self._selected_model_meta()
        if meta is None:
            return
        try:
            self.current_result = run_inference(self.current_features, meta, sediment_type=self.sed_var.get())
            self.lbl_status.config(text=f"Status: {self.current_result['summary_text']}", fg="#2E7D32")
            self._redraw_canvas()
        except Exception as exc:
            self.lbl_status.config(text=f"Inference Error: {exc}", fg="#C62828")

    def _redraw_canvas(self) -> None:
        meta = self._selected_model_meta()
        lbl = meta["display_name"] if meta else ""
        L, ID = self._get_pipe_params()
        draw_assessment_figure(self.fig, self.current_result, model_label=lbl, pipe_length_m=L, pipe_id_mm=ID)
        self.canvas.draw_idle()


def render_headless_demo(sample_csv: Path, out_png: Path) -> None:
    """Headless render helper for automated GUI layout verification."""
    matplotlib.use("Agg")
    from matplotlib.figure import Figure

    df_b, fs_b = load_input_file_to_df(DEFAULT_BASELINE_CSV)
    base_stats = precompute_baseline_stats(df_b, fs_b)
    df_in, fs_in = load_input_file_to_df(sample_csv)
    feats = extract_features_from_df(df_in, base_stats, fs_in)
    reg = load_model_registry()
    meta = reg[0]
    res = run_inference(feats, meta)

    fig = Figure(figsize=(9.2, 6.4), dpi=140, facecolor="white")
    draw_assessment_figure(fig, res, model_label=meta["display_name"])
    fig.savefig(str(out_png), dpi=140, facecolor="white")
    print(f"[HEADLESS RENDER] {sample_csv.name} -> {res['summary_text']} | saved {out_png}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Blockage Assessment G5 Desktop App")
    parser.add_argument("--demo-render", type=str, default="", help="Optional input CSV/WAV for headless preview PNG")
    parser.add_argument("--out-png", type=str, default="app/preview_demo.png", help="Output PNG path for --demo-render")
    args = parser.parse_args()

    if args.demo_render:
        render_headless_demo(Path(args.demo_render), Path(args.out_png))
        return

    matplotlib.use("TkAgg")
    root = tk.Tk()
    BlockageAssessmentApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
