import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
spec = importlib.util.spec_from_file_location("final_evaluation", ROOT / "scripts" / "final_evaluation.py")
fe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fe)

META = {"drafter": "d", "verifier": "v"}


def ticket(tid, split="test", gold=("cancel-order",)):
    return {"ticket_id": tid, "intent": "cancel_order", "query": f"question {tid}", "split": split, "gold_docs": list(gold)}


def sent(i, text, label="supported", flags=()):
    return {"id": i, "text": text, "label": label, "rule_flags": list(flags)}


def result(outcome="answered", sentences=None, draft="Hello! You can cancel [1].", doc="cancel-order"):
    return {"outcome": outcome, "draft": draft, "passages": [[doc, "passage text **bold**", 0.8]],
            "sentences": sentences if sentences is not None else [sent(1, "Hello!", "not_factual"), sent(2, "You can cancel [1].")]}


class Counting:
    def __init__(self, fn=None):
        self.calls, self.fn = 0, fn or (lambda q: result())

    def __call__(self, query):
        self.calls += 1
        return self.fn(query)


def test_wilson_interval_behaves():
    lo, hi = fe.wilson(10, 10)
    assert hi == 1.0 and 0.6 < lo < 1.0
    assert fe.fmt(0, 0) == "n/a"
    assert "0/20 = 0.00" in fe.fmt(0, 20)


def test_run_all_saves_progress_and_resumes_without_repeating(tmp_path):
    path = tmp_path / "drafts.json"
    base, full = Counting(), Counting()
    tickets = [ticket(1), ticket(2)]
    assert fe.run_all(tickets, {"baseline": base, "full": full}, path, META, log=lambda *a: None)
    assert base.calls == full.calls == 2
    assert set(json.loads(path.read_text())["records"]) == {"baseline|1", "baseline|2", "full|1", "full|2"}
    base2, full2 = Counting(), Counting()
    assert fe.run_all(tickets, {"baseline": base2, "full": full2}, path, META, log=lambda *a: None)
    assert base2.calls == full2.calls == 0                        # everything was already done


def test_run_all_stops_after_repeated_failures_and_continues_later(tmp_path):
    path = tmp_path / "drafts.json"

    def broken(q):
        raise RuntimeError("overloaded")
    tickets = [ticket(1), ticket(2), ticket(3)]
    done = fe.run_all(tickets, {"full": Counting(broken)}, path, META, log=lambda *a: None, max_fail=2)
    assert done is False
    healthy = Counting()
    assert fe.run_all(tickets, {"full": healthy}, path, META, log=lambda *a: None)
    assert healthy.calls == 3


def test_run_all_refuses_to_mix_runs_with_different_settings(tmp_path):
    path = tmp_path / "drafts.json"
    fe.run_all([ticket(1)], {"full": Counting()}, path, META, log=lambda *a: None)
    with pytest.raises(SystemExit):
        fe.run_all([ticket(1)], {"full": Counting()}, path, {"drafter": "other", "verifier": "v"}, log=lambda *a: None)


def make_records():
    recs = {}

    def add(system, t, res):
        recs[f"{system}|{t['ticket_id']}"] = {"system": system, "split": t["split"], "ticket_id": t["ticket_id"],
                                              "intent": "cancel_order", "query": "q", "gold_docs": t["gold_docs"], **res}
    t1, t2, t3 = ticket(1), ticket(2), ticket(3)
    bad = [sent(1, "You get a discount.", "unsupported"), sent(2, "You can cancel.")]
    add("baseline", t1, result(sentences=bad, draft="plain", doc="cancel-order"))
    add("full", t1, result())
    add("baseline", t2, result(sentences=[sent(1, "Refunds take 9 days.", "supported", ["9"])], doc="other-doc"))
    add("full", t2, result("refused", sentences=[], draft="", doc="other-doc"))
    add("baseline", t3, result(sentences=bad))
    add("full", t3, result(sentences=[sent(1, "You can cancel.")]))
    a1 = ticket(10, "abstain_final", ())
    add("baseline", a1, result(draft="plain"))
    add("full", a1, result("refused", sentences=[], draft=""))
    return recs


def test_summary_numbers():
    s = fe.summarize(make_records())
    base, full = s["test|baseline"], s["test|full"]
    assert base["answered"] == 3 and full["outcomes"] == {"answered": 2, "refused": 1}
    assert base["unsupported_sentences"] == 2 and base["factual_sentences"] == 5
    assert base["answered_with_unsupported"] == 2 and base["answered_with_any_flag"] == 3
    assert full["unsupported_sentences"] == 0
    assert base["gold_doc_in_passages"] == 2 and full["gold_doc_in_passages"] == 2
    assert full["cites_gold_doc"] == (2, 2)
    assert s["paired_test_tickets_both_answered"] == {"baseline_more_unsupported": 2}
    assert s["abstain_final|baseline"]["outcomes"] == {"answered": 1}
    assert s["abstain_final|full"]["outcomes"] == {"refused": 1}


def test_print_summary_runs(capsys):
    fe.print_summary(fe.summarize(make_records()))
    out = capsys.readouterr().out
    assert "answered a question the documents do not cover: 1/1" in out


def test_labelling_sheets_are_blind_and_consistent(tmp_path):
    MARK = {"baseline": "alpha", "full": "omega"}      # texts differ, but never name the system
    recs = {}
    for tid in range(1, 31):
        for system in ("baseline", "full"):
            recs[f"{system}|{tid}"] = {"system": system, "split": "test", "ticket_id": tid, "intent": "x",
                                       "query": f"customer question {tid}", "gold_docs": ["d"],
                                       **result(draft=f"Hello! You can cancel [1] **now**. ({MARK[system]})",
                                                sentences=[sent(1, "Hello!", "not_factual"),
                                                           sent(2, f"You can cancel [1] **now** ({MARK[system]}).")])}
    drafts, sentences = fe.export_labels(recs, tmp_path, n=20, seed=5)
    assert (drafts, sentences) == (40, 80)
    text = "".join((tmp_path / f).read_text(encoding="utf-8-sig") for f in
                   ("final_labels_sentences.csv", "final_labels_drafts.csv", "final_labelling_view.md"))
    assert "baseline" not in text and "full" not in text                       # no system names anywhere
    assert "[1] You" not in text and "cancel [1]" not in text                    # no citation markers in the drafts
    assert "**now**" not in text and "**bold**" not in text                      # no bold marks from the drafts
    key = json.loads((tmp_path / "final_label_key.json").read_text())
    assert len(key) == 40 and sorted(v["system"] for v in key.values()).count("full") == 20
    rows = list(csv.DictReader(open(tmp_path / "final_labels_sentences.csv", encoding="utf-8-sig")))
    assert all(r["label"] == "" for r in rows) and rows[0]["draft_id"] == "1"
    again = tmp_path / "again"
    fe.export_labels(recs, again, n=20, seed=5)
    assert (again / "final_label_key.json").read_text() == (tmp_path / "final_label_key.json").read_text()


class FakeLLM:
    model = "fake"

    def __init__(self, text=None, labels=None):
        self.text, self.labels, self.calls = text, labels, 0

    def generate(self, prompt, system=None):
        self.calls += 1
        if self.labels is not None:
            return json.dumps([{"id": i, "label": lab, "passage": None} for i, lab in enumerate(self.labels, 1)])
        return self.text


class FakeBM25:
    def search_chunks(self, query, k=2):
        return [("cancel-order", "You can cancel an order before dispatch.", 3.2)]


def test_baseline_runner_always_answers_and_verifies_even_when_the_draft_has_a_question_mark():
    drafter = FakeLLM(text="Hello! Could you share your order number? You can cancel before dispatch.")
    verifier = FakeLLM(labels=["not_factual", "not_factual", "supported"])
    out = fe.make_baseline_runner(FakeBM25(), drafter, verifier)("cancel please")
    assert out["outcome"] == "answered" and verifier.calls == 1
    assert [s["label"] for s in out["sentences"]] == ["not_factual", "not_factual", "supported"]


def test_baseline_runner_exempts_boilerplate_like_the_product_does():
    drafter = FakeLLM(text="You can cancel before dispatch. Customer support can help with the rest.")
    verifier = FakeLLM(labels=["supported", "unsupported"])
    out = fe.make_baseline_runner(FakeBM25(), drafter, verifier)("cancel please")
    assert [s["label"] for s in out["sentences"]] == ["supported", "not_factual"]


def test_full_runner_reshapes_the_pipeline_output():
    class FakePipeline:
        def run(self, query):
            return {"outcome": "answered", "draft_text": "Fine [1].", "passages": [{"doc_id": "d", "text": "t", "score": 0.5}],
                    "sentences": [sent(1, "Fine [1].")]}
    out = fe.make_full_runner(FakePipeline())("q")
    assert out == {"outcome": "answered", "draft": "Fine [1].", "passages": [["d", "t", 0.5]],
                   "sentences": [sent(1, "Fine [1].")]}