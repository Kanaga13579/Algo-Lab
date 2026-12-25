"""Bug C (2026-12-24): a replay given a data folder must not silently become a random walk when a CSV is missing.
Synthetic data needs an explicit request: no data folder (programmatic), or the CLI's --synthetic flag."""
import pandas as pd
import pytest

from algolab.framework.e2e import build_data, main


def _write_csv(path, index, base):
    df = pd.DataFrame({"time": index, "open": base, "high": base + 0.0005, "low": base - 0.0005,
                       "close": base, "tick_volume": 1.0})
    df.to_csv(path, index=False)


def test_missing_csv_with_a_data_folder_raises(tmp_path):
    _write_csv(tmp_path / "EURUSD_M15.csv", pd.date_range("2026-01-05", periods=300, freq="15min"), 1.1)
    with pytest.raises(FileNotFoundError, match="USDCHF_H4|EURUSD_H4"):
        build_data(["EURUSD"], 800, 7, tmp_path, tfs=("M15", "H4"))


def test_empty_folder_for_a_pair_fails_closed(tmp_path):
    # Deterministic: an empty folder, not the real data/ folder, so this does not change when CSVs are exported.
    with pytest.raises(FileNotFoundError, match="USDCHF_M15.csv"):
        build_data(["USDCHF"], 800, 7, tmp_path, tfs=("M15", "H4"))


def test_partial_folder_for_a_pair_fails_closed(tmp_path):
    _write_csv(tmp_path / "USDCHF_M15.csv", pd.date_range("2026-01-05", periods=300, freq="15min"), 0.9)
    with pytest.raises(FileNotFoundError, match="USDCHF_H4.csv"):   # M15 present, H4 absent: still no fallback
        build_data(["USDCHF"], 800, 7, tmp_path, tfs=("M15", "H4"))


def test_no_data_folder_is_the_explicit_synthetic_path():
    _, _, source = build_data(["EURUSD"], 800, 7, None, tfs=("M5",))
    assert source.startswith("SYNTHETIC")


def test_cli_fails_on_missing_csv_without_the_synthetic_flag(tmp_path):
    with pytest.raises(FileNotFoundError):
        main(["--symbols", "EURUSD", "--types", "seq_ocl", "--data-dir", str(tmp_path),
              "--out", str(tmp_path / "out"), "--no-prop", "--balance", "100000"])


def test_cli_synthetic_flag_allows_the_wiring_run(tmp_path):
    rc = main(["--symbols", "EURUSD", "--types", "seq_ocl", "--data-dir", str(tmp_path), "--synthetic",
               "--bars", "400", "--out", str(tmp_path / "out"), "--no-prop", "--balance", "100000"])
    assert rc in (0, 1)                      # it ran (PASS or FAIL on checks); it did not refuse the missing CSVs
