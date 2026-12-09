"""Download the Bitext customer support dataset and save it, unchanged, as data/raw/bitext.csv.
Run from the project root:
    python scripts/download_data.py                      the latest version of the dataset
    python scripts/download_data.py --revision SHA       a specific version (see results/data_source.json)
The dataset repository can change over time, which would change the row order and so the split. That is why the
version that was downloaded is recorded in results/data_source.json."""
import argparse
import json
from datetime import date
from pathlib import Path

REPO = "bitext/Bitext-customer-support-llm-chatbot-training-dataset"
RAW = Path("data/raw/bitext.csv")
SOURCE_INFO = Path("results/data_source.json")
EXPECTED_COLUMNS = ["flags", "instruction", "category", "intent", "response"]
EXPECTED_ROWS = 26872


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--revision", default=None, help="dataset commit to download (default: the latest)")
    args = ap.parse_args()

    from datasets import load_dataset
    df = load_dataset(REPO, revision=args.revision)["train"].to_pandas()
    if list(df.columns) != EXPECTED_COLUMNS:
        raise SystemExit(f"Unexpected columns {list(df.columns)}; expected {EXPECTED_COLUMNS}. The dataset may have changed.")
    if len(df) != EXPECTED_ROWS:
        print(f"WARNING: {len(df)} rows, but the frozen data was made from {EXPECTED_ROWS}. "
              f"The split will not match unless you pin the original revision with --revision.")

    RAW.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(RAW, index=False, encoding="utf-8")

    revision = args.revision
    try:                                              # which exact version did we get?
        from huggingface_hub import HfApi
        revision = HfApi().dataset_info(REPO, revision=args.revision).sha
    except Exception as e:
        print(f"Could not look up the dataset revision ({type(e).__name__}); recording what was requested.")
    SOURCE_INFO.parent.mkdir(exist_ok=True)
    SOURCE_INFO.write_text(json.dumps({"dataset": REPO, "revision": revision, "rows": len(df),
                                       "columns": list(df.columns), "downloaded": date.today().isoformat()}, indent=2),
                           encoding="utf-8")
    print(f"saved {len(df)} rows to {RAW}; revision {revision} recorded in {SOURCE_INFO}")


if __name__ == "__main__":
    main()