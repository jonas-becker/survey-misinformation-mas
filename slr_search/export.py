"""Export retrieved papers to CSV and a pre-formatted Excel workbook."""

import csv

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

COLUMNS = ["Source", "Queries hit", "Best rank", "Ranked by", "Title",
           "Authors", "Year", "Venue", "Published venue", "Published DOI",
           "Fields of study", "Citations", "DOI", "URL", "Abstract",
           "Matched terms", "Retrieved by (query:rank)", "Paper ID", "Notes"]

_COLUMN_WIDTHS = {"Source": 18, "Queries hit": 8, "Best rank": 7,
                  "Ranked by": 10, "Title": 55, "Authors": 35, "Year": 6,
                  "Venue": 32, "Published venue": 32, "Published DOI": 26,
                  "Fields of study": 26, "Citations": 9,
                  "DOI": 26, "URL": 42, "Abstract": 90, "Matched terms": 42,
                  "Retrieved by (query:rank)": 40, "Paper ID": 26,
                  "Notes": 34}
_WRAP_COLUMNS = {"Source", "Title", "Authors", "Venue", "Published venue",
                 "Fields of study", "Abstract", "Matched terms",
                 "Retrieved by (query:rank)", "Notes"}

_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", fgColor="334155")
_LINK_FONT = Font(color="1D4ED8", underline="single")


def paper_row(paper) -> list:
    return [paper.source, paper.queries_hit, paper.best_rank, paper.ranked_by,
            paper.title, paper.authors, paper.year,
            paper.venue, paper.published_venue, paper.published_doi,
            paper.fields_of_study,
            "" if paper.citations is None else paper.citations,
            paper.doi, paper.url, paper.abstract, paper.matched_terms,
            paper.queries, paper.paper_id, paper.notes]


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

def write_csv(papers, path) -> None:
    # utf-8-sig so Excel detects the encoding when double-clicking the CSV
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        for paper in papers:
            writer.writerow(paper_row(paper))


def write_run_info_csv(run_info, path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Setting", "Value"])
        writer.writerows(run_info)


def queries_table(query_stats_by_source, group_names):
    """Merge per-source query statistics into one table (header + rows).

    query_stats_by_source: {"s2"/"acl": [{qid, label, query, matches, kept}]}
    """
    header = ["Query"] + [f"{name} term" for name in group_names]
    for source, prefix in (("s2", "S2"), ("acl", "ACL")):
        if source in query_stats_by_source:
            header += [f"{prefix} query (as executed)", f"{prefix} matches",
                       f"{prefix} kept"]
    rows = []
    from . import keywords
    for combo in keywords.combinations():
        row = [combo.qid] + [t.raw for t in combo.terms]
        for source in ("s2", "acl"):
            stats = query_stats_by_source.get(source)
            if stats is None:
                continue
            entry = next((s for s in stats if s["qid"] == combo.qid), None)
            if entry:
                row += [entry["query"], entry["matches"], entry["kept"]]
            else:
                row += ["", "", ""]
        rows.append(row)
    return header, rows


def write_queries_csv(header, rows, path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

def write_workbook(sheets, run_info, queries, path) -> None:
    """sheets: list of (sheet_name, [Paper, ...]); run_info: list of
    (key, value); queries: (header, rows) from queries_table()."""
    wb = Workbook()
    wb.remove(wb.active)
    for name, papers in sheets:
        _fill_paper_sheet(wb.create_sheet(title=name), papers)
    _fill_queries_sheet(wb.create_sheet(title="Queries"), *queries)
    _fill_run_info_sheet(wb.create_sheet(title="Run info"), run_info)
    wb.save(path)


def _fill_queries_sheet(ws, header, rows) -> None:
    ws.append(header)
    for col_idx, name in enumerate(header, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        width = 8 if name == "Query" else (60 if "query (as executed)" in name
                                           else 24)
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = (f"A1:{get_column_letter(len(header))}"
                          f"{max(len(rows) + 1, 2)}")


def _fill_paper_sheet(ws, papers) -> None:
    ws.append(COLUMNS)
    for col_idx, name in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = \
            _COLUMN_WIDTHS[name]
    ws.row_dimensions[1].height = 20

    doi_col = COLUMNS.index("DOI") + 1
    url_col = COLUMNS.index("URL") + 1
    pub_doi_col = COLUMNS.index("Published DOI") + 1
    for row_idx, paper in enumerate(papers, start=2):
        for col_idx, value in enumerate(paper_row(paper), start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.alignment = Alignment(
                vertical="top",
                wrap_text=COLUMNS[col_idx - 1] in _WRAP_COLUMNS)
        if paper.doi:
            cell = ws.cell(row=row_idx, column=doi_col)
            cell.hyperlink = f"https://doi.org/{paper.doi}"
            cell.font = _LINK_FONT
        if paper.published_doi:
            cell = ws.cell(row=row_idx, column=pub_doi_col)
            cell.hyperlink = f"https://doi.org/{paper.published_doi}"
            cell.font = _LINK_FONT
        if paper.url:
            cell = ws.cell(row=row_idx, column=url_col)
            cell.hyperlink = paper.url
            cell.font = _LINK_FONT
        ws.row_dimensions[row_idx].height = 64

    ws.freeze_panes = "D2"  # keep header row + source/rank columns visible
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(len(papers) + 1, 2)}"


def _fill_run_info_sheet(ws, run_info) -> None:
    ws.append(["Setting", "Value"])
    for col_idx in (1, 2):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 140
    for key, value in run_info:
        ws.append([key, str(value)])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
