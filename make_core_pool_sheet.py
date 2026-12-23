"""Format the core pool as an Excel reading table (papers/core_pool.xlsx).

The core pool consists of the records in papers/reading_list.xlsx (sheet
"Reading list") where all four criteria K1-K4 are checked. The table carries
three manual columns for the full-text reading phase:

  Status                  dropdown: to read / reading / read / skimmed / skip
                          (color-coded)
  Taxonomy nodes (manual) code the paper into taxonomy nodes while reading
  Notes (manual)          free-text reading notes

Manual entries are carried over by paper title from an existing
core_pool.xlsx when the workbook is regenerated.

Usage:
    python make_core_pool_sheet.py                      # default paths
    python make_core_pool_sheet.py <reading_list.xlsx> [<core_pool.xlsx>]
"""

import sys
from pathlib import Path

import pandas as pd
import xlsxwriter

XLSX_IN = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("papers/reading_list.xlsx")
XLSX_OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("papers/core_pool.xlsx")

SHEET = "Core pool"
STATUSES = ["to read", "reading", "read", "skimmed", "skip"]
STATUS_COLORS = {"read": "#c6efce", "reading": "#ffeb9c",
                 "skimmed": "#ddebf7", "skip": "#ededed"}
MANUAL_COLS = ["Status", "Taxonomy nodes (manual)", "Notes (manual)"]

COLUMNS = [  # (header, width)
    ("#", 5),
    ("Status", 11),
    ("Title", 55),
    ("Year", 7),
    ("Venue", 24),
    ("Published venue", 24),
    ("Citations", 10),
    ("Priority", 9),
    ("Preprint", 9),
    ("URL", 32),
    ("Abstract", 85),
    ("Taxonomy nodes (manual)", 22),
    ("Notes (manual)", 55),
]
HEADERS = [h for h, _ in COLUMNS]
COL = {h: i for i, h in enumerate(HEADERS)}
STATUS_L = xlsxwriter.utility.xl_col_to_name(COL["Status"])
ROW_HEIGHT = 58  # uniform rows, ~4 lines of wrapped abstract visible

VENUE_SHORT = {
    "Annual Meeting of the Association for Computational Linguistics": "ACL",
    "Conference on Empirical Methods in Natural Language Processing": "EMNLP",
    "North American Chapter of the Association for Computational Linguistics":
        "NAACL",
    "The Web Conference": "WWW",
    "Annual International ACM SIGIR Conference on Research and Development"
    " in Information Retrieval": "SIGIR",
    "AAAI Conference on Artificial Intelligence": "AAAI",
    "International Conference on Learning Representations": "ICLR",
    "Neural Information Processing Systems": "NeurIPS",
    "International Conference on Machine Learning": "ICML",
    "arXiv.org": "arXiv only",
}


def load_core(path):
    df = pd.read_excel(path, sheet_name="Reading list")
    kcols = sorted(c for c in df.columns
                   if str(c).startswith(("K1", "K2", "K3", "K4")))
    if len(kcols) != 4:
        sys.exit(f"expected 4 K-criteria columns in {path}, found {len(kcols)}")
    mask = df[kcols[0]].fillna(False).astype(bool)
    for c in kcols[1:]:
        mask &= df[c].fillna(False).astype(bool)
    core = df[mask].copy()
    core.sort_values("Priority", ascending=False, inplace=True)
    return core


def load_existing_manual(path):
    """Carry over Status / Taxonomy nodes / Notes from a previous workbook."""
    if not path.exists():
        return {}
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        return {}
    carried = {}
    for ws in wb.worksheets:
        header = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1), [])]
        if "Title" not in header:
            continue
        ti = header.index("Title")
        mi = {m: header.index(m) for m in MANUAL_COLS if m in header}
        if not mi:
            continue
        for row in ws.iter_rows(min_row=2, values_only=True):
            title = (row[ti] or "").strip().lower() if ti < len(row) else ""
            if not title:
                continue
            slot = carried.setdefault(title, {})
            for m, idx in mi.items():
                val = str(row[idx]).strip() if idx < len(row) and row[idx] else ""
                if val and not slot.get(m):
                    slot[m] = val
    wb.close()
    return carried


def s(v):
    return "" if pd.isna(v) else str(v).strip()


def write_readme(wb, f_title, f_bold, n):
    ws = wb.add_worksheet("README")
    q = f"'{SHEET}'!{STATUS_L}:{STATUS_L}"
    lines = [
        ("Core pool: misinformation in LLM-based multi-agent systems",
         "title"),
        ("", None),
        (f"The {n} records that meet all four criteria K1-K4 (checked in "
         "papers/reading_list.xlsx). These are read in full.", None),
        ("", None),
        ("How to use the Core pool sheet while reading:", "bold"),
        ("* Rows are ordered by reading priority (citations per year + "
         "query bonus). Work top-down or filter/sort as needed.", None),
        ("* Status: pick from the dropdown: to read / reading / read / "
         "skimmed / skip. Rows are color-coded by status.", None),
        ("* Taxonomy nodes (manual): code the paper into taxonomy nodes "
         "while reading.", None),
        ("* Notes (manual): free-text reading notes.", None),
        ("* Manual entries are carried over by paper title when the "
         "script is re-run.", None),
        ("", None),
        ("Progress:", "bold"),
    ]
    for ri, (text, style) in enumerate(lines):
        fmt = (f_title if style == "title"
               else f_bold if style == "bold" else None)
        ws.write(ri, 0, text, fmt)
    r = len(lines)
    for label, formula in (
            [(st, f'=COUNTIF({q},"{st}")') for st in STATUSES if st != "to read"]
            + [("not started", f'={n}-COUNTIF({q},"<>")+1')]):  # +1: header cell
        ws.write(r, 0, f"* {label}:")
        ws.write_formula(r, 1, formula)
        r += 1
    ws.write(r + 1, 0, "Regenerate:  python make_core_pool_sheet.py", None)
    ws.set_column(0, 0, 95)


def main():
    core = load_core(XLSX_IN)
    carried = load_existing_manual(XLSX_OUT)

    wb = xlsxwriter.Workbook(str(XLSX_OUT))
    f_title = wb.add_format({"bold": True, "font_size": 12})
    f_bold = wb.add_format({"bold": True})
    f_header = wb.add_format(
        {"bold": True, "font_color": "#FFFFFF", "bg_color": "#1f4e79",
         "valign": "vcenter", "text_wrap": True})
    f_top = wb.add_format({"valign": "top"})
    f_wrap = wb.add_format({"valign": "top", "text_wrap": True})
    f_paper = wb.add_format({"valign": "top", "text_wrap": True, "bold": True})
    f_center = wb.add_format({"align": "center", "valign": "top"})
    f_num = wb.add_format({"valign": "top", "num_format": "0"})
    f_num1 = wb.add_format({"valign": "top", "num_format": "0.0"})
    f_url = wb.add_format(
        {"font_color": "#1f4e79", "underline": 1, "valign": "top"})

    write_readme(wb, f_title, f_bold, len(core))

    ws = wb.add_worksheet(SHEET)
    n = len(core)
    last = len(HEADERS) - 1
    ws.add_table(0, 0, n, last, {
        "name": "CorePool",
        "style": "Table Style Medium 16",
        "columns": [{"header": h, "header_format": f_header} for h in HEADERS],
    })
    for ci, (_, width) in enumerate(COLUMNS):
        ws.set_column(ci, ci, width)
    ws.set_row(0, 24)
    ws.freeze_panes(1, COL["Year"])  # keep #, Status, Title in view

    for ri, (_, r) in enumerate(core.iterrows(), start=1):
        title = s(r.get("Title"))
        manual = carried.get(title.lower(), {})
        ws.set_row(ri, ROW_HEIGHT)
        ws.write_number(ri, COL["#"], ri, f_num)
        ws.write(ri, COL["Status"], manual.get("Status", ""), f_center)
        ws.write(ri, COL["Title"], title, f_paper)
        year = s(r.get("Year"))
        if year:
            ws.write_number(ri, COL["Year"], int(float(year)), f_num)
        venue = s(r.get("Venue"))
        ws.write(ri, COL["Venue"], VENUE_SHORT.get(venue, venue), f_wrap)
        ws.write(ri, COL["Published venue"], s(r.get("Published venue")),
                 f_wrap)
        ws.write_number(ri, COL["Citations"],
                        int(float(r.get("Citations") or 0)), f_num)
        ws.write_number(ri, COL["Priority"],
                        round(float(r.get("Priority") or 0), 1), f_num1)
        ws.write(ri, COL["Preprint"], s(r.get("Preprint")), f_center)
        url = s(r.get("URL"))
        if url.startswith("http"):
            ws.write_url(ri, COL["URL"], url, f_url, url)
        else:
            ws.write(ri, COL["URL"], url, f_top)
        ws.write(ri, COL["Abstract"], s(r.get("Abstract")), f_wrap)
        ws.write(ri, COL["Taxonomy nodes (manual)"],
                 manual.get("Taxonomy nodes (manual)", ""), f_wrap)
        ws.write(ri, COL["Notes (manual)"],
                 manual.get("Notes (manual)", ""), f_wrap)

    sc = COL["Status"]
    ws.data_validation(1, sc, n, sc, {
        "validate": "list", "source": STATUSES, "ignore_blank": True,
        "input_title": "Reading status",
        "input_message": "to read / reading / read / skimmed / skip"})
    for status, color in STATUS_COLORS.items():
        ws.conditional_format(1, 0, n, last, {
            "type": "formula",
            "criteria": f'=${STATUS_L}2="{status}"',
            "format": wb.add_format({"bg_color": color})})

    wb.close()
    n_carried = sum(1 for t in (s(r.get("Title")).lower()
                                for _, r in core.iterrows()) if carried.get(t))
    print(f"written: {XLSX_OUT}  ({n} core-pool papers, manual entries "
          f"carried over for {n_carried})")


if __name__ == "__main__":
    main()
