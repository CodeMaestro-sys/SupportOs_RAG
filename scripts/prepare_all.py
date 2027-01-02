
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