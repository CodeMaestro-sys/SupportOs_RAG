"""Split the raw Bitext data into past tickets, dev tickets, test tickets and abstain tickets.
Run from the project root:   python scripts/split_data.py [--compare DIR]
Reads data/raw/bitext.csv and writes data/processed/{past,dev,test,abstain}.csv.
The split is fixed by the seed, so it is identical on every run (and the final test set is never touched by tuning).

  past     the pool of resolved tickets (all kept intents)
  dev      2 tickets per kept intent, for choosing prompts and settings
  test     4 tickets per kept intent, for the final evaluation only
  abstain  30 tickets from the intents whose policy documents were deliberately left out; those intents never
           appear in the other three sets, so they are questions the knowledge base cannot answer

--compare DIR   after writing, compare the result with the files in DIR (for example a backup of the frozen data)."""
import argparse
from pathlib import Path

import pandas as pd

RAW = Path("data/raw/bitext.csv")
PROCESSED = Path("data/processed")

SEED = 42
LEFT_OUT = ["newsletter_subscription", "check_cancellation_fee", "switch_account", "review"]
TEST_PER_INTENT = 4
DEV_PER_INTENT = 2
ABSTAIN_N = 30
FLAG_LETTERS = "BMLICNPQWKEZ"
NAMES = ["past", "dev", "test", "abstain"]
# If a comparison with your frozen files shows that only the column ORDER differs, put the header of the frozen
# data/processed/past.csv here, as a list of names. Normally leave it as None.
COLUMN_ORDER = None


def prepare_frame(raw):
    """One true/false column per language-flag letter, and a ticket id that is the row number of the raw file."""
    df = raw.copy()
    for ch in FLAG_LETTERS:
        df[f"flag_{ch}"] = df["flags"].str.contains(ch)
    df["ticket_id"] = range(len(df))
    return df


def make_splits(df, seed=SEED, left_out=LEFT_OUT, test_per_intent=TEST_PER_INTENT, dev_per_intent=DEV_PER_INTENT,
                abstain_n=ABSTAIN_N):
    kept = df[~df["intent"].isin(left_out)]
    abstain_pool = df[df["intent"].isin(left_out)]
    test = kept.groupby("intent").sample(n=test_per_intent, random_state=seed)
    rest = kept.drop(test.index)
    dev = rest.groupby("intent").sample(n=dev_per_intent, random_state=seed)
    past = rest.drop(dev.index)
    abstain = abstain_pool.sample(n=abstain_n, random_state=seed)
    return {"past": past, "dev": dev, "test": test, "abstain": abstain}


def check_splits(parts, left_out=LEFT_OUT):
    ids = {name: set(part["ticket_id"]) for name, part in parts.items()}
    names = list(ids)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            assert not (ids[names[i]] & ids[names[j]]), f"{names[i]} and {names[j]} overlap"
    for name in ("past", "dev", "test"):
        assert not parts[name]["intent"].isin(left_out).any(), f"left-out intents found in {name}"
    assert set(parts["abstain"]["intent"]) <= set(left_out), "abstain contains other intents"


def compare(parts, other_dir):
    other_dir = Path(other_dir)
    for name, part in parts.items():
        old_path = other_dir / f"{name}.csv"
        if not old_path.exists():
            print(f"{name}: no file to compare in {other_dir}")
            continue
        old = pd.read_csv(old_path, keep_default_na=False)
        new = pd.read_csv(PROCESSED / f"{name}.csv", keep_default_na=False)
        same_bytes = old_path.read_bytes() == (PROCESSED / f"{name}.csv").read_bytes()
        print(f"{name}: identical bytes: {same_bytes} | same columns: {list(old.columns) == list(new.columns)} | "
              f"same ticket ids in the same order: {list(old.get('ticket_id', [])) == list(new['ticket_id'])} | "
              f"same set of ticket ids: {set(old.get('ticket_id', [])) == set(new['ticket_id'])}")
        if list(old.columns) != list(new.columns):
            print(f"   frozen columns: {list(old.columns)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--compare", default=None)
    args = ap.parse_args()
    raw = pd.read_csv(RAW, keep_default_na=False, encoding="utf-8")
    parts = make_splits(prepare_frame(raw))
    check_splits(parts)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        part = parts[name] if COLUMN_ORDER is None else parts[name][COLUMN_ORDER]
        part.to_csv(PROCESSED / f"{name}.csv", index=False, encoding="utf-8")
        print(f"{name}: {part.shape}")
    print("split checks passed: no overlap, and the left-out intents appear only in the abstain set")
    if args.compare:
        compare(parts, args.compare)


if __name__ == "__main__":
    main()