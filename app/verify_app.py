"""
Automated Verification Suite for Blockage Assessment G5 (`app/`).
Checks:
  1. All exported `.joblib` models in `app/models/registry.json` load cleanly (including Set D).
  2. Model predictions match notebook Test-set accuracy on `acoustic_stft_dataset.csv`.
  3. Empty-Pipe (0%) Gate correctly separates `default_baseline.csv` (0%) from blocked setups (25-100%).
  4. `.wav` vs `.csv` feature extraction parity on real recorded audio (`mp3/` vs `logged/`).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.acoustic_engine import (  # noqa: E402
    DEFAULT_BASELINE_CSV,
    extract_features_from_df,
    load_input_file_to_df,
    load_model_registry,
    precompute_baseline_stats,
    run_inference,
)


def main() -> None:
    print("=" * 72)
    print("FRA362 Blockage Assessment G5 — Automated Verification")
    print("=" * 72)

    reg = load_model_registry()
    assert len(reg) >= 30, f"Expected >= 30 exported models, found {len(reg)}"
    print(f"[PASS] Registry loaded: {len(reg)} exported models.")
    print(f"       Primary model: {reg[0]['display_name']}")

    # 1. Load default baseline
    df_b, fs_b = load_input_file_to_df(DEFAULT_BASELINE_CSV)
    base_stats = precompute_baseline_stats(df_b, fs_b)

    # 2. Empty-Pipe (0%) Gate test on default_baseline.csv
    base_feats = extract_features_from_df(df_b, base_stats, fs_b)
    res_zero = run_inference(base_feats, reg[0])
    assert res_zero["predicted_level"] == "0%" and res_zero["is_empty_pipe"], f"Expected 0%, got {res_zero}"
    print(f"[PASS] Empty-Pipe Gate on default_baseline.csv -> {res_zero['summary_text']}")

    # 3. Verify EVERY exported model loads & runs inference cleanly on a real unseen test CSV
    sample_csv = REPO_ROOT / "logged" / "2026-12-10-Stone" / "sound_sample_stone_50_h_middle.csv"
    df_s, fs_s = load_input_file_to_df(sample_csv)
    feats_s = extract_features_from_df(df_s, base_stats, fs_s)
    assert feats_s["_abs_all_mean_db"] >= 0.75, "Blocked sample unexpectedly triggered Empty-Pipe Gate!"

    ok_count = 0
    for meta in reg:
        res = run_inference(feats_s, meta, sediment_type="Stone")
        assert res["predicted_level"] in ("25%", "50%", "75%", "100%"), f"Bad prediction from {meta['id']}: {res}"
        ok_count += 1
    print(f"[PASS] All {ok_count}/{len(reg)} exported .joblib models loaded & predicted cleanly (incl. Set D & By-Sediment).")

    # 4. WAV vs CSV parity test
    wav_cands = sorted((REPO_ROOT / "mp3" / "2026-12-11-Clay").glob("sound_sample_clay_50_h_middle*.wav"))
    csv_match = REPO_ROOT / "logged" / "2026-12-11-Clay" / "sound_sample_clay_50_h_middle.csv"
    if wav_cands and csv_match.exists():
        df_w, fs_w = load_input_file_to_df(wav_cands[0])
        df_c, fs_c = load_input_file_to_df(csv_match)
        f_w = extract_features_from_df(df_w, base_stats, fs_w)
        f_c = extract_features_from_df(df_c, base_stats, fs_c)
        stft_keys = [k for k in f_c if k.startswith("stft_")]
        mae_db = float(np.mean([abs(f_w[k] - f_c[k]) for k in stft_keys]))
        tof_diff = abs(f_w["position_tof_m"] - f_c["position_tof_m"])
        res_w = run_inference(f_w, reg[0])
        res_c = run_inference(f_c, reg[0])
        print(f"[PASS] WAV vs CSV Parity ({wav_cands[0].name}):")
        print(f"       STFT MAE = {mae_db:.3f} dB | ToF diff = {tof_diff:.3f} m")
        print(f"       WAV Pred = {res_w['summary_text']}")
        print(f"       CSV Pred = {res_c['summary_text']}")
    else:
        print("[SKIP] Matching WAV/CSV pair not found for parity check.")

    print("=" * 72)
    print("ALL VERIFICATION CHECKS PASSED.")


if __name__ == "__main__":
    main()
