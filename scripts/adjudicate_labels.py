"""Apply adjudicated sentence labels WITHOUT touching your original file, and keep an audit trail.
    python scripts/adjudicate_labels.py                 writes results/final_labels_sentences_adjudicated.csv and
                                                        results/label_adjudication.md
    python scripts/adjudicate_labels.py --audit 25      also writes results/label_audit.md: 25 random sentences that you
                                                        AND the verifier called supported, with their full passages
Review the CHANGES list below against the full passages in results/final_labelling_view.md before running it.
The rule: a sentence is supported only if a passage shown to that draft states it. A request for information or an
offer of help makes no factual claim, so it is not_factual."""
import argparse
import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")
from final_eval_labels import read_rows
from textutil import to_customer_text

RESULTS = Path("results")

# (draft, sentence, new label, how the sentence starts, reason)
CHANGES = [
    (19, 5, "unsupported", "For other account information updates",
     "Account Settings appears in the invoices passage only for Billing History; updating account details is not stated."),
    (21, 3, "unsupported", "You can easily buy several articles",
     "Buying and checkout steps are not in the two passages shown (shipping-address, cancel-order)."),
    (23, 4, "not_factual", "Please provide a short description of the error",
     "A request for information and an offer of help; it makes no factual claim."),
    (24, 7, "not_factual", "Please provide a short description of the registration",
     "A request for information and an offer of help; it makes no factual claim."),
    (30, 3, "unsupported", "To buy an item, simply browse",
     "The buying steps are not in refund-policy or change-order."),
    (31, 5, "unsupported", "Update your address",
     "edit-account covers name, mobile number and email only; delivery addresses are handled elsewhere."),
    (34, 3, "unsupported", "Regarding your query, our available payment methods",
     "Neither change-order nor invoices says anything about payment methods."),
    (35, 3, "unsupported", "Once your order status shows",
     "Checking delivery status under My Orders is not stated in change-order or shipping-address."),
    (38, 2, "unsupported", "To see available payment methods",
     "The passages shown say delivery options are shown at checkout, not payment methods."),
]


def apply_changes(rows, changes):
    """Return (new rows, log). Every change is checked against the sentence text so a wrong id cannot slip through."""
    by_id = {(int(r["draft_id"]), int(r["sentence_id"])): r for r in rows}
    log = []
    for draft, sid, new, starts, reason in changes:
        row = by_id.get((draft, sid))
        if row is None:
            raise SystemExit(f"draft {draft}, sentence {sid} is not in the label file")
        if not row["sentence"].strip().startswith(starts):
            raise SystemExit(f"draft {draft}, sentence {sid} does not start with {starts!r}; it says {row['sentence'][:60]!r}")
        old = row["label"].strip().lower().replace(" ", "_")
        row["label"] = new
        log.append({"draft": draft, "sentence": sid, "old": old, "new": new, "text": row["sentence"], "reason": reason})
    return rows, log


def write_log(log, path):
    lines = ["# Label adjudication", "",
             "These changes were made **after seeing the verifier's output**, to the sentences where the verifier and the "
             "first hand label disagreed. Rule: a sentence is supported only if a passage shown to that draft states it.", "",
             "| Draft | Sentence | Old | New | Reason | Sentence text |", "|---|---|---|---|---|---|"]
    for c in log:
        lines.append(f"| {c['draft']} | {c['sentence']} | {c['old']} | {c['new']} | {c['reason']} | {c['text'][:90]} |")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_audit(path, n, seed=7):
    """A random sample of sentences that BOTH you and the verifier called supported, with full passages, so that leniency
    in the first pass can be found. Any sentence that is not actually stated in its passages is a verifier miss."""
    key = json.loads((RESULTS / "final_label_key.json").read_text(encoding="utf-8"))
    records = json.loads((RESULTS / "final_drafts.json").read_text(encoding="utf-8"))["records"]
    hand = {(int(r["draft_id"]), int(r["sentence_id"])): r["label"].strip().lower().replace(" ", "_")
            for r in read_rows(RESULTS / "final_labels_sentences.csv")}
    pool = []
    for draft_id, info in key.items():
        rec = records[f"{info['system']}|{info['ticket_id']}"]
        for s in rec["sentences"]:
            if hand[(int(draft_id), s["id"])] == "supported" and s["label"] == "supported":
                pool.append((int(draft_id), s["id"], to_customer_text(s["text"]), rec["passages"]))
    sample = random.Random(seed).sample(pool, min(n, len(pool)))
    lines = ["# Audit of sentences you and the verifier both called supported", "",
             "For each one, find the sentence's claim in the passages. If no passage states it, write down draft and "
             "sentence number: it is an unsupported sentence the verifier missed.", ""]
    for draft_id, sid, text, passages in sorted(sample):
        lines += [f"## Draft {draft_id}, sentence {sid}", f"**{text}**", ""]
        lines += [f"[{i}] {p[1]}" + "\n" for i, p in enumerate(passages, 1)] + ["---", ""]
    Path(path).write_text("\n".join(lines), encoding="utf-8")
    return len(sample)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", type=int, default=0)
    args = ap.parse_args()
    src = RESULTS / "final_labels_sentences.csv"
    rows = read_rows(src)
    fields = list(rows[0])
    rows, log = apply_changes(rows, CHANGES)
    out = RESULTS / "final_labels_sentences_adjudicated.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    write_log(log, RESULTS / "label_adjudication.md")
    print(f"{len(log)} labels changed -> {out}; audit trail in results/label_adjudication.md (original file untouched)")
    if args.audit:
        n = write_audit(RESULTS / "label_audit.md", args.audit)
        print(f"wrote {n} sentences to check in results/label_audit.md")


if __name__ == "__main__":
    main()