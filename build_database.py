"""
Unified Acoustic ML Database Builder
====================================
Generates ML-ready tabular databases under /database:
  1. database/tabular/acoustic_dataset.csv
     - 1 row = 1 active Frequency Step per Repeat (zero silence rows)
  2. database/tabular_raw/acoustic_dataset_raw.csv
     - Unscreened active time samples (Step_ID > 0)
  3. database/stft_features/acoustic_stft_dataset.csv
     - Wide band-pooled STFT early/late echo dataset (1 row = 1 repeat)

Usage:
  python build_database.py                          # Default structured 2026-11-08 folders
  python build_database.py --interactive            # Choose logged/ folders interactively
  python build_database.py --folders <f1> <f2> ...  # Explicit folder names under logged/
"""

import argparse
import glob
import os
import re
import numpy as np
import pandas as pd
from scipy.signal import hilbert, spectrogram
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


# Physical constants (FRA362 100 mm PVC duct rig at ~25 C)
SPEED_OF_SOUND = 346.0  # m/s
PIPE_LENGTH_M = 2.08    # m (effective acoustic pipe length)
T_ROUNDTRIP_MS = (2.0 * PIPE_LENGTH_M / SPEED_OF_SOUND) * 1000.0  # ~12.02 ms (1 round-trip)
T_LATE_END_MS = 3.0 * T_ROUNDTRIP_MS                              # ~36.07 ms (bounces 2 & 3)
FS_DEFAULT = 44100      # Hz
N_FFT = 8192            # ~5.38 Hz continuous frequency bin resolution

DEFAULT_FOLDERS = [
    "2026-11-08-baseline",
    "2026-11-08-exp-01-sediment-type",
    "2026-11-08-exp-02-sediment-area",
]
DEFAULT_BASELINE = os.path.join("logged", "2026-11-08-baseline", "sound_sample_baseline.csv")

# Ground-truth tape-measured distances along the pipe rig (meters)
POSITION_MAP_M = {
    "front": 0.52,
    "middle": 1.04,
    "rear": 1.64,
    "back": 1.64,
}


def parse_sample_metadata(sample_name: str, trial_folder: str) -> dict:
    """Parse sediment_type, blockage_percent, and position_true_m from sample/folder name."""
    name_l = sample_name.lower()
    folder_l = trial_folder.lower()

    # 1. Sediment type
    if "baseline" in name_l or "base_line" in name_l or "baseline" in folder_l:
        sediment_type = "Baseline"
    elif "clay" in name_l:
        sediment_type = "Clay"
    elif "stone" in name_l:
        sediment_type = "Stone"
    elif "leaf" in name_l:
        sediment_type = "Leaf"
    elif "sand" in name_l:
        sediment_type = "Sand"
    elif "bottle" in name_l:
        sediment_type = "Bottle"
    elif "no_water" in name_l:
        sediment_type = "No_Water"
    elif "water" in name_l:
        sediment_type = "Water"
    else:
        sediment_type = "Unknown"

    # 2. Blockage percent (categorical)
    if sediment_type == "Baseline":
        blockage_percent = "0%"
    else:
        m_pct = re.search(r"_(25|50|75|100)(?:_|$)", name_l)
        if m_pct:
            blockage_percent = f"{m_pct.group(1)}%"
        else:
            blockage_percent = "Unknown"

    # 3. Ground truth position (meters + categorical label)
    if sediment_type == "Baseline":
        position_true_m = 0.0
        position_label = "Baseline"
    else:
        position_true_m = np.nan
        position_label = "Unknown"
        for key, dist in POSITION_MAP_M.items():
            if key in name_l:
                position_true_m = dist
                position_label = "Rear" if key == "back" else key.capitalize()
                break

    return {
        "sediment_type": sediment_type,
        "blockage_percent": blockage_percent,
        "position_true_m": position_true_m,
        "position_label": position_label,
    }


def get_repeat_columns(df: pd.DataFrame) -> list:
    """Return sorted Amp_1..Amp_N columns, falling back to Amp_Avg if no repeat cols exist."""
    rep_cols = [c for c in df.columns if re.match(r"^Amp_\d+$", c)]
    rep_cols.sort(key=lambda c: int(c.split("_")[1]))
    if rep_cols:
        return rep_cols
    if "Amp_Avg" in df.columns:
        return ["Amp_Avg"]
    raise ValueError(f"No amplitude columns found in DataFrame: {df.columns.tolist()}")


def estimate_fs(df: pd.DataFrame) -> int:
    """Estimate sampling rate from Time_s column."""
    if "Time_s" in df.columns and len(df) > 10:
        dt = np.median(np.diff(df["Time_s"].values[:1000]))
        if dt > 0:
            return int(round(1.0 / dt))
    return FS_DEFAULT


def compute_step_stft_bands(sig: np.ndarray, idx_start: int, freq_hz: float, fs: int) -> tuple:
    """
    Compute narrowband STFT mean dB energy around freq_hz (+/- 100 Hz) in two
    first-principles acoustic round-trip windows (t1 = 2L/c ~= 12.0 ms):
      - Early reflection window : [0, t1]        (direct wave + 1st bounce)
      - Late reverberation window: [t1, 3 * t1]  (bounces 2 & 3, ~12.0-36.1 ms)
    """
    n_pre = int(round(0.002 * fs))
    n_post = int(round(((T_LATE_END_MS + 4.0) / 1000.0) * fs))
    win_len = n_pre + n_post
    s1 = max(0, idx_start - n_pre)
    s2 = min(len(sig), idx_start + n_post)
    seg = sig[s1:s2]
    if len(seg) < win_len:
        seg = np.pad(seg, (0, win_len - len(seg)))
    seg = seg[:win_len]

    f_arr, t_arr, Sxx = spectrogram(
        seg,
        fs=fs,
        window="hann",
        nperseg=256,
        noverlap=224,
        nfft=1024,
        mode="magnitude",
    )
    # Time relative to step onset (ms)
    t_ms = (t_arr * 1000.0) - 2.0
    f_mask = (f_arr >= max(100.0, freq_hz - 100.0)) & (f_arr <= min(2400.0, freq_hz + 100.0))
    S_db = 20.0 * np.log10(Sxx[f_mask, :] + 1e-7)

    early_mask = (t_ms >= 0.0) & (t_ms < T_ROUNDTRIP_MS)
    late_mask = (t_ms >= T_ROUNDTRIP_MS) & (t_ms <= T_LATE_END_MS)
    early_db = float(np.mean(S_db[:, early_mask])) if np.any(early_mask) else float(np.mean(S_db))
    late_db = float(np.mean(S_db[:, late_mask])) if np.any(late_mask) else float(np.mean(S_db))
    return early_db, late_db


def precompute_baseline_stats(base_df: pd.DataFrame, fs: int) -> dict:
    """Extract per-step baseline RMS, raw waveforms, STFT early/late dB, and Hilbert envelopes."""
    sig_b = base_df["Amp_Avg"].values.astype(np.float64)
    step_ids = base_df["Step_ID"].values
    n_pre = int(round(0.002 * fs))
    n_post = int(round(0.016 * fs))
    n_align = int(round(0.005 * fs))

    rms_by_step = {}
    env_by_step = {}
    raw_by_step = {}
    stft_early_base = {}
    stft_late_base = {}

    for s in range(1, 17):
        idx = np.where(step_ids == s)[0]
        if len(idx) == 0:
            continue
        seg = sig_b[idx]
        rms_by_step[s] = float(np.sqrt(np.mean(seg ** 2))) + 1e-12
        raw_by_step[s] = seg.copy()

        freq_hz = 300.0 + 100.0 * (s - 1)
        e_db, l_db = compute_step_stft_bands(sig_b, int(idx[0]), freq_hz, fs)
        stft_early_base[s] = e_db
        stft_late_base[s] = l_db

        # Peak-aligned Hilbert envelope window for ToF differential
        i0 = idx[0]
        w1 = max(0, i0 - n_align)
        w2 = min(len(sig_b), i0 + n_align)
        pk = w1 + int(np.argmax(np.abs(sig_b[w1:w2])))
        s1 = max(0, pk - n_pre)
        s2 = min(len(sig_b), pk + n_post)
        win_sig = sig_b[s1:s2]
        if len(win_sig) == n_pre + n_post:
            env_by_step[s] = np.abs(hilbert(win_sig))

    return {
        "rms_by_step": rms_by_step,
        "env_by_step": env_by_step,
        "raw_by_step": raw_by_step,
        "stft_early_base": stft_early_base,
        "stft_late_base": stft_late_base,
        "n_pre": n_pre,
        "n_post": n_post,
        "n_align": n_align,
    }


def compute_tof_position_m(
    sig: np.ndarray,
    step_ids: np.ndarray,
    base_stats: dict,
    fs: int,
    is_baseline: bool = False,
) -> float:
    """
    Estimate obstacle distance x = c * t_echo / 2 (meters) from the
    baseline-subtracted Hilbert envelope averaged across high-SNR steps (900-1800 Hz).
    """
    if is_baseline:
        return 0.0

    n_pre = base_stats["n_pre"]
    n_post = base_stats["n_post"]
    n_align = base_stats["n_align"]
    env_by_step = base_stats["env_by_step"]
    win_len = n_pre + n_post

    t_ms = (np.arange(win_len) - n_pre) / fs * 1000.0
    # Valid physical duct obstacle zone: 2.2 ms (~0.38 m) to 11.2 ms (~1.94 m, before open end)
    echo_mask = (t_ms >= 2.2) & (t_ms <= 11.2)
    t_echo_axis = t_ms[echo_mask]

    diff_stack = []
    # Steps 7..16 (900-1800 Hz) have shorter wavelengths and sharper spatial echo resolution
    for s in range(7, 17):
        if s not in env_by_step:
            continue
        idx = np.where(step_ids == s)[0]
        if len(idx) == 0:
            continue
        i0 = idx[0]
        w1 = max(0, i0 - n_align)
        w2 = min(len(sig), i0 + n_align)
        pk = w1 + int(np.argmax(np.abs(sig[w1:w2])))
        s1 = max(0, pk - n_pre)
        s2 = min(len(sig), pk + n_post)
        win_sig = sig[s1:s2]
        if len(win_sig) != win_len:
            continue
        env_c = np.abs(hilbert(win_sig))
        diff_env = np.maximum(0.0, env_c - env_by_step[s])
        diff_stack.append(diff_env[echo_mask])

    if not diff_stack:
        return np.nan

    mean_diff = np.mean(diff_stack, axis=0)
    # Smooth slightly (~0.3 ms) to avoid single-sample jitter
    k_smooth = max(1, int(round(0.0003 * fs)))
    if k_smooth > 1:
        mean_diff = np.convolve(mean_diff, np.ones(k_smooth) / k_smooth, mode="same")

    peak_idx = int(np.argmax(mean_diff))
    peak_val = float(mean_diff[peak_idx])
    # Walk backward from peak to the 45% leading edge to remove pulse rise-time bias
    edge_idx = peak_idx
    while edge_idx > 0 and mean_diff[edge_idx] > 0.45 * peak_val:
        edge_idx -= 1
    t_echo_ms = float(t_echo_axis[edge_idx])
    dist_m = SPEED_OF_SOUND * (t_echo_ms / 1000.0) / 2.0
    return round(dist_m, 4)


def compute_step_fft_peak(sig: np.ndarray, idx_start: int, idx_end: int, fs: int) -> tuple:
    """
    Compute Hann-windowed single-sided FFT over the step echo window
    [onset - 15ms, end + 35ms] with zero-padding to N_FFT, returning
    (fft_peak_amplitude, fft_peak_freq_hz) within [150, 2200] Hz.
    """
    w1 = max(0, idx_start - int(round(0.015 * fs)))
    w2 = min(len(sig), idx_end + int(round(0.035 * fs)) + 1)
    seg = sig[w1:w2]
    L = len(seg)
    if L < 8:
        return 0.0, 0.0

    window = np.hanning(L)
    # Coherent gain normalization for Hann window
    seg_w = (seg - np.mean(seg)) * window
    nfft = max(N_FFT, 1 << (L - 1).bit_length())
    spec = np.fft.rfft(seg_w, n=nfft)
    freqs = np.fft.rfftfreq(nfft, d=1.0 / fs)
    mag = (2.0 / np.sum(window)) * np.abs(spec)

    # Restrict search to valid acoustic duct passband (below 2028 Hz cutoff + margin)
    band = (freqs >= 150.0) & (freqs <= 2200.0)
    band_mag = mag[band]
    band_freqs = freqs[band]
    pk_i = int(np.argmax(band_mag))
    return float(band_mag[pk_i]), float(band_freqs[pk_i])


def save_stft_quick_lookup_plot(df_stft: pd.DataFrame, out_png_path: str, db_label: str) -> None:
    """Save a visual quick-lookup dashboard next to acoustic_stft_dataset.csv.
    Automatically separates Blockage % profiles into 1 subplot per material when >1 material exists.
    """
    sub = df_stft[df_stft["sediment_type"] != "Baseline"].copy()
    if len(sub) < 2:
        return

    freqs = np.arange(300, 1900, 100)
    early_cols = [f"stft_early_db_{f}Hz" for f in freqs]
    late_cols = [f"stft_late_db_{f}Hz" for f in freqs]
    stft_cols = early_cols + late_cols

    mats = sorted(sub["sediment_type"].unique())
    pcts = [p for p in ["25%", "50%", "75%", "100%"] if p in sub["blockage_percent"].unique()]
    is_multi_mat = len(mats) > 1

    mat_palette = {"Clay": "#E65100", "Stone": "#1565C0", "Leaf": "#2E7D32"}
    pct_palette = {"25%": "#1E88E5", "50%": "#43A047", "75%": "#FB8C00", "100%": "#D32F2F"}
    fallback = ["#1565C0", "#E65100", "#2E7D32", "#8E24AA", "#00838F"]

    group_col = "sediment_type" if is_multi_mat else "blockage_percent"
    group_vals = mats if is_multi_mat else (pcts if pcts else sorted(sub["blockage_percent"].unique()))
    color_map = mat_palette if is_multi_mat else pct_palette

    def _plot_pct_profile(ax, df_mat, title_str):
        plotted = False
        for idx_p, p_val in enumerate(pcts):
            sub_p = df_mat[df_mat["blockage_percent"] == p_val]
            if len(sub_p) == 0:
                continue
            plotted = True
            c = pct_palette.get(p_val, fallback[idx_p % len(fallback)])
            ax.plot(freqs, sub_p[early_cols].mean().values, "o-", color=c, lw=2, ms=4, label=f"{p_val} Early")
            ax.plot(freqs, sub_p[late_cols].mean().values, "s--", color=c, lw=1.4, ms=3.5, alpha=0.75, label=f"{p_val} Late")
        ax.axhline(0, color="gray", ls="--", lw=1)
        ax.set_title(title_str, fontweight="bold", fontsize=10)
        ax.set_xlabel("Frequency Step (Hz)")
        ax.set_ylabel("Mean STFT ΔdB vs Baseline")
        ax.grid(True, alpha=0.3)
        if plotted:
            ax.legend(loc="best", ncol=2, fontsize=7.8)

    if is_multi_mat:
        n_cols = max(3, len(mats))
        fig, axes = plt.subplots(2, n_cols, figsize=(5.6 * n_cols, 9.2), facecolor="white")
        plt.subplots_adjust(hspace=0.35, wspace=0.22, top=0.91)
        ax_early = axes[0, 0]
        ax_late = axes[0, 1]
        ax_pca = axes[0, 2]
        for c_extra in range(3, n_cols):
            axes[0, c_extra].axis("off")
        mat_axes = [axes[1, idx_m] for idx_m in range(len(mats))]
        for c_extra in range(len(mats), n_cols):
            axes[1, c_extra].axis("off")
    else:
        fig, axes = plt.subplots(2, 2, figsize=(13.5, 8.8), facecolor="white")
        plt.subplots_adjust(hspace=0.34, wspace=0.22, top=0.91)
        ax_early, ax_late, ax_mat0, ax_pca = axes[0, 0], axes[0, 1], axes[1, 0], axes[1, 1]
        mat_axes = [ax_mat0]

    fig.suptitle(f"STFT Quick-Lookup Dashboard — {db_label} (N = {len(sub)} blockage repeats)",
                 fontsize=14, fontweight="bold")

    # Top Row Left & Middle: Early Echo (0-12 ms) and Late Decay (12-36 ms)
    for ax, cols, win_title in [
        (ax_early, early_cols, f"1. Early Echo (0–{T_ROUNDTRIP_MS:.1f} ms) by {group_col}"),
        (ax_late, late_cols, f"2. Late Decay ({T_ROUNDTRIP_MS:.1f}–{T_LATE_END_MS:.1f} ms) by {group_col}"),
    ]:
        for idx_g, g_val in enumerate(group_vals):
            g_sub = sub[sub[group_col] == g_val][cols]
            if len(g_sub) == 0:
                continue
            c = color_map.get(g_val, fallback[idx_g % len(fallback)])
            mu, sd = g_sub.mean().values, g_sub.std().values
            ax.plot(freqs, mu, "o-", color=c, lw=2, ms=4, label=f"{g_val} (n={len(g_sub)})")
            if len(g_sub) > 1:
                ax.fill_between(freqs, mu - sd, mu + sd, color=c, alpha=0.14)
        ax.axhline(0, color="gray", ls="--", lw=1)
        ax.set_title(win_title, fontweight="bold", fontsize=10)
        ax.set_xlabel("Frequency Step (Hz)")
        ax.set_ylabel("Mean STFT ΔdB vs Baseline")
        ax.grid(True, alpha=0.3)
        ax.legend(loc="best", fontsize=8.5)

    # Top Row Right (or Bottom Right for 1-mat): 2D PCA Cluster Map (pure NumPy SVD)
    pca_num = 3 if is_multi_mat else 4
    X = sub[stft_cols].values.astype(np.float64)
    X_std = (X - X.mean(axis=0)) / (X.std(axis=0) + 1e-9)
    _, S_vals, Vt = np.linalg.svd(X_std, full_matrices=False)
    Z = X_std @ Vt[:2].T
    var_pct = (S_vals[:2] ** 2) / (np.sum(S_vals ** 2) + 1e-12) * 100.0
    for idx_g, g_val in enumerate(group_vals):
        m = (sub[group_col].values == g_val)
        c = color_map.get(g_val, fallback[idx_g % len(fallback)])
        ax_pca.scatter(Z[m, 0], Z[m, 1], color=c, s=36, alpha=0.82, edgecolors="white", lw=0.4, label=g_val)
    ax_pca.set_title(f"{pca_num}. 2D PCA Map by {group_col} (Var = {var_pct.sum():.1f}%)", fontweight="bold", fontsize=10)
    ax_pca.set_xlabel(f"PC1 ({var_pct[0]:.1f}%)")
    ax_pca.set_ylabel(f"PC2 ({var_pct[1]:.1f}%)")
    ax_pca.grid(True, alpha=0.3)
    ax_pca.legend(loc="best", fontsize=8.5)

    # Bottom Row: Separate Blockage % Profile per Material (Clay | Leaf | Stone)
    mat_start_num = 4 if is_multi_mat else 3
    for idx_m, mat_name in enumerate(mats):
        _plot_pct_profile(
            mat_axes[idx_m],
            sub[sub["sediment_type"] == mat_name],
            f"{mat_start_num + idx_m}. {mat_name} — Blockage % Profile (Solid = Early, Dashed = Late)",
        )

    fig.savefig(out_png_path, dpi=140, bbox_inches="tight")
    plt.close(fig)


def select_folders_interactive(logged_root: str) -> list:
    """Interactive CLI menu allowing the user to pick which logged/ folders to include."""
    all_dirs = sorted(
        d for d in os.listdir(logged_root)
        if os.path.isdir(os.path.join(logged_root, d))
    )
    if not all_dirs:
        raise FileNotFoundError(f"No subdirectories found inside {logged_root}")

    print("\nAvailable folders in logged/:")
    for idx, d in enumerate(all_dirs, 1):
        n_csv = len(glob.glob(os.path.join(logged_root, d, "*.csv")))
        tag = " [default]" if d in DEFAULT_FOLDERS else ""
        print(f"  [{idx}] {d} ({n_csv} CSVs){tag}")

    raw = input("\nSelect folders (e.g. 1,3,4 | 'default' | 'all'): ").strip().lower()
    if raw in ("", "default"):
        return [d for d in DEFAULT_FOLDERS if d in all_dirs]
    if raw == "all":
        return all_dirs

    chosen = []
    for tok in raw.split(","):
        tok = tok.strip()
        if tok.isdigit():
            i = int(tok) - 1
            if 0 <= i < len(all_dirs):
                chosen.append(all_dirs[i])
        elif tok in all_dirs:
            chosen.append(tok)
    if not chosen:
        raise ValueError("No valid folders selected.")
    return chosen


def build_databases(folders: list, baseline_path: str, out_root: str) -> None:
    """Main pipeline: generate /database/tabular and /database/spectrogram."""
    if not os.path.exists(baseline_path):
        raise FileNotFoundError(f"Baseline CSV not found: {baseline_path}")

    print(f"[1/4] Loading baseline reference: {baseline_path}")
    base_df = pd.read_csv(baseline_path)
    fs_base = estimate_fs(base_df)
    base_stats = precompute_baseline_stats(base_df, fs_base)

    # Prepare output directories (tabular/, tabular_raw/, stft_features/)
    tabular_dir = os.path.join(out_root, "tabular")
    tabular_raw_dir = os.path.join(out_root, "tabular_raw")
    stft_dir = os.path.join(out_root, "stft_features")
    os.makedirs(tabular_dir, exist_ok=True)
    os.makedirs(tabular_raw_dir, exist_ok=True)
    os.makedirs(stft_dir, exist_ok=True)

    # Collect CSV files from selected folders
    csv_entries = []
    for folder in folders:
        folder_path = os.path.join("logged", folder)
        if not os.path.isdir(folder_path):
            print(f"  [WARN] Folder not found, skipping: {folder_path}")
            continue
        for fpath in sorted(glob.glob(os.path.join(folder_path, "*.csv"))):
            csv_entries.append((folder, fpath))

    if not csv_entries:
        raise RuntimeError("No CSV files found in the selected folders.")

    print(f"[2/4] Processing {len(csv_entries)} CSV files from {len(folders)} folder(s)...")

    tabular_rows = []
    raw_tabular_dfs = []
    stft_rows = []
    tof_summary = []

    for trial_folder, fpath in csv_entries:
        sample_id = os.path.splitext(os.path.basename(fpath))[0]
        meta = parse_sample_metadata(sample_id, trial_folder)
        is_baseline = (meta["sediment_type"] == "Baseline")

        df = pd.read_csv(fpath)
        fs = estimate_fs(df)
        step_ids = df["Step_ID"].values
        freq_col = df["Freq_Input"].values
        time_col = df["Time_s"].values if "Time_s" in df.columns else np.arange(len(df)) / fs
        rep_cols = get_repeat_columns(df)

        # Compute ensemble-level ToF for console reality validation & raw tabular export
        avg_sig = df["Amp_Avg"].values.astype(np.float64) if "Amp_Avg" in df.columns else df[rep_cols].mean(axis=1).values
        sample_tof_m = compute_tof_position_m(avg_sig, step_ids, base_stats, fs, is_baseline=is_baseline)
        tof_summary.append({
            "sample_id": sample_id,
            "sediment_type": meta["sediment_type"],
            "blockage_percent": meta["blockage_percent"],
            "position_true_m": meta["position_true_m"],
            "position_tof_m": sample_tof_m,
            "abs_err_cm": abs(sample_tof_m - meta["position_true_m"]) * 100.0
            if pd.notna(meta["position_true_m"]) and pd.notna(sample_tof_m) else np.nan,
        })

        # --- Raw Tabular Export (unscreened time samples, strictly Step_ID > 0) ---
        for s in range(1, 17):
            idx = np.where(step_ids == s)[0]
            if len(idx) == 0:
                continue
            freq_step = int(round(float(np.median(freq_col[idx]))))
            if freq_step <= 0:
                continue
            seg_avg = avg_sig[idx]
            base_seg = base_stats["raw_by_step"].get(s, np.zeros_like(seg_avg))
            if len(base_seg) >= len(seg_avg):
                delta_seg = seg_avg - base_seg[:len(seg_avg)]
            else:
                padded_b = np.pad(base_seg, (0, len(seg_avg) - len(base_seg)))
                delta_seg = seg_avg - padded_b
            fft_amp_s, fft_freq_s = compute_step_fft_peak(avg_sig, int(idx[0]), int(idx[-1]), fs)
            raw_tabular_dfs.append(pd.DataFrame({
                "sample_id": sample_id,
                "trial_folder": trial_folder,
                "time_s": np.round(time_col[idx], 6),
                "amplitude": np.round(seg_avg, 6),
                "delta_amplitude": np.round(delta_seg, 6),
                "fft_amplitude": round(fft_amp_s, 6),
                "frequency_step_hz": freq_step,
                "fft_peak_freq_hz": round(fft_freq_s, 2),
                "position_tof_m": sample_tof_m,
                "position_true_m": meta["position_true_m"],
                "position_label": meta["position_label"],
                "sediment_type": meta["sediment_type"],
                "blockage_percent": meta["blockage_percent"],
            }))

        for r_idx, col_name in enumerate(rep_cols, 1):
            sig_r = df[col_name].values.astype(np.float64)
            # Compute per-repeat ToF (falls back to sample_tof_m if NaN)
            rep_tof_m = compute_tof_position_m(sig_r, step_ids, base_stats, fs, is_baseline=is_baseline)
            if pd.isna(rep_tof_m):
                rep_tof_m = sample_tof_m

            # --- A) Tabular rows: strictly Step_ID > 0 (delete all 0 silence data) ---
            for s in range(1, 17):
                idx = np.where(step_ids == s)[0]
                if len(idx) == 0:
                    continue
                seg = sig_r[idx]
                amp_rms = float(np.sqrt(np.mean(seg ** 2)))
                amp_peak = float(np.max(np.abs(seg)))
                freq_step = float(np.median(freq_col[idx]))

                # Strictly delete zero-data rows
                if freq_step <= 0.0 or amp_rms <= 0.0:
                    continue

                base_rms = base_stats["rms_by_step"].get(s, amp_rms)
                delta_amp_db = float(20.0 * np.log10((amp_rms + 1e-12) / (base_rms + 1e-12)))

                fft_amp, fft_peak_freq = compute_step_fft_peak(sig_r, int(idx[0]), int(idx[-1]), fs)

                tabular_rows.append({
                    "sample_id": sample_id,
                    "trial_folder": trial_folder,
                    "repeat_id": r_idx,
                    "amplitude_rms": round(amp_rms, 6),
                    "amplitude_peak": round(amp_peak, 6),
                    "delta_amplitude_db": round(delta_amp_db, 4),
                    "fft_amplitude": round(fft_amp, 6),
                    "frequency_step_hz": int(round(freq_step)),
                    "fft_peak_freq_hz": round(fft_peak_freq, 2),
                    "position_tof_m": rep_tof_m,
                    "position_true_m": meta["position_true_m"],
                    "position_label": meta["position_label"],
                    "sediment_type": meta["sediment_type"],
                    "blockage_percent": meta["blockage_percent"],
                })

            # --- B) Band-Pooled STFT Features (1 wide row per repeat: 16 early + 16 late dB) ---
            stft_row = {
                "sample_id": sample_id,
                "trial_folder": trial_folder,
                "repeat_id": r_idx,
            }
            for s in range(1, 17):
                f_hz = 300 + 100 * (s - 1)
                idx = np.where(step_ids == s)[0]
                if len(idx) > 0:
                    e_db, l_db = compute_step_stft_bands(sig_r, int(idx[0]), float(f_hz), fs)
                    e_delta = e_db - base_stats["stft_early_base"].get(s, e_db)
                    l_delta = l_db - base_stats["stft_late_base"].get(s, l_db)
                else:
                    e_delta, l_delta = 0.0, 0.0
                stft_row[f"stft_early_db_{f_hz}Hz"] = round(e_delta, 4)
                stft_row[f"stft_late_db_{f_hz}Hz"] = round(l_delta, 4)
            stft_row["position_tof_m"] = rep_tof_m
            stft_row["position_true_m"] = meta["position_true_m"]
            stft_row["position_label"] = meta["position_label"]
            stft_row["sediment_type"] = meta["sediment_type"]
            stft_row["blockage_percent"] = meta["blockage_percent"]
            stft_rows.append(stft_row)

    # Write Tabular & STFT Databases
    print("[3/4] Writing /database/tabular, /database/tabular_raw, and /database/stft_features...")
    df_tab = pd.DataFrame(tabular_rows)
    tab_csv_path = os.path.join(tabular_dir, "acoustic_dataset.csv")
    df_tab.to_csv(tab_csv_path, index=False)

    df_tab_raw = pd.concat(raw_tabular_dfs, ignore_index=True)
    tab_raw_csv_path = os.path.join(tabular_raw_dir, "acoustic_dataset_raw.csv")
    df_tab_raw.to_csv(tab_raw_csv_path, index=False)

    df_stft = pd.DataFrame(stft_rows)
    stft_csv_path = os.path.join(stft_dir, "acoustic_stft_dataset.csv")
    df_stft.to_csv(stft_csv_path, index=False)

    stft_plot_path = os.path.join(stft_dir, "stft_quick_lookup.png")
    save_stft_quick_lookup_plot(df_stft, stft_plot_path, db_label=os.path.basename(out_root))

    # Print ToF-vs-Reality Validation Summary to console (no extra file in /database)
    print("\n[4/4] ToF-vs-Reality Validation Summary:")
    df_tof = pd.DataFrame(tof_summary)
    print(df_tof.to_string(index=False))
    valid_err = df_tof[df_tof["sediment_type"] != "Baseline"]["abs_err_cm"].dropna()
    if len(valid_err) > 0:
        print(f"\n  -> Overall Blockage ToF MAE vs Ground Truth: {valid_err.mean():.2f} cm "
              f"(Median: {valid_err.median():.2f} cm, Max: {valid_err.max():.2f} cm)")

    print("\n=== BUILD COMPLETE ===")
    print(f"  Tabular DB     : {tab_csv_path} ({len(df_tab)} rows x {len(df_tab.columns)} cols)")
    print(f"  Tabular Raw DB : {tab_raw_csv_path} ({len(df_tab_raw)} rows x {len(df_tab_raw.columns)} cols)")
    print(f"  STFT Band DB   : {stft_csv_path} ({len(df_stft)} rows x {len(df_stft.columns)} cols)")
    print(f"  STFT Dashboard : {stft_plot_path}")


def infer_db_name(folders: list) -> str:
    """Auto-derive '<YYYY-MM-DD>-DB' from the first selected folder name."""
    for f in folders:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", f)
        if m:
            return f"{m.group(1)}-DB"
    return "custom-DB"


def main():
    parser = argparse.ArgumentParser(description="Build session-scoped /database/<YYYY-MM-DD>-DB/ datasets.")
    parser.add_argument("--folders", nargs="+", default=None, help="Specific folder names inside logged/")
    parser.add_argument("--interactive", action="store_true", help="Interactively choose folders inside logged/")
    parser.add_argument("--baseline", default=DEFAULT_BASELINE, help="Path to clean pipe baseline CSV")
    parser.add_argument("--out", default="database", help="Root database directory (default: database)")
    parser.add_argument("--name", default=None, help="Session DB subfolder name (default: auto <YYYY-MM-DD>-DB)")
    args = parser.parse_args()

    if args.interactive:
        folders = select_folders_interactive("logged")
        default_name = infer_db_name(folders)
        custom_name = input(f"Database folder name inside {args.out}/ [{default_name}]: ").strip()
        db_name = custom_name if custom_name else default_name
    elif args.folders:
        folders = args.folders
        db_name = args.name if args.name else infer_db_name(folders)
    else:
        folders = DEFAULT_FOLDERS
        db_name = args.name if args.name else infer_db_name(folders)

    target_root = os.path.join(args.out, db_name)
    build_databases(folders=folders, baseline_path=args.baseline, out_root=target_root)


if __name__ == "__main__":
    main()
