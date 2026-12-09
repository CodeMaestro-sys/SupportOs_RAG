"""Rebuild all the data from the raw download and check that the result is identical to the frozen data.
Run from the project root:   python scripts/prepare_all.py
Steps (each is a script in scripts/): download_data, split_data, clean_data, load_data, then the manifest check.
The manifest check compares file hashes with results/data_manifest.json, so 'DATA UNCHANGED' proves that a fresh
clone of the repository rebuilds exactly the data that all the results were measured on."""
import subprocess
import sys
from pathlib import Path

STEPS = ["download_data.py", "split_data.py", "clean_data.py", "load_data.py"]
HERE = Path(__file__).resolve().parent


def run(script, *args):
    print(f"\n=== {script} {' '.join(args)}", flush=True)
    result = subprocess.run([sys.executable, str(HERE / script), *args])
    if result.returncode != 0:
        raise SystemExit(f"{script} failed (exit code {result.returncode}); stopping")


def main():
    missing = [s for s in STEPS + ["make_manifest.py"] if not (HERE / s).exists()]
    if missing:
        raise SystemExit(f"Missing scripts: {missing}. Create them first (see the README, section 'Rebuilding the data').")
    for step in STEPS:
        run(step)
    run("make_manifest.py", "--check")


if __name__ == "__main__":
    main()