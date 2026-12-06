import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
spec = importlib.util.spec_from_file_location("adj", ROOT / "scripts" / "adjudicate_labels.py")
adj = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adj)


def rows():
    return [{"draft_id": "1", "sentence_id": "1", "sentence": "Hello!", "label": "not_factual"},
            {"draft_id": "1", "sentence_id": "2", "sentence": "You can easily buy things now.", "label": "supported"},
            {"draft_id": "1", "sentence_id": "3", "sentence": "Please tell us more, we will help.", "label": "Supported"}]


def test_changes_are_applied_and_logged_with_the_old_label():
    new, log = adj.apply_changes(rows(), [(1, 2, "unsupported", "You can easily buy", "not in the passages"),
                                          (1, 3, "not_factual", "Please tell us", "offer of help")])
    assert [r["label"] for r in new] == ["not_factual", "unsupported", "not_factual"]
    assert [(c["old"], c["new"]) for c in log] == [("supported", "unsupported"), ("supported", "not_factual")]


def test_a_wrong_id_or_text_is_refused():
    with pytest.raises(SystemExit):
        adj.apply_changes(rows(), [(1, 2, "unsupported", "Something else", "x")])
    with pytest.raises(SystemExit):
        adj.apply_changes(rows(), [(9, 9, "unsupported", "x", "x")])


def test_log_says_the_changes_followed_seeing_the_verifier(tmp_path):
    _, log = adj.apply_changes(rows(), [(1, 2, "unsupported", "You can easily buy", "not in the passages")])
    adj.write_log(log, tmp_path / "log.md")
    text = (tmp_path / "log.md").read_text(encoding="utf-8")
    assert "after seeing the verifier" in text and "| 1 | 2 | supported | unsupported |" in text


def test_audit_samples_only_sentences_both_called_supported(tmp_path, monkeypatch):
    monkeypatch.setattr(adj, "RESULTS", tmp_path)
    (tmp_path / "final_label_key.json").write_text(json.dumps({"1": {"system": "full", "ticket_id": 5}}))
    sentences = [{"id": 1, "text": "Hello!", "label": "not_factual", "rule_flags": []},
                 {"id": 2, "text": "You can cancel [1].", "label": "supported", "rule_flags": []},
                 {"id": 3, "text": "A claim.", "label": "unsupported", "rule_flags": []},
                 {"id": 4, "text": "Another fact [1].", "label": "supported", "rule_flags": []}]
    (tmp_path / "final_drafts.json").write_text(json.dumps({"records": {"full|5": {"sentences": sentences,
                                                            "passages": [["d", "passage text", 0.9]]}}}))
    with open(tmp_path / "final_labels_sentences.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["draft_id", "sentence_id", "sentence", "label"])
        w.writerows([[1, 1, "Hello!", "not_factual"], [1, 2, "You can cancel.", "supported"],
                     [1, 3, "A claim.", "supported"], [1, 4, "Another fact.", "supported"]])
    assert adj.write_audit(tmp_path / "audit.md", 10) == 2                  # sentences 2 and 4 only
    text = (tmp_path / "audit.md").read_text(encoding="utf-8")
    assert "You can cancel." in text and "A claim." not in text and "passage text" in text