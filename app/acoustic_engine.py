"""
FRA362 Blockage Assessment G5 — Acoustic Signal Engine & Live Audio Interface
=============================================================================
Self-contained signal processing and live audio engine under `app/`:
  - Loads & caches Baseline Reference (`app/calibration/default_baseline.csv` or custom)
  - Extracts the exact 32 STFT (Early 0-12.02 ms, Late 12.02-36.07 ms, 300-1800 Hz)
    + Hilbert differential `position_tof_m` features matching `build_database.py`
  - Supports both aligned `.csv` (from `logged/` or `app/sessions/`) AND raw `.wav`
    (auto-aligned via stimulus envelope matched filter against `stepped_tones_100mm_2waves_500ms_gap.wav`)
  - Implements the empirically calibrated Empty-Pipe (`0%`) Gate (`abs_all_mean < 0.75 dB`)
  - Provides MATLAB-parity full-duplex 44.1 kHz playback & recording via `sounddevice`
    with Mic/Speaker enumeration, PortAudio rescan, and multi-repeat coherent averaging
  - Saves all live recordings strictly inside `app/sessions/` or `app/calibration/`
"""

from __future__ import annotations

import datetime
import json
import os
import sys
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from scipy.io import wavfile
from scipy.signal import fftconvolve, find_peaks, hilbert, spectrogram

# Ensure repo root is on sys.path so `app.custom_transformers` resolves for Set D joblib models
APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import app.custom_transformers  # noqa: F401, E402

# Physical & DSP Constants (exact parity with build_database.py)
SPEED_OF_SOUND = 346.0  # m/s
PIPE_LENGTH_M = 2.08    # m (effective acoustic pipe length)
T_ROUNDTRIP_MS = (2.0 * PIPE_LENGTH_M / SPEED_OF_SOUND) * 1000.0  # ~12.02 ms
T_LATE_END_MS = 3.0 * T_ROUNDTRIP_MS                              # ~36.07 ms
FS_DEFAULT = 44100      # Hz
FREQS_HZ = [300 + 100 * i for i in range(16)]  # 300..1800 Hz

# Empty-Pipe (0%) Gate calibrated from acoustic_stft_dataset.csv:
#   0% Baseline max abs_all_mean = 0.233 dB | 25% min abs_all_mean = 1.318 dB
EMPTY_PIPE_ABS_MEAN_DB_THRESHOLD = 0.75

DEFAULT_STIMULUS_WAV = REPO_ROOT / "sound_input" / "stepped_tones_100mm_2waves_500ms_gap.wav"
DEFAULT_BASELINE_CSV = APP_DIR / "calibration" / "default_baseline.csv"
MODELS_DIR = APP_DIR / "models"
REGISTRY_PATH = MODELS_DIR / "registry.json"
SESSIONS_DIR = APP_DIR / "sessions"
CALIBRATION_DIR = APP_DIR / "calibration"

CLASS_ORDER = ["25%", "50%", "75%", "100%"]
ALL_LEVELS = ["0%", "25%", "50%", "75%", "100%"]


def _read_wav_mono_float(wav_path: Path) -> tuple[np.ndarray, int]:
    """Read WAV file as float64 mono in [-1.0, 1.0]."""
    fs, data = wavfile.read(str(wav_path))
    if data.ndim > 1:
        data = np.mean(data.astype(np.float64), axis=1)
    else:
        data = data.astype(np.float64)
    if np.issubdtype(wavfile.read(str(wav_path))[1].dtype, np.integer):
        info = np.iinfo(wavfile.read(str(wav_path))[1].dtype)
        data = data / float(max(abs(info.min), abs(info.max)))
    return data, int(fs)


def _detect_stimulus_step_bounds(stim_wav: Path = DEFAULT_STIMULUS_WAV) -> tuple[np.ndarray, int, list[tuple[int, int]]]:
    """
    Extract the 16 active tone step [start_idx, end_idx] sample bounds from the stimulus WAV.
    Returns (stim_mono, fs, bounds_list_of_16).
    """
    sig, fs = _read_wav_mono_float(stim_wav)
    env = np.abs(hilbert(sig))
    # Smooth envelope (~2 ms)
    k = max(1, int(round(0.002 * fs)))
    env_s = np.convolve(env, np.ones(k) / k, mode="same")
    thr = 0.05 * float(np.max(env_s))
    active = env_s > thr

    # Find contiguous active segments
    diff = np.diff(active.astype(np.int8), prepend=0, append=0)
    starts = np.where(diff == 1)[0]
    ends = np.where(diff == -1)[0]

    # Merge segments separated by < 50 ms (same burst) and keep segments >= 0.5 ms
    merged: list[tuple[int, int]] = []
    min_gap = int(round(0.050 * fs))
    for s, e in zip(starts, ends):
        if merged and (s - merged[-1][1]) < min_gap:
            merged[-1] = (merged[-1][0], int(e))
        else:
            merged.append((int(s), int(e)))

    # Keep top 16 tone steps (ordered by time)
    if len(merged) > 16:
        merged = sorted(merged, key=lambda pair: pair[1] - pair[0], reverse=True)[:16]
        merged.sort(key=lambda pair: pair[0])

    return sig, fs, merged


def align_wav_to_dataframe(wav_path: Path, stim_wav: Path = DEFAULT_STIMULUS_WAV) -> tuple[pd.DataFrame, int]:
    """
    Align a raw recorded `.wav` to the 16-step stimulus schedule (exact parity with AudioAnalyzer.m)
    using envelope cross-correlation against the reference stimulus WAV, returning a DataFrame
    with columns `Time_s`, `Step_ID`, `Freq_Input`, `Amp_1`, `Amp_Avg`.
    """
    rec_sig, fs = _read_wav_mono_float(wav_path)
    stim_sig, stim_fs, bounds = _detect_stimulus_step_bounds(stim_wav)
    if fs != stim_fs:
        raise ValueError(f"Sample rate mismatch: recorded {fs} Hz vs stimulus {stim_fs} Hz")
    if len(bounds) != 16:
        raise RuntimeError(f"Expected 16 tone steps in stimulus WAV, found {len(bounds)}")

    # Downsampled envelope cross-correlation (decimate by 44 -> ~1 kHz, super fast & robust)
    dec = max(1, fs // 1000)
    rec_env = np.abs(rec_sig)[::dec]
    stim_env = np.abs(stim_sig)[::dec]
    corr = fftconvolve(rec_env, stim_env[::-1], mode="valid")
    if len(corr) == 0:
        # Recording shorter than stimulus: pad recording slightly and use full mode
        corr = fftconvolve(rec_env, stim_env[::-1], mode="full")
        lag_dec = int(np.argmax(corr)) - (len(stim_env) - 1)
    else:
        lag_dec = int(np.argmax(corr))

    coarse_offset = max(0, lag_dec * dec)

    # Fine-align Step 1 peak within +/- 15 ms around coarse Step 1 start
    step1_stim_start = bounds[0][0]
    expected_s1 = coarse_offset + step1_stim_start
    search_w = int(round(0.015 * fs))
    w1 = max(0, expected_s1 - search_w)
    w2 = min(len(rec_sig), expected_s1 + search_w + (bounds[0][1] - bounds[0][0]))
    if w2 > w1:
        # Find leading edge of Step 1 burst in recorded signal
        seg_s1 = np.abs(rec_sig[w1:w2])
        pk_val = float(np.max(seg_s1))
        onset_rel = int(np.argmax(seg_s1 > 0.25 * pk_val)) if pk_val > 0 else 0
        refined_s1 = w1 + onset_rel
    else:
        refined_s1 = expected_s1

    # Slice from 0.200 s pre-trigger through end of Step 16 + 0.250 s tail
    pre_samples = int(round(0.200 * fs))
    step16_offset_from_s1 = bounds[-1][1] - bounds[0][0]
    post_samples = step16_offset_from_s1 + int(round(0.250 * fs))

    start_idx = refined_s1 - pre_samples
    end_idx = refined_s1 + post_samples
    total_len = end_idx - start_idx

    aligned = np.zeros(total_len, dtype=np.float64)
    src_start = max(0, start_idx)
    src_end = min(len(rec_sig), end_idx)
    dst_start = src_start - start_idx
    dst_end = dst_start + (src_end - src_start)
    if src_end > src_start:
        aligned[dst_start:dst_end] = rec_sig[src_start:src_end]

    time_s = (np.arange(total_len, dtype=np.float64) - pre_samples) / float(fs)
    step_id = np.zeros(total_len, dtype=np.int32)
    freq_input = np.zeros(total_len, dtype=np.int32)

    for s_idx, (bs, be) in enumerate(bounds, start=1):
        rel_s = pre_samples + (bs - bounds[0][0])
        rel_e = pre_samples + (be - bounds[0][0])
        c1 = max(0, rel_s)
        c2 = min(total_len, rel_e)
        if c2 > c1:
            step_id[c1:c2] = s_idx
            freq_input[c1:c2] = FREQS_HZ[s_idx - 1]

    df = pd.DataFrame(
        {
            "Time_s": time_s,
            "Step_ID": step_id,
            "Freq_Input": freq_input,
            "Amp_1": aligned,
            "Amp_Avg": aligned,
        }
    )
    return df, fs


def compute_step_stft_bands(sig: np.ndarray, idx_start: int, freq_hz: float, fs: int) -> tuple[float, float]:
    """Exact replica of `build_database.compute_step_stft_bands`."""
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
    t_ms = (t_arr * 1000.0) - 2.0
    f_mask = (f_arr >= max(100.0, freq_hz - 100.0)) & (f_arr <= min(2400.0, freq_hz + 100.0))
    S_db = 20.0 * np.log10(Sxx[f_mask, :] + 1e-7)

    early_mask = (t_ms >= 0.0) & (t_ms < T_ROUNDTRIP_MS)
    late_mask = (t_ms >= T_ROUNDTRIP_MS) & (t_ms <= T_LATE_END_MS)
    early_db = float(np.mean(S_db[:, early_mask])) if np.any(early_mask) else float(np.mean(S_db))
    late_db = float(np.mean(S_db[:, late_mask])) if np.any(late_mask) else float(np.mean(S_db))
    return early_db, late_db


def precompute_baseline_stats(base_df: pd.DataFrame, fs: int = FS_DEFAULT) -> dict[str, Any]:
    """Exact replica of `build_database.precompute_baseline_stats`."""
    sig_b = base_df["Amp_Avg"].values.astype(np.float64)
    step_ids = base_df["Step_ID"].values
    n_pre = int(round(0.002 * fs))
    n_post = int(round(0.016 * fs))
    n_align = int(round(0.005 * fs))

    env_by_step: dict[int, np.ndarray] = {}
    stft_early_base: dict[int, float] = {}
    stft_late_base: dict[int, float] = {}

    for s in range(1, 17):
        idx = np.where(step_ids == s)[0]
        if len(idx) == 0:
            continue
        i0 = int(idx[0])
        w1 = max(0, i0 - n_align)
        w2 = min(len(sig_b), int(idx[-1]) + n_align)
        pk = w1 + int(np.argmax(np.abs(sig_b[w1:w2])))

        freq_hz = float(FREQS_HZ[s - 1])
        e_db, l_db = compute_step_stft_bands(sig_b, i0, freq_hz, fs)
        stft_early_base[s] = e_db
        stft_late_base[s] = l_db

        s1 = max(0, pk - n_pre)
        s2 = min(len(sig_b), pk + n_post)
        win_sig = sig_b[s1:s2]
        if len(win_sig) == n_pre + n_post:
            env_by_step[s] = np.abs(hilbert(win_sig))

    return {
        "env_by_step": env_by_step,
        "stft_early_base": stft_early_base,
        "stft_late_base": stft_late_base,
        "n_pre": n_pre,
        "n_post": n_post,
        "n_align": n_align,
        "fs": fs,
    }


def compute_tof_position_m(sig: np.ndarray, step_ids: np.ndarray, base_stats: dict[str, Any], fs: int) -> float:
    """Exact replica of `build_database.compute_tof_position_m`."""
    n_pre = base_stats["n_pre"]
    n_post = base_stats["n_post"]
    n_align = base_stats["n_align"]
    env_by_step = base_stats["env_by_step"]
    win_len = n_pre + n_post

    t_ms = (np.arange(win_len) - n_pre) / float(fs) * 1000.0
    echo_mask = (t_ms >= 2.2) & (t_ms <= 11.2)
    t_echo_axis = t_ms[echo_mask]

    diff_stack = []
    for s in range(7, 17):
        if s not in env_by_step:
            continue
        idx = np.where(step_ids == s)[0]
        if len(idx) == 0:
            continue
        i0 = int(idx[0])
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
        return 0.0

    mean_diff = np.mean(diff_stack, axis=0)
    k_smooth = max(1, int(round(0.0003 * fs)))
    if k_smooth > 1:
        mean_diff = np.convolve(mean_diff, np.ones(k_smooth) / k_smooth, mode="same")

    global_max = float(np.max(mean_diff))
    if global_max >= 0.15:
        pks, _ = find_peaks(mean_diff, distance=max(1, int(round(0.001 * fs))), height=0.80 * global_max)
        peak_idx = int(pks[0]) if len(pks) > 0 else int(np.argmax(mean_diff))
    else:
        peak_idx = int(np.argmax(mean_diff))

    peak_val = float(mean_diff[peak_idx])
    edge_idx = peak_idx
    while edge_idx > 0 and mean_diff[edge_idx] > 0.45 * peak_val:
        edge_idx -= 1
    t_echo_ms = float(t_echo_axis[edge_idx])
    dist_m = SPEED_OF_SOUND * (t_echo_ms / 1000.0) / 2.0
    return round(dist_m, 4)


def extract_features_from_df(df: pd.DataFrame, base_stats: dict[str, Any], fs: int = FS_DEFAULT) -> dict[str, float]:
    """Extract 32 STFT ΔdB features + `position_tof_m` + Empty-Pipe Gate metrics from an aligned DataFrame."""
    sig = df["Amp_Avg"].values.astype(np.float64) if "Amp_Avg" in df.columns else df["Amp_1"].values.astype(np.float64)
    step_ids = df["Step_ID"].values

    feats: dict[str, float] = {}
    stft_vals: list[float] = []
    for s in range(1, 17):
        freq_hz = FREQS_HZ[s - 1]
        idx = np.where(step_ids == s)[0]
        if len(idx) == 0:
            e_diff, l_diff = 0.0, 0.0
        else:
            e_db, l_db = compute_step_stft_bands(sig, int(idx[0]), float(freq_hz), fs)
            e_diff = e_db - base_stats["stft_early_base"].get(s, 0.0)
            l_diff = l_db - base_stats["stft_late_base"].get(s, 0.0)
        feats[f"stft_early_db_{freq_hz}Hz"] = round(float(e_diff), 4)
        feats[f"stft_late_db_{freq_hz}Hz"] = round(float(l_diff), 4)
        stft_vals.extend([abs(e_diff), abs(l_diff)])

    feats["position_tof_m"] = compute_tof_position_m(sig, step_ids, base_stats, fs)
    feats["_abs_all_mean_db"] = float(np.mean(stft_vals)) if stft_vals else 0.0
    return feats


def load_input_file_to_df(file_path: Path) -> tuple[pd.DataFrame, int]:
    """Load either `.csv` (aligned logged format) or `.wav` (raw audio) into an aligned DataFrame."""
    ext = file_path.suffix.lower()
    if ext == ".csv":
        df = pd.read_csv(file_path)
        fs = FS_DEFAULT
        if "Time_s" in df.columns and len(df) > 10:
            dt = float(np.median(np.diff(df["Time_s"].values[:1000])))
            if dt > 0:
                fs = int(round(1.0 / dt))
        return df, fs
    if ext == ".wav":
        return align_wav_to_dataframe(file_path)
    raise ValueError(f"Unsupported input format '{ext}'. Please select a .wav or .csv file.")


def load_model_registry() -> list[dict[str, Any]]:
    """Read exported model registry from `app/models/registry.json`."""
    if not REGISTRY_PATH.exists():
        return []
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def round_to_blockage_level(pct_val: float) -> str:
    idx = int(np.clip(np.round((float(pct_val) - 25.0) / 25.0), 0, 3))
    return CLASS_ORDER[idx]


def run_inference(
    features: dict[str, float],
    model_meta: dict[str, Any],
    sediment_type: str = "Clay",
    empty_threshold_db: float = EMPTY_PIPE_ABS_MEAN_DB_THRESHOLD,
) -> dict[str, Any]:
    """
    Run Empty-Pipe (0%) Gate + selected `.joblib` ML model on extracted features.
    Returns unified prediction dict for the GUI:
      - predicted_level: '0%' | '25%' | '50%' | '75%' | '100%'
      - predicted_pct: float (0..100) for cross-sectional circle fill
      - tof_m: float or None (None if 0% clear pipe)
      - is_empty_pipe: bool
      - abs_mean_db: float
      - level_scores: dict[str, str]  (per-level display annotation)
      - task: 'regression' | 'classification'
      - summary_text: str
    """
    abs_mean = float(features.get("_abs_all_mean_db", 0.0))
    tof_m = float(features.get("position_tof_m", 0.0))

    # 1. Empty-Pipe (0%) Gate
    if abs_mean < empty_threshold_db:
        return {
            "predicted_level": "0%",
            "predicted_pct": 0.0,
            "tof_m": None,
            "is_empty_pipe": True,
            "abs_mean_db": abs_mean,
            "level_scores": {lvl: ("CLEAR PIPE" if lvl == "0%" else "") for lvl in ALL_LEVELS},
            "task": model_meta.get("task", "regression"),
            "summary_text": f"0% Empty Pipe (Mean |ΔdB| = {abs_mean:.2f} dB < {empty_threshold_db:.2f} dB)",
        }

    # 2. Load exported scikit-learn pipeline (or By-Sediment dict bundle)
    model_path = MODELS_DIR / f"{model_meta['id']}.joblib"
    if not model_path.exists():
        raise FileNotFoundError(f"Exported model file not found: {model_path}")
    obj = joblib.load(model_path)

    cols = list(model_meta["features"])
    row = {c: (sediment_type if c == "sediment_type" else features[c]) for c in cols}
    X_in = pd.DataFrame([row], columns=cols)

    # Unwrap By-Sediment specialist bundle
    if isinstance(obj, dict):
        if sediment_type not in obj:
            raise ValueError(f"Sediment '{sediment_type}' not in bundle keys: {list(obj.keys())}")
        est = obj[sediment_type]
    else:
        est = obj

    task = model_meta["task"]
    if task == "regression":
        raw_pred = float(est.predict(X_in)[0])
        clipped_pct = float(np.clip(raw_pred, 0.0, 100.0))
        pred_lvl = round_to_blockage_level(raw_pred)
        level_scores = {lvl: "" for lvl in ALL_LEVELS}
        level_scores[pred_lvl] = f"← {raw_pred:.1f}% (rounded)"
        return {
            "predicted_level": pred_lvl,
            "predicted_pct": clipped_pct,
            "tof_m": tof_m,
            "is_empty_pipe": False,
            "abs_mean_db": abs_mean,
            "level_scores": level_scores,
            "task": "regression",
            "summary_text": f"{pred_lvl} (Raw Regression: {raw_pred:.1f}%) | ToF: {tof_m:.2f} m",
        }

    # Classification
    pred_lvl = str(est.predict(X_in)[0])
    pred_pct = float(pred_lvl.replace("%", "")) if pred_lvl.endswith("%") else 0.0
    level_scores = {lvl: "" for lvl in ALL_LEVELS}
    level_scores["0%"] = "0.0%"
    if hasattr(est, "predict_proba"):
        probs = est.predict_proba(X_in)[0]
        classes = [str(c) for c in est.classes_]
        for cls_name, p in zip(classes, probs):
            if cls_name in level_scores:
                level_scores[cls_name] = f"{100.0 * float(p):.1f}%"
    else:
        level_scores[pred_lvl] = "SELECTED"

    return {
        "predicted_level": pred_lvl,
        "predicted_pct": pred_pct,
        "tof_m": tof_m,
        "is_empty_pipe": False,
        "abs_mean_db": abs_mean,
        "level_scores": level_scores,
        "task": "classification",
        "summary_text": f"{pred_lvl} (Classification) | ToF: {tof_m:.2f} m",
    }


# =============================================================================
# Live Audio Hardware Helpers (sounddevice — full-duplex 44.1 kHz parity)
# =============================================================================
def list_audio_devices(rescan: bool = False) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """
    Return (input_devices, output_devices) as lists of (device_id, '[id] name').
    Filters to a single Windows Host API (preferring MME, matching MATLAB audiodevinfo)
    so every Mic + Speaker combination is guaranteed PortAudio-compatible with zero duplicates.
    """
    import sounddevice as sd

    if rescan:
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass

    hostapis = sd.query_hostapis()
    preferred_api = None
    for api_name in ("MME", "Windows DirectSound", "Windows WASAPI"):
        for idx_api, api in enumerate(hostapis):
            if api.get("name") == api_name and api.get("devices"):
                preferred_api = idx_api
                break
        if preferred_api is not None:
            break

    devs = sd.query_devices()
    mics: list[tuple[int, str]] = []
    spks: list[tuple[int, str]] = []
    for idx, d in enumerate(devs):
        if preferred_api is not None and d.get("hostapi") != preferred_api:
            continue
        name = str(d.get("name", f"Device {idx}"))
        if int(d.get("max_input_channels", 0)) > 0:
            mics.append((idx, f"[{idx}] {name}"))
        if int(d.get("max_output_channels", 0)) > 0:
            spks.append((idx, f"[{idx}] {name}"))

    # Put OS default device first in each dropdown (avoiding Microsoft Sound Mapper if real device exists)
    try:
        def_in, def_out = sd.default.device
        mics.sort(key=lambda item: (0 if item[0] == def_in else 1, item[0]))
        spks.sort(key=lambda item: (0 if item[0] == def_out else 1, item[0]))
    except Exception:
        pass

    return mics, spks


def _play_and_record_once(
    play_buf: np.ndarray,
    fs: int,
    mic_device_id: int | None,
    spk_device_id: int | None,
) -> np.ndarray:
    """
    Synchronized playback & recording at `fs` Hz.
    Tries full-duplex `sd.playrec` first; falls back to separate `sd.rec` + `sd.play`
    if devices belong to different Host APIs (matching MATLAB audiorecorder + audioplayer).
    """
    import sounddevice as sd

    try:
        rec = sd.playrec(
            play_buf,
            samplerate=fs,
            channels=1,
            dtype="float32",
            device=(mic_device_id, spk_device_id),
        )
        sd.wait()
        return rec[:, 0].astype(np.float64)
    except Exception:
        # Fallback: start recording first, then play simultaneously on separate streams
        rec = sd.rec(len(play_buf), samplerate=fs, channels=1, dtype="float32", device=mic_device_id)
        sd.play(play_buf, samplerate=fs, device=spk_device_id)
        sd.wait()
        return rec[:, 0].astype(np.float64)


def record_live_session(
    mic_device_id: int | None,
    spk_device_id: int | None,
    num_repeats: int = 1,
    is_baseline: bool = False,
    stim_wav: Path = DEFAULT_STIMULUS_WAV,
    progress_cb=None,
) -> tuple[pd.DataFrame, int, Path]:
    """
    Play `stepped_tones_100mm_2waves_500ms_gap.wav` at 44,100 Hz while recording from the selected
    microphone via full-duplex `sounddevice.playrec`. Aligns each repeat, averages coherently,
    and saves strictly inside `app/sessions/<timestamp>/` (or `app/calibration/` if `is_baseline`).
    """
    import sounddevice as sd

    if not stim_wav.exists():
        raise FileNotFoundError(f"Stimulus WAV not found: {stim_wav}")

    stim_sig, fs = _read_wav_mono_float(stim_wav)
    # Add 0.35 s trailing silence so the final 1800 Hz echo tail is fully captured
    tail = np.zeros(int(round(0.35 * fs)), dtype=np.float32)
    play_buf = np.concatenate([stim_sig.astype(np.float32), tail])

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    if is_baseline:
        out_dir = CALIBRATION_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        prefix = f"custom_baseline_{ts}"
    else:
        out_dir = SESSIONS_DIR / ts
        out_dir.mkdir(parents=True, exist_ok=True)
        prefix = "live_test"

    num_repeats = max(1, min(10, int(num_repeats)))
    device_pair = (mic_device_id, spk_device_id)
    aligned_dfs: list[pd.DataFrame] = []

    for r in range(1, num_repeats + 1):
        if progress_cb:
            progress_cb(f"Recording repeat {r}/{num_repeats} ({len(play_buf)/fs:.1f}s)...")
        rec_mono = _play_and_record_once(play_buf, fs, mic_device_id, spk_device_id)

        wav_out = out_dir / (f"{prefix}_rep{r}.wav" if num_repeats > 1 else f"{prefix}.wav")
        pcm16 = np.clip(rec_mono, -1.0, 1.0)
        wavfile.write(str(wav_out), fs, (pcm16 * 32767.0).astype(np.int16))

        df_r, _ = align_wav_to_dataframe(wav_out, stim_wav)
        aligned_dfs.append(df_r)

    # Coherent ensemble average across repeats
    min_len = min(len(d) for d in aligned_dfs)
    base_df = aligned_dfs[0].iloc[:min_len].copy()
    rep_mat = np.column_stack([d["Amp_1"].values[:min_len] for d in aligned_dfs])
    for r in range(num_repeats):
        base_df[f"Amp_{r+1}"] = rep_mat[:, r]
    base_df["Amp_Avg"] = np.mean(rep_mat, axis=1)

    csv_out = out_dir / f"{prefix}.csv"
    base_df.to_csv(csv_out, index=False)
    return base_df, fs, csv_out
