"""Final evaluation of SupportOps on the held-out test split (run it ONCE, with the settings frozen).

Systems compared on the 92 test tickets and the 23 final abstain tickets:
  baseline  BM25 over whole documents (top 2), a plain prompt, no citations, no abstain or clarify, always answers
  full      the real pipeline: dense passage retrieval, prompt C, abstain and clarify, sentence verification

Run from the project root, in this order:
  python scripts/final_evaluation.py --part retrieval            no API calls
  python scripts/final_evaluation.py --part drafts --limit 2     a small dry run first (2 tickets per split)
  python scripts/final_evaluation.py --part drafts               the real run; safe to stop and re-run later
  python scripts/final_evaluation.py --part export-labels        blind labelling sheets (label BEFORE the summary)
  python scripts/final_evaluation.py --part summary              tables from the verifier's labels
"""
import argparse
import csv
import json
import math
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "scripts")
from dotenv import load_dotenv

load_dotenv(override=True)

RESULTS = Path("results")
DRAFTS_PATH = RESULTS / "final_drafts.json"
SEED = 2026
BASELINE_K = 2
PLAIN_SYSTEM = ("You are a support assistant for ShopEase, an online store. Write a polite, concise draft reply "
                "(at most 120 words) to the customer's message, using the passages provided as your source of information.")


# ------------------------------------------------------------------------------------------ statistics
def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def fmt(k, n):
    if n == 0:
        return "n/a"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {k / n:.2f} (95% CI {lo:.2f} to {hi:.2f})"


# ------------------------------------------------------------------------------------------ the two systems
class BM25Passages:
    """Baseline retrieval: BM25 over whole documents, returned in the same (doc_id, text, score) form."""

    def __init__(self, conn):
        from retrieval import BM25Docs
        self.bm25 = BM25Docs(conn)
        self.text = {r["doc_id"]: r["body"] for r in conn.execute("SELECT doc_id, body FROM documents")}

    def search_chunks(self, query, k=BASELINE_K):
        return [(d, self.text[d], s) for d, s in self.bm25.search(query, k=k)]


def make_baseline_runner(retriever, drafter, verifier):
    from drafting import draft
    from pipeline import EXEMPT, _norm
    from verification import strict_rule_flags, verify

    def run(query):
        d = draft(drafter, retriever, query, k=BASELINE_K, floor=0.0, system=PLAIN_SYSTEM)
        passages = [[doc, text, round(float(score), 3)] for doc, text, score in d["passages"]]
        if d["abstained"] or not d["draft"].strip():
            return {"outcome": "refused", "draft": "", "passages": passages, "sentences": []}
        # cited=[1] only stops verify() from mistaking a draft that contains a question mark for a clarifying question
        items = verify(verifier, {"draft": d["draft"], "abstained": False, "cited": [1], "passages": d["passages"]}, query)
        sentences = [{"id": i["id"], "text": i["sentence"],
                      "label": "not_factual" if _norm(i["sentence"]) in EXEMPT else i["llm_label"],
                      "rule_flags": strict_rule_flags(i["sentence"], d["passages"], query)} for i in items]
        return {"outcome": "answered", "draft": d["draft"], "passages": passages, "sentences": sentences}

    return run


def make_full_runner(pipeline):
    def run(query):
        out = pipeline.run(query)
        return {"outcome": out["outcome"], "draft": out["draft_text"],
                "passages": [[p["doc_id"], p["text"], p["score"]] for p in out["passages"]],
                "sentences": out["sentences"]}

    return run


# ------------------------------------------------------------------------------------------ running
def load_tickets(conn, limit=None):
    gold = defaultdict(set)
    for r in conn.execute("SELECT intent, doc_id FROM intent_docs"):
        gold[r["intent"]].add(r["doc_id"])
    test = conn.execute("SELECT ticket_id, intent, query FROM tickets WHERE split='test' ORDER BY ticket_id").fetchall()
    final = conn.execute("SELECT ticket_id, intent, query FROM tickets WHERE split='abstain' AND ticket_id % 3 != 0 "
                         "ORDER BY ticket_id").fetchall()
    if limit:
        test, final = test[:limit], final[:limit]
    tickets = [dict(r, split="test", gold_docs=sorted(gold[r["intent"]])) for r in test]
    tickets += [dict(r, split="abstain_final", gold_docs=[]) for r in final]
    return tickets


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)                                  # a crash can never leave half a file


def run_all(tickets, runners, out_path, meta, log=print, max_fail=2):
    """Run every system on every ticket, saving after each one. Re-running skips what is already done."""
    out_path = Path(out_path)
    if out_path.exists():
        data = json.loads(out_path.read_text(encoding="utf-8"))
        if data["meta"] != meta:
            raise SystemExit(f"The settings differ from the saved run in {out_path}. To start over, delete that file.")
    else:
        data = {"meta": meta, "records": {}}
    records, fails = data["records"], 0
    for n, t in enumerate(tickets, 1):
        for name, runner in runners.items():
            key = f"{name}|{t['ticket_id']}"
            if key in records:
                continue
            t0 = time.time()
            try:
                result = runner(t["query"])
            except Exception as e:
                fails += 1
                log(f"  [{n}/{len(tickets)}] {name} ticket {t['ticket_id']} FAILED: {getattr(e, 'code', type(e).__name__)}")
                if fails >= max_fail:
                    save_json(out_path, data)
                    log("Stopped after repeated failures (overload or quota). Progress is saved; re-run later.")
                    return False
                continue
            fails = 0
            records[key] = {"system": name, "split": t["split"], "ticket_id": t["ticket_id"], "intent": t["intent"],
                            "query": t["query"], "gold_docs": t["gold_docs"], **result}
            save_json(out_path, data)
            log(f"  [{n}/{len(tickets)}] {t['split']:13s} ticket {t['ticket_id']:5d} {name:8s} {result['outcome']:9s} {time.time() - t0:4.1f}s")
    save_json(out_path, data)
    return True


# ------------------------------------------------------------------------------------------ summary
def cited_numbers(draft):
    return {int(n) for n in re.findall(r"\[(\d+)\]", draft)}


def summarize(records):
    groups = defaultdict(list)
    for r in records.values():
        groups[(r["split"], r["system"])].append(r)
    out = {}
    for (split, system), rs in sorted(groups.items()):
        answered = [r for r in rs if r["outcome"] == "answered"]
        factual = [s for r in answered for s in r["sentences"] if s["label"] in ("supported", "unsupported")]
        unsupported = sum(s["label"] == "unsupported" for s in factual)
        flagged = [r for r in answered if any(s["label"] == "unsupported" or s["rule_flags"] for s in r["sentences"])]
        info = {"n": len(rs), "outcomes": dict(Counter(r["outcome"] for r in rs)), "answered": len(answered),
                "factual_sentences": len(factual), "unsupported_sentences": unsupported,
                "answered_with_unsupported": sum(any(s["label"] == "unsupported" for s in r["sentences"]) for r in answered),
                "answered_with_any_flag": len(flagged)}
        with_gold = [r for r in rs if r["gold_docs"]]
        if with_gold:
            info["gold_doc_in_passages"] = sum(any(p[0] in r["gold_docs"] for p in r["passages"]) for r in with_gold)
            cited = [r for r in answered if r["gold_docs"] and cited_numbers(r["draft"])]
            info["cites_gold_doc"] = (sum(any(1 <= i <= len(r["passages"]) and r["passages"][i - 1][0] in r["gold_docs"]
                                              for i in cited_numbers(r["draft"])) for r in cited), len(cited))
        out[f"{split}|{system}"] = info
    # paired comparison on test tickets that both systems answered
    by_ticket = defaultdict(dict)
    for r in records.values():
        if r["split"] == "test":
            by_ticket[r["ticket_id"]][r["system"]] = r
    paired = Counter()
    for pair in by_ticket.values():
        b, f = pair.get("baseline"), pair.get("full")
        if b and f and b["outcome"] == "answered" and f["outcome"] == "answered":
            ub = sum(s["label"] == "unsupported" for s in b["sentences"])
            uf = sum(s["label"] == "unsupported" for s in f["sentences"])
            paired["baseline_more_unsupported" if ub > uf else "full_more_unsupported" if uf > ub else "equal"] += 1
    out["paired_test_tickets_both_answered"] = dict(paired)
    return out


def print_summary(summary):
    for key, s in summary.items():
        if key.startswith("paired"):
            print(f"\nPaired (test tickets both systems answered): {s}")
            continue
        split, system = key.split("|")
        print(f"\n== {split} | {system} ==")
        print(f"  tickets {s['n']} | outcomes {s['outcomes']}")
        if s["answered"]:
            print(f"  unsupported sentences (verifier): {fmt(s['unsupported_sentences'], s['factual_sentences'])}")
            print(f"  answered drafts with an unsupported sentence: {fmt(s['answered_with_unsupported'], s['answered'])}")
            print(f"  answered drafts with any warning (unsupported or number/contact not in evidence): "
                  f"{fmt(s['answered_with_any_flag'], s['answered'])}")
        if "gold_doc_in_passages" in s:
            print(f"  the right document was among the passages shown to the model: {fmt(s['gold_doc_in_passages'], s['n'])}")
        if system == "full" and s.get("cites_gold_doc") and s["cites_gold_doc"][1]:
            print(f"  answered drafts citing the right document: {fmt(*s['cites_gold_doc'])}")
        if split == "abstain_final":
            ans = s["outcomes"].get("answered", 0)
            print(f"  answered a question the documents do not cover: {fmt(ans, s['n'])}")


# ------------------------------------------------------------------------------------------ labelling sheets
def plain(text):
    return re.sub(r"\*\*(.+?)\*\*", r"\1", text)


def export_labels(records, out_dir, n=20, seed=SEED):
    """Blind sheets: 20 test tickets that both systems answered, 40 drafts in random order, without system names."""
    from textutil import to_customer_text
    by_ticket = defaultdict(dict)
    for r in records.values():
        if r["split"] == "test" and r["outcome"] == "answered":
            by_ticket[r["ticket_id"]][r["system"]] = r
    both = sorted(t for t, d in by_ticket.items() if "baseline" in d and "full" in d)
    rng = random.Random(seed)
    chosen = rng.sample(both, min(n, len(both)))
    items = [(t, s) for t in chosen for s in ("baseline", "full")]
    rng.shuffle(items)
    out_dir = Path(out_dir)
    out_dir.mkdir(exist_ok=True)
    sent_rows, draft_rows, view, key = [], [], [], {}
    for draft_id, (tid, system) in enumerate(items, 1):
        r = by_ticket[tid][system]
        shown = [to_customer_text(s["text"]) for s in r["sentences"]]
        key[draft_id] = {"system": system, "ticket_id": tid}
        for i, text in enumerate(shown, 1):
            sent_rows.append({"draft_id": draft_id, "sentence_id": i, "sentence": text, "label": ""})
        draft_rows.append({"draft_id": draft_id, "query": r["query"], "draft": to_customer_text(r["draft"]),
                           "answers_question": ""})
        view.append(f"## Draft {draft_id}\n**Customer:** {r['query']}\n\n**Sentences:**\n" +
                    "\n".join(f"{i}. {t}" for i, t in enumerate(shown, 1)) + "\n\n**Passages the writer could use:**\n" +
                    "\n\n".join(f"[{i}] {plain(p[1])}" for i, p in enumerate(r["passages"], 1)) + "\n\n---\n")
    for name, rows in (("final_labels_sentences.csv", sent_rows), ("final_labels_drafts.csv", draft_rows)):
        with open(out_dir / name, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    (out_dir / "final_labelling_view.md").write_text("\n".join(view), encoding="utf-8")
    save_json(out_dir / "final_label_key.json", key)
    return len(items), len(sent_rows)


# ------------------------------------------------------------------------------------------ parts
def part_retrieval(conn):
    from retrieval import BM25Docs, DenseChunks
    gold = defaultdict(set)
    for r in conn.execute("SELECT intent, doc_id FROM intent_docs"):
        gold[r["intent"]].add(r["doc_id"])
    rows = conn.execute("SELECT intent, query FROM tickets WHERE split='test'").fetchall()
    result = {}
    for name, searcher in (("bm25_clean", BM25Docs(conn)), ("dense_chunks", DenseChunks(conn))):
        hits = {1: 0, 3: 0, 5: 0}
        rr = 0.0
        for r in rows:
            ranked = [d for d, _ in searcher.search(r["query"], k=18)]
            ranks = [i + 1 for i, d in enumerate(ranked) if d in gold[r["intent"]]]
            first = min(ranks) if ranks else 10 ** 6
            for k in hits:
                hits[k] += first <= k
            rr += 1 / first
        result[name] = {"n": len(rows), "MRR": round(rr / len(rows), 3), **{f"hit@{k}": v for k, v in hits.items()}}
        print(f"{name:13s} hit@1 {fmt(hits[1], len(rows))}\n{'':13s} hit@3 {fmt(hits[3], len(rows))}\n"
              f"{'':13s} hit@5 {fmt(hits[5], len(rows))}   MRR {rr / len(rows):.3f}")
    save_json(RESULTS / "final_retrieval.json", result)


def check_data_is_frozen():
    import make_manifest as mm
    saved = json.loads(mm.OUT.read_text(encoding="utf-8"))
    current = mm.build()
    changed = [f for f, h in current["files"].items() if saved["files"].get(f) != h]
    if changed:
        raise SystemExit(f"The data changed since the freeze: {changed}. Not running the final evaluation.")
    print("data unchanged since the freeze (manifest check passed)")


def part_drafts(conn, limit, skip_manifest=False):
    from drafting import SYSTEM_C
    from llm import LLM
    from pipeline import Pipeline
    from retrieval import DenseChunks

    if not skip_manifest:
        check_data_is_frozen()
    drafter = LLM(min_interval=float(os.getenv("DRAFTER_MIN_INTERVAL", "4.5")))
    verifier = LLM(model=os.getenv("VERIFIER_MODEL", "gemini-3.1-flash-lite"),
                   min_interval=float(os.getenv("VERIFIER_MIN_INTERVAL", "4.5")))
    pipeline = Pipeline(DenseChunks(conn), drafter, verifier)
    runners = {"baseline": make_baseline_runner(BM25Passages(conn), drafter, verifier), "full": make_full_runner(pipeline)}
    meta = {"drafter": drafter.model, "verifier": verifier.model, "prompt": "C", "baseline_k": BASELINE_K,
            "baseline_prompt": PLAIN_SYSTEM, "retrieval": "dense passages k=4", "seed": SEED}
    tickets = load_tickets(conn, limit)
    print(f"{len(tickets)} tickets x 2 systems | drafter {drafter.model} | verifier {verifier.model}", flush=True)
    t0 = time.time()
    done = run_all(tickets, runners, DRAFTS_PATH, meta)
    print(f"{'finished' if done else 'NOT finished'} | drafter calls {drafter.calls} (cache hits {drafter.cache_hits}) | "
          f"verifier calls {verifier.calls} (cache hits {verifier.cache_hits}) | {time.time() - t0:.0f}s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", required=True, choices=["retrieval", "drafts", "export-labels", "summary"])
    ap.add_argument("--limit", type=int, default=None, help="only the first N tickets of each split (dry run)")
    ap.add_argument("--skip-manifest", action="store_true")
    args = ap.parse_args()
    if args.part in ("retrieval", "drafts"):
        from db import get_connection
        conn = get_connection()
    if args.part == "retrieval":
        part_retrieval(conn)
    elif args.part == "drafts":
        part_drafts(conn, args.limit, args.skip_manifest)
    else:
        records = json.loads(DRAFTS_PATH.read_text(encoding="utf-8"))["records"]
        if args.part == "export-labels":
            drafts, sentences = export_labels(records, RESULTS)
            print(f"wrote {drafts} drafts and {sentences} sentences to label in {RESULTS}/final_labels_*.csv "
                  f"and final_labelling_view.md. Do NOT open final_drafts.json or final_label_key.json until you finish.")
        else:
            summary = summarize(records)
            save_json(RESULTS / "final_summary.json", summary)
            print_summary(summary)


if __name__ == "__main__":
    main()