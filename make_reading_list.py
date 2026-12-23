"""Build the screening workbook (reading_list.xlsx) for a search run.

Every retrieved record is listed with four checkbox columns K1-K4, one per
inclusion criterion. The boxes are ticked by hand during title and abstract
screening; a record enters the core pool when all four are checked. Nothing
is excluded automatically.

Rows are ordered by reading priority: citations per year since publication
plus a small bonus for records retrieved by many queries. The order only
decides what is read first.

Checked boxes are carried over by title when the workbook is regenerated.
Checkboxes need a recent Excel; older Excel and LibreOffice show TRUE/FALSE.

Usage:
    python make_reading_list.py [run_dir] [--out reading_list.xlsx]
"""

import argparse
import csv
import sys
from pathlib import Path

import xlsxwriter

from slr_search.runs import find_run_dir

K_CRITERIA = {
    "K1": "Does the paper study two or more interacting LLM-based "
          "components "
          "(agents), described concretely (architecture, communication)?",
    "K2": "Is false, misleading, unsupported, or corrupted information "
          "introduced or generated within the system, and is its uptake, "
          "transmission, persistence, mitigation, or downstream effect "
          "examined?",
    "K3": "Does it present evidence: experiment, simulation, formal "
          "analysis, or measurement? Exclude proposals, visions, or "
          "positions.",
    "K4": "Is it a full paper (not an abstract-only record)?",
}

COLUMNS = [  # (header, width)
    ("Priority", 8),
    ("K1", 6), ("K2", 6), ("K3", 6), ("K4", 6),
    ("Citations", 9),
    ("Year", 6),
    ("Preprint", 8),
    ("Title", 62),
    ("Venue", 28),
    ("Published venue", 24),
    ("URL", 34),
    ("Abstract", 90),
]
COL = {h: i for i, (h, _) in enumerate(COLUMNS)}

# Date of the search (25 August 2026) as a fractional year.
SEARCH_DATE = 2026.6


def priority(r):
    citations = int(r["Citations"] or 0)
    try:
        year = int(str(r["Year"])[:4])
    except ValueError:
        year = int(SEARCH_DATE) - 1
    age = max(0.5, SEARCH_DATE - year)
    return citations / age + 0.3 * int(r.get("Queries hit") or 1)


def is_preprint(r):
    venue = (r.get("Venue") or "").lower()
    published = (r.get("Published venue") or "").strip()
    return ("arxiv" in venue or not venue) and not published


def load_checked(path):
    """Checked K1-K4 boxes of an existing workbook, as {title: {K1, ...}}."""
    if not path.exists():
        return {}
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    checked = {}
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        header = [str(c or "") for c in next(rows, [])]
        if "Title" not in header:
            continue
        ti = header.index("Title")
        # headers may carry the criterion text after the key ("K1\n...")
        ki = {k: i for i, h in enumerate(header)
              for k in K_CRITERIA if h.split("\n")[0].strip() == k}
        for row in rows:
            title = str(row[ti] or "").strip().lower()
            if not title:
                continue
            for k, i in ki.items():
                v = row[i]
                if v is True or str(v).strip().lower() in ("true", "yes", "1", "x"):
                    checked.setdefault(title, set()).add(k)
    wb.close()
    return checked


def write_readme(wb, n):
    ws = wb.add_worksheet("README")
    bold = wb.add_format({"bold": True})
    lines = [
        ("Screening workbook: misinformation in LLM-based multi-agent "
         "systems", bold),
        ("", None),
        (f"{n} records, ordered by reading priority (citations per year "
         "since publication + 0.3 x number of retrieving queries).", None),
        ("Tick K1-K4 on the 'Reading list' sheet when a criterion is met. "
         "A record enters the core pool when all four are checked.", None),
        ("", None),
    ] + [(f"{k}: {text}", None) for k, text in K_CRITERIA.items()]
    for ri, (text, fmt) in enumerate(lines):
        ws.write(ri, 0, text, fmt)
    ws.set_column(0, 0, 110)


def write_reading_list(wb, rows, checked):
    ws = wb.add_worksheet("Reading list")
    header = wb.add_format({"bold": True, "font_color": "#FFFFFF",
                            "bg_color": "#1f4e79", "valign": "vcenter"})
    top = wb.add_format({"valign": "top"})
    center = wb.add_format({"align": "center"})
    link = wb.add_format({"font_color": "#1f4e79", "underline": 1})

    for ci, (name, width) in enumerate(COLUMNS):
        ws.set_column(ci, ci, width)
        ws.write(0, ci, name, header)
        if name in K_CRITERIA:
            ws.write_comment(0, ci, K_CRITERIA[name],
                             {"width": 320, "height": 120})
    ws.freeze_panes(1, 0)
    ws.autofilter(0, 0, max(len(rows), 1), len(COLUMNS) - 1)

    for ri, r in enumerate(rows, start=1):
        title = r.get("Title") or ""
        ticked = checked.get(title.strip().lower(), set())
        ws.write_number(ri, COL["Priority"], round(priority(r), 1))
        for k in K_CRITERIA:
            ws.insert_checkbox(ri, COL[k], k in ticked, center)
        ws.write_number(ri, COL["Citations"], int(r["Citations"] or 0))
        ws.write(ri, COL["Year"], r.get("Year", ""))
        ws.write(ri, COL["Preprint"], "yes" if is_preprint(r) else "")
        ws.write(ri, COL["Title"], title, top)
        ws.write(ri, COL["Venue"], r.get("Venue", ""))
        ws.write(ri, COL["Published venue"], r.get("Published venue", ""))
        url = r.get("URL") or ""
        if url.startswith("http"):
            ws.write_url(ri, COL["URL"], url, link, url)
        else:
            ws.write(ri, COL["URL"], url)
        ws.write(ri, COL["Abstract"], r.get("Abstract") or "", top)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_dir", nargs="?",
                        help="run directory (default: newest output/run_*)")
    parser.add_argument("--out", type=Path,
                        help="output workbook (default: "
                             "<run_dir>/reading_list.xlsx)")
    args = parser.parse_args(argv)

    run_dir = find_run_dir(args.run_dir)
    out = args.out or run_dir / "reading_list.xlsx"
    with open(run_dir / "combined.csv", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    rows.sort(key=priority, reverse=True)
    checked = load_checked(out)

    wb = xlsxwriter.Workbook(str(out))
    write_readme(wb, len(rows))
    write_reading_list(wb, rows, checked)
    wb.close()
    print(f"written: {out} ({len(rows)} records, "
          f"{len(checked)} with carried-over checkboxes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
