import importlib.util
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("split_data", ROOT / "scripts" / "split_data.py")
sd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sd)

KEPT = [f"intent_{i}" for i in range(23)]


def raw_frame(per_intent=30):
    rows = []
    for intent in KEPT + sd.LEFT_OUT:
        for i in range(per_intent):
            rows.append({"flags": "BLQZ" if i % 3 else "B", "instruction": f"{intent} question {i}", "category": "C",
                         "intent": intent, "response": f"{intent} answer {i}"})
    return pd.DataFrame(rows)


def test_prepare_frame_adds_flag_columns_and_row_number_ids_last():
    df = sd.prepare_frame(raw_frame(2))
    assert list(df.columns)[:5] == ["flags", "instruction", "category", "intent", "response"]
    assert list(df.columns)[5:-1] == [f"flag_{c}" for c in sd.FLAG_LETTERS] and df.columns[-1] == "ticket_id"
    assert list(df["ticket_id"]) == list(range(len(df)))
    assert df.loc[0, "flag_B"] and not df.loc[0, "flag_Z"]


def test_split_sizes_and_isolation():
    parts = sd.make_splits(sd.prepare_frame(raw_frame()))
    assert len(parts["test"]) == 23 * 4 and len(parts["dev"]) == 23 * 2 and len(parts["abstain"]) == 30
    assert len(parts["past"]) == 23 * 30 - 23 * 6
    sd.check_splits(parts)                                            # raises if anything overlaps or leaks
    assert set(parts["abstain"]["intent"]) <= set(sd.LEFT_OUT)
    assert (parts["test"].groupby("intent").size() == 4).all()


def test_the_split_is_identical_on_every_run():
    df = sd.prepare_frame(raw_frame())
    a, b = sd.make_splits(df), sd.make_splits(df)
    for name in sd.NAMES:
        assert list(a[name]["ticket_id"]) == list(b[name]["ticket_id"])


def test_check_splits_catches_overlap_and_leaks():
    parts = sd.make_splits(sd.prepare_frame(raw_frame()))
    leaky = dict(parts, dev=pd.concat([parts["dev"], parts["test"].head(1)]))
    with pytest.raises(AssertionError):
        sd.check_splits(leaky)
    left_out_row = parts["abstain"].head(1)
    with pytest.raises(AssertionError):
        sd.check_splits(dict(parts, past=pd.concat([parts["past"], left_out_row])))


def test_main_writes_the_four_files_and_compare_reports_identical_bytes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sd, "RAW", tmp_path / "raw.csv")
    monkeypatch.setattr(sd, "PROCESSED", tmp_path / "processed")
    raw_frame().to_csv(tmp_path / "raw.csv", index=False)
    monkeypatch.setattr("sys.argv", ["split_data.py"])
    sd.main()
    assert all((tmp_path / "processed" / f"{n}.csv").exists() for n in sd.NAMES)
    backup = tmp_path / "backup"
    backup.mkdir()
    for n in sd.NAMES:
        (backup / f"{n}.csv").write_bytes((tmp_path / "processed" / f"{n}.csv").read_bytes())
    monkeypatch.setattr("sys.argv", ["split_data.py", "--compare", str(backup)])
    sd.main()
    out = capsys.readouterr().out
    assert out.count("identical bytes: True") == 4