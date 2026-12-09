import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("clean_data", ROOT / "scripts" / "clean_data.py")
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)


def row(ticket_id, instruction, response):
    return {"ticket_id": ticket_id, "instruction": instruction, "response": response}


def test_the_same_ticket_always_gets_the_same_values():
    r = row(7, "cancel {{Order Number}}", "Order {{Order Number}} for {{Person Name}}.")
    assert cd.clean_row(dict(r)) == cd.clean_row(dict(r))
    other = cd.clean_row(row(8, "cancel {{Order Number}}", "x"))
    assert other["instruction"] != cd.clean_row(dict(r))["instruction"]


def test_a_value_is_the_same_in_the_question_and_the_answer():
    out = cd.clean_row(row(7, "cancel {{Order Number}}", "I will cancel {{Order Number}} now."))
    number = out["instruction"].split()[-1]
    assert number.startswith("ORD-") and number in out["response"]


def test_an_answer_asks_for_information_the_customer_did_not_give():
    out = cd.clean_row(row(7, "I want to cancel", "Please send your {{Order Number}}."))
    assert out["response"] == "Please send your order number."


def test_a_number_written_in_the_question_is_reused_in_the_answer():
    out = cd.clean_row(row(7, "I need bill #00108", "Here is invoice {{Invoice Number}}."))
    assert "00108" in out["response"]


def test_store_facts_and_no_braces_left():
    out = cd.clean_row(row(3, "{{Customer Support Phone Number}}", "Call {{Customer Support Phone Number}} or {{Website URL}}."))
    assert "+91 00000 00000" in out["response"] and "www.shopease.example" in out["response"]
    assert "{" not in out["instruction"] + out["response"]


def test_the_account_type_placeholder_becomes_the_store_name():
    out = cd.clean_row(row(3, "where to create a {{Account Type}} account?", "x"))
    assert out["instruction"] == "where to create a ShopEase account?"


def test_account_tiers_written_as_plain_text_in_the_raw_data_are_left_alone():
    out = cd.clean_row(row(3, "where to create a Premium account?", "Open {{Settings}}."))
    assert out["instruction"] == "where to create a Premium account?"
    assert out["response"] == "Open Account Settings."


def test_tidy_repairs_the_known_glitches():
    assert cd.tidy("a '{Cancel Order}}' option") == "a 'Cancel Order' option"
    assert cd.tidy("logging into your the ShopEase portal") == "logging into your ShopEase portal"
    assert cd.tidy("go to the 'My Orders' or 'My Orders' section") == "go to the 'My Orders' section"


def write_split(folder, names=("past", "dev", "test", "abstain")):
    for name in names:
        pd.DataFrame({"ticket_id": [1, 2], "instruction": ["cancel {{Order Number}}", "hello"],
                      "response": ["ok {{Order Number}}", "fine"]}).to_csv(folder / f"{name}.csv", index=False)


def test_main_cleans_every_split_and_the_checks_pass(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cd, "PROCESSED", tmp_path)
    write_split(tmp_path)
    cd.main()
    for name in cd.NAMES:
        d = pd.read_csv(tmp_path / f"{name}_clean.csv", keep_default_na=False)
        assert list(d["ticket_id"]) == [1, 2] and "{" not in " ".join(d["instruction"] + d["response"])
    assert "braces 0 | empty 0" in capsys.readouterr().out


def test_the_checks_stop_the_script_when_braces_or_empty_text_remain(tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "PROCESSED", tmp_path)
    write_split(tmp_path)
    cd.main()
    bad = pd.read_csv(tmp_path / "past_clean.csv", keep_default_na=False)
    bad.loc[0, "response"] = "still {{open}}"
    bad.to_csv(tmp_path / "past_clean.csv", index=False)
    with pytest.raises(AssertionError):
        cd.check_outputs()