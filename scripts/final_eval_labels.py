"""Analyse your hand labels of the 40 blind drafts against the verifier. Run ONLY after both label files are complete:
    python scripts/final_eval_labels.py
Needs: results/final_labels_sentences.csv, results/final_labels_drafts.csv, results/final_label_key.json,
       results/final_drafts.json"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")
from final_evaluation import fmt, save_json
from textutil import to_customer_text

RESULTS = Path("results")
SENTENCE_LABELS = {"supported", "unsupported", "not_factual"}
DRAFT_LABELS = {"yes", "partly", "no"}


def read_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        sep = "\t" if "\t" in f.readline() else ","
        f.seek(0)
        return list(csv.DictReader(f, delimiter=sep))


def load_labels(sentences_path, drafts_path):
    sent, drafts, problems = {}, {}, []
    for r in read_rows(sentences_path):
        label = r["label"].strip().lower().replace(" ", "_")
        if label not in SENTENCE_LABELS:
            problems.append(f"sentence label missing or invalid: draft {r['draft_id']}, sentence {r['sentence_id']}")
        sent[(int(r["draft_id"]), int(r["sentence_id"]))] = label
    for r in read_rows(drafts_path):
        label = r["answers_question"].strip().lower()
        if label not in DRAFT_LABELS:
            problems.append(f"draft label missing or invalid: draft {r['draft_id']}")
        drafts[int(r["draft_id"])] = label
    return sent, drafts, problems


# Sentences with no factual content, by the rubric: lead-ins, sign-offs, thanks, apologies, offers of help.
BOILERPLATE = [re.compile(p, re.I) for p in (
    r":$",                                                       # "To place an order:"
    r"^(best regards,?\s*)?shopease( customer)?( support)?( team)?\.?!?$",   # signature
    r"^(hello|hi|dear)\b",
    r"^(thank you|thanks)\b",
    r"^(we are|we're|i am|i'm)\s+(so |very |truly )?sorry\b",
    r"\b(feel free to (reach out|contact)|please let us know|do not hesitate|don't hesitate)\b",
    r"^(we|i) (would|will) be (happy|glad) to help\b",
    r"^customer support can help with the rest",
)]


CONTACT_FACT = re.compile(r"\+\d|@|www\.|\b\d{1,2}\s?(am|pm)\b", re.I)      # phone, email, website, opening hours


def is_boilerplate(text):
    text = to_customer_text(text).strip()
    if CONTACT_FACT.search(text):                    # a sentence that gives contact details states checkable facts
        return False
    return any(p.search(text) for p in BOILERPLATE)


def normalise_boilerplate(sent_labels, key, records):
    """Apply the rubric mechanically: a sentence you labelled 'supported' that is pure boilerplate becomes 'not_factual'.
    Returns the new labels and the list of changes (so the write-up can disclose them)."""
    out, changes = dict(sent_labels), []
    for draft_id, info in key.items():
        for sentence in records[f"{info['system']}|{info['ticket_id']}"]["sentences"]:
            k = (int(draft_id), sentence["id"])
            if out[k] == "supported" and is_boilerplate(sentence["text"]):
                out[k] = "not_factual"
                changes.append({"draft": int(draft_id), "sentence": sentence["id"], "text": sentence["text"]})
    return out, changes


def analyze(sent_labels, draft_labels, key, records):
    """Join the hand labels with the verifier's labels and compute every number we report."""
    rows = []
    for draft_id, info in key.items():
        draft_id = int(draft_id)
        rec = records[f"{info['system']}|{info['ticket_id']}"]
        for s in rec["sentences"]:
            hand = sent_labels[(draft_id, s["id"])]
            rows.append({"draft": draft_id, "system": info["system"], "ticket": info["ticket_id"], "sid": s["id"],
                         "text": s["text"], "hand": hand, "verifier": s["label"],
                         "rule": bool(s["rule_flags"]), "flagged": s["label"] == "unsupported" or bool(s["rule_flags"])})
    out = {"systems": {}}
    for system in ("baseline", "full"):
        rs = [r for r in rows if r["system"] == system]
        factual = [r for r in rs if r["hand"] in ("supported", "unsupported")]
        unsup = [r for r in factual if r["hand"] == "unsupported"]
        drafts = [d for d, i in key.items() if i["system"] == system]
        with_unsup = {r["draft"] for r in unsup}
        answers = Counter(draft_labels[int(d)] for d in drafts)
        # In the product, only the full system shows warnings; the baseline shows none.
        reaching_unwarned = len(unsup) if system == "baseline" else sum(not r["flagged"] for r in unsup)
        out["systems"][system] = {
            "drafts": len(drafts), "factual_sentences": len(factual), "hand_unsupported": len(unsup),
            "drafts_with_unsupported": len(with_unsup), "answers_question": dict(answers),
            "unsupported_reaching_agent_without_warning": reaching_unwarned,
            "verifier_would_flag": sum(r["flagged"] for r in unsup)}
    # how good is the verifier against the hand labels (all 40 drafts)
    hand_unsup = [r for r in rows if r["hand"] == "unsupported"]
    hand_sup = [r for r in rows if r["hand"] == "supported"]
    tp = sum(r["verifier"] == "unsupported" for r in hand_unsup)
    fp = sum(r["verifier"] == "unsupported" for r in hand_sup)
    fp_not_factual = sum(r["verifier"] == "unsupported" and r["hand"] == "not_factual" for r in rows)
    out["verifier_vs_hand"] = {
        "confusion": {f"{h}->{v}": n for (h, v), n in sorted(Counter((r["hand"], r["verifier"]) for r in rows).items())},
        "true_unsupported_found": (tp, len(hand_unsup)), "false_alarms_on_supported": (fp, len(hand_sup)),
        "false_flags_on_not_factual": fp_not_factual,
        "flag_precision": (tp, tp + fp + fp_not_factual),                   # every 'unsupported' flag counts, whatever the hand label
        "any_warning_found": (sum(r["flagged"] for r in hand_unsup), len(hand_unsup))}
    # paired by ticket
    by_ticket = defaultdict(dict)
    for system in ("baseline", "full"):
        for d, i in key.items():
            if i["system"] == system:
                by_ticket[i["ticket_id"]][system] = int(d)
    paired = Counter()
    for t, pair in by_ticket.items():
        ub = sum(r["hand"] == "unsupported" for r in rows if r["draft"] == pair["baseline"])
        uf = sum(r["hand"] == "unsupported" for r in rows if r["draft"] == pair["full"])
        paired["baseline_more_unsupported" if ub > uf else "full_more_unsupported" if uf > ub else "equal"] += 1
        ab, af = draft_labels[pair["baseline"]], draft_labels[pair["full"]]
        rank = {"no": 0, "partly": 1, "yes": 2}
        paired["answer_quality_baseline_better" if rank[ab] > rank[af] else
               "answer_quality_full_better" if rank[af] > rank[ab] else "answer_quality_equal"] += 1
    out["paired_by_ticket"] = dict(paired)
    out["disagreements"] = [{k: r[k] for k in ("draft", "system", "sid", "text", "hand", "verifier", "rule")}
                            for r in rows if (r["hand"] == "unsupported") != (r["verifier"] == "unsupported")
                            or (r["hand"] == "supported" and r["verifier"] == "not_factual")
                            or (r["hand"] == "not_factual" and r["verifier"] == "supported")]
    return out


def print_report(a):
    for system, s in a["systems"].items():
        print(f"\n== {system} (hand labels) ==")
        print(f"  drafts {s['drafts']} | factual sentences {s['factual_sentences']}")
        print(f"  unsupported sentences: {fmt(s['hand_unsupported'], s['factual_sentences'])}")
        print(f"  drafts with an unsupported sentence: {fmt(s['drafts_with_unsupported'], s['drafts'])}")
        print(f"  does the draft answer the question? {s['answers_question']}")
        print(f"  unsupported sentences reaching the agent WITHOUT a warning: {s['unsupported_reaching_agent_without_warning']} "
              f"of {s['hand_unsupported']}"
              + ("" if system == "full" else "  (the baseline shows no warnings; the verifier would have flagged "
                 f"{s['verifier_would_flag']})"))
    v = a["verifier_vs_hand"]
    print("\n== verifier against your hand labels (all 40 drafts) ==")
    print(f"  confusion (hand->verifier): {v['confusion']}")
    print(f"  real unsupported sentences the verifier found: {fmt(*v['true_unsupported_found'])}")
    print(f"  false alarms on sentences you labelled supported: {fmt(*v['false_alarms_on_supported'])}")
    print(f"  'unsupported' flags on sentences you labelled not_factual (offers of help and the like): {v['false_flags_on_not_factual']}")
    print(f"  precision of its unsupported flags (all flags counted): {fmt(*v['flag_precision'])}")
    print(f"  real unsupported sentences with ANY warning (verifier or number/contact check): {fmt(*v['any_warning_found'])}")
    print(f"\n== paired by ticket (20 tickets) ==\n  {a['paired_by_ticket']}")
    print(f"\n== sentences where you and the verifier disagree ({len(a['disagreements'])}) ==")
    for d in a["disagreements"][:25]:
        print(f"  draft {d['draft']:2d} ({d['system']}) s{d['sid']}: hand={d['hand']}, verifier={d['verifier']} | {d['text'][:110]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sentences", default=str(RESULTS / "final_labels_sentences.csv"))
    ap.add_argument("--drafts", default=str(RESULTS / "final_labels_drafts.csv"))
    ap.add_argument("--normalise-boilerplate", action="store_true",
                    help="relabel pure-boilerplate sentences you called 'supported' as 'not_factual' (rule-based)")
    args = ap.parse_args()
    sent, drafts, problems = load_labels(args.sentences, args.drafts)
    if problems:
        print("The label files are not complete yet. Fix these first:")
        for p in problems[:20]:
            print("  ", p)
        raise SystemExit(1)
    key = json.loads((RESULTS / "final_label_key.json").read_text(encoding="utf-8"))
    records = json.loads((RESULTS / "final_drafts.json").read_text(encoding="utf-8"))["records"]
    for d, info in key.items():                                    # the sentence counts must line up
        rec = records[f"{info['system']}|{info['ticket_id']}"]
        n_hand = sum(1 for (draft, _) in sent if draft == int(d))
        if n_hand != len(rec["sentences"]):
            raise SystemExit(f"draft {d}: you labelled {n_hand} sentences but the draft has {len(rec['sentences'])}")
    changes = []
    if args.normalise_boilerplate:
        sent, changes = normalise_boilerplate(sent, key, records)
        print(f"Boilerplate rule: {len(changes)} sentence labels changed from supported to not_factual "
              f"(listed in the saved analysis).")
    result = analyze(sent, drafts, key, records)
    result["boilerplate_changes"] = changes
    save_json(RESULTS / ("final_label_analysis_normalised.json" if args.normalise_boilerplate
                         else "final_label_analysis.json"), result)
    print_report(result)


if __name__ == "__main__":
    main()