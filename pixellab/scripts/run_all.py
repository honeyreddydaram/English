"""One command for the whole pipeline:  python scripts/run_all.py

1. runs the 816 trials          (results/trials.csv, results/geometric.csv)
2. benchmarks latency           (results/latency.csv)
3. makes figures + summary      (results/figures/, results/tables/, results/summary.md)
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for script in ["run_experiments.py", "benchmark_latency.py", "make_figures.py"]:
    print(f"\n========== {script} ==========", flush=True)
    r = subprocess.run([sys.executable, str(HERE / script)] + sys.argv[1:] * (script == "run_experiments.py"))
    if r.returncode:
        sys.exit(r.returncode)
print("\nDone. Open results/summary.md, results/figures/, or the app's 'Experiment results' tab.")
