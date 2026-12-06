import csv
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
spec = importlib.util.spec_from_file_location("fel", ROOT / "scripts" / "final_eval_labels.py")
fel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fel)


def s(i, text, label, flags=()):
    return {"id": i, "text": text, "label": label, "rule_flags": list(flags)}


RECORDS = {
    "baseline|1": {"sentences": [s(1, "Hello!", "not_factual"), s(2, "You get a free gift.", "unsupported"), s(3, "You can cancel.", "supported")]},
    "full|1": {"sentences": [s(1, "You can cancel.", "supported"), s(2, "Refunds take 9 days.", "supported", ["9"])]},
}
KEY = {"1": {"system": "baseline", "ticket_id": 1}, "2": {"system": "full", "ticket_id": 1}}
HAND = {(1, 1): "not_factual", (1, 2): "unsupported", (1, 3): "supported",
        (2, 1): "supported", (2, 2): "unsupported"}
DRAFT = {1: "partly", 2: "yes"}


def test_numbers_for_both_systems_and_the_verifier():
    a = fel.analyze(HAND, DRAFT, KEY, RECORDS)
    base, full = a["systems"]["baseline"], a["systems"]["full"]
    assert base["hand_unsupported"] == 1 and base["factual_sentences"] == 2
    assert base["unsupported_reaching_agent_without_warning"] == 1          # the baseline shows no warnings
    assert full["hand_unsupported"] == 1 and full["unsupported_reaching_agent_without_warning"] == 0   # caught by the number check
    v = a["verifier_vs_hand"]
    assert v["true_unsupported_found"] == (1, 2)                            # the verifier missed the 9 days sentence
    assert v["any_warning_found"] == (2, 2)                                 # but the number check warned about it
    assert v["false_alarms_on_supported"] == (0, 2)
    assert a["paired_by_ticket"]["equal"] == 1 and a["paired_by_ticket"]["answer_quality_full_better"] == 1
    assert any(d["text"] == "Refunds take 9 days." for d in a["disagreements"])


def write_csv(path, rows, sep=","):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=sep)
        w.writerows(rows)


def test_loader_accepts_tabs_and_capital_letters_and_reports_blanks(tmp_path):
    write_csv(tmp_path / "s.csv", [["draft_id", "sentence_id", "sentence", "label"], [1, 1, "Hi", "Not factual"],
                                   [1, 2, "x", ""], [1, 3, "y", "Supported"]])
    write_csv(tmp_path / "d.csv", [["draft_id", "query", "draft", "answers_question"], [1, "q", "d", "Yes"], [2, "q", "d", ""]], sep="\t")
    sent, drafts, problems = fel.load_labels(tmp_path / "s.csv", tmp_path / "d.csv")
    assert sent[(1, 1)] == "not_factual" and sent[(1, 3)] == "supported" and drafts[1] == "yes"
    assert len(problems) == 2 and "draft 1, sentence 2" in problems[0] and "draft 2" in problems[1]


def test_report_prints(capsys):
    fel.print_report(fel.analyze(HAND, DRAFT, KEY, RECORDS))
    out = capsys.readouterr().out
    assert "verifier against your hand labels" in out and "disagree" in out


def test_boilerplate_rule_catches_greetings_signoffs_and_leadins_but_not_facts():
    for text in ["To place an order:", "ShopEase Support Team", "ShopEase Support", "Thank you for reaching out to ShopEase.",
                 "We are sorry to hear you are experiencing payment issues.",
                 "If you need any assistance while placing your order, please feel free to reach out.",
                 "If you need any further assistance, please let us know!", "We would be happy to help you with your purchase.",
                 "Customer support can help with the rest.", "Hello!"]:
        assert fel.is_boilerplate(text), text
    for text in ["You can cancel an order at any time before it is dispatched [1].",
                 "Refunds go back to your payment method within 5 to 7 business days.",
                 "Open **My Orders** and click **Cancel Order**."]:
        assert not fel.is_boilerplate(text), text


def test_normalisation_only_changes_supported_boilerplate_and_reports_it():
    records = {"baseline|1": {"sentences": [s(1, "Thank you for reaching out.", "not_factual"), s(2, "You can cancel.", "supported"),
                                            s(3, "ShopEase Support Team", "supported"), s(4, "Free gift!", "unsupported")]}}
    key = {"1": {"system": "baseline", "ticket_id": 1}}
    hand = {(1, 1): "supported", (1, 2): "supported", (1, 3): "supported", (1, 4): "unsupported"}
    new, changes = fel.normalise_boilerplate(hand, key, records)
    assert new == {(1, 1): "not_factual", (1, 2): "supported", (1, 3): "not_factual", (1, 4): "unsupported"}
    assert [c["sentence"] for c in changes] == [1, 3]


def test_sentences_with_contact_details_are_not_boilerplate():
    assert not fel.is_boilerplate("If you need further assistance, please feel free to contact support at +91 00000 00000.")
    assert not fel.is_boilerplate("Please feel free to write to support@shopease.example (Monday to Friday, 9 AM to 6 PM).")
    assert fel.is_boilerplate("If you need further assistance, please feel free to reach out.")


def test_precision_counts_flags_on_not_factual_sentences_too():
    records = {"baseline|1": {"sentences": [s(1, "Free gift.", "unsupported"), s(2, "We will be happy to assist you.", "unsupported"),
                                            s(3, "You can cancel.", "supported")]},
               "full|1": {"sentences": [s(1, "You can cancel.", "supported")]}}
    key = {"1": {"system": "baseline", "ticket_id": 1}, "2": {"system": "full", "ticket_id": 1}}
    hand = {(1, 1): "unsupported", (1, 2): "not_factual", (1, 3): "supported", (2, 1): "supported"}
    v = fel.analyze(hand, {1: "yes", 2: "yes"}, key, records)["verifier_vs_hand"]
    assert v["flag_precision"] == (1, 2) and v["false_flags_on_not_factual"] == 1