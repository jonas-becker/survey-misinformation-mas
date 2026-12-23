"""Locate a search run in output/ and read its run_info.csv."""

import csv
import sys
from pathlib import Path

import config


def find_run_dir(arg=None):
    """Return the given run directory, or the newest output/run_* if none."""
    if arg:
        run_dir = Path(arg)
        if not run_dir.is_absolute():
            run_dir = config.PROJECT_ROOT / run_dir
        return run_dir
    runs = sorted(config.OUTPUT_DIR.glob("run_*/run_info.csv"))
    if not runs:
        sys.exit("error: no run found in output/ (run run_search.py first)")
    return runs[-1].parent


def read_run_info(run_dir):
    info = {}
    path = run_dir / "run_info.csv"
    if path.exists():
        with open(path, encoding="utf-8-sig") as fh:
            for row in csv.reader(fh):
                if len(row) == 2:
                    info[row[0]] = row[1]
    return info
