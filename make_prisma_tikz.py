"""PRISMA 2020 flow diagram as TikZ, generated from the pipeline data.

Reads
  <run>/run_info.csv                identification numbers (Semantic Scholar,
                                    ACL Anthology, duplicates merged)
  papers/reading_list.xlsx          screening: K1-K4 checkboxes for every
                                    retrieved record (sheet "Reading list")
  papers/core_pool.xlsx             eligibility: full-text reading of the
                                    core pool (sheet "Core pool",
                                    column "Status": read / skimmed = included,
                                    skip = excluded, empty = not yet decided)
  <run>/snowballing.csv             optional, records found via citation
                                    searching ("Decision" column: include /
                                    exclude-* / empty) -> adds the PRISMA
                                    "other methods" column

Screening exclusions are attributed to the FIRST unmet criterion in the order
K1 -> K2 -> K3 -> K4, so the listed reasons sum to the excluded records.

Writes
  papers/figures/prisma_flow.tex             \\input this in the paper: a
                                              figure* spanning both columns of
                                              the ACL layout (top of page,
                                              caption below), tikz embedded
  papers/figures/prisma_flow_standalone.tex   same picture as a standalone
                                              document (compile to preview)

Usage:
    python make_prisma_tikz.py                          # newest run
    python make_prisma_tikz.py output/run_<ts> [--out papers/figures]
"""

import argparse
import csv
import sys
import warnings
from collections import Counter
from pathlib import Path

import config
from slr_search.runs import find_run_dir, read_run_info

READING_LIST = config.PROJECT_ROOT / "papers" / "reading_list.xlsx"
CORE_POOL = config.PROJECT_ROOT / "papers" / "core_pool.xlsx"
OUT_DIR = config.PROJECT_ROOT / "papers" / "figures"

# Short labels for the screening criteria (first unmet criterion counts).
K_LABELS = {
    "K1": "K1: not a multi-agent LLM system",
    "K2": "K2: no misinformation in the system",
    "K3": "K3: no empirical evidence",
    "K4": "K4: not a full paper",
}
INCLUDED_STATUS = {"read", "skimmed"}
EXCLUDED_STATUS = {"skip"}


# ---------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------

def _truthy(v):
    return v is True or (isinstance(v, str)
                         and v.strip().lower() in ("yes", "true", "1", "x"))


def _load_sheet(path, sheet):
    import openpyxl
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if sheet not in wb.sheetnames:
        sys.exit(f"error: sheet {sheet!r} not found in {path}")
    rows = list(wb[sheet].iter_rows(values_only=True))
    wb.close()
    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    return header, rows[1:]


def _col(header, prefix):
    for i, h in enumerate(header):
        if h.startswith(prefix):
            return i
    sys.exit(f"error: no column starting with {prefix!r}")


def read_screening(path):
    """Per-record K1-K4 decisions -> funnel counts."""
    header, rows = _load_sheet(path, "Reading list")
    ti = _col(header, "Title")
    ki = [_col(header, k) for k in ("K1", "K2", "K3", "K4")]
    rows = [r for r in rows if ti < len(r) and r[ti]]
    first_fail = Counter()
    passed = 0
    for r in rows:
        for k, i in zip(K_LABELS, ki):
            if not _truthy(r[i]):
                first_fail[k] += 1
                break
        else:
            passed += 1
    return {"total": len(rows), "excluded": first_fail, "passed": passed}


def read_eligibility(path):
    """Full-text reading status of the core pool."""
    header, rows = _load_sheet(path, "Core pool")
    ti, si = _col(header, "Title"), _col(header, "Status")
    rows = [r for r in rows if ti < len(r) and r[ti]]
    status = Counter((r[si] or "").strip().lower() for r in rows)
    included = sum(c for s, c in status.items() if s in INCLUDED_STATUS)
    excluded = sum(c for s, c in status.items() if s in EXCLUDED_STATUS)
    pending = len(rows) - included - excluded
    return {"total": len(rows), "included": included, "excluded": excluded,
            "pending": pending}


def read_snowballing(path):
    if not path.exists():
        return None
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    dec = Counter((r.get("Decision") or "").strip().lower() for r in rows)
    included = dec.get("include", 0)
    excluded = sum(c for d, c in dec.items() if d.startswith("exclude"))
    return {"total": len(rows), "included": included, "excluded": excluded,
            "pending": len(rows) - included - excluded}


# ---------------------------------------------------------------------------
# tikz
# ---------------------------------------------------------------------------

def n(v):
    """Format a count as  n = 1\\,216."""
    return "$n$\\,=\\," + f"{v:,}".replace(",", "\\,")


def tex(s):
    for a, b in (("\\", "\\textbackslash{}"), ("&", "\\&"), ("%", "\\%"),
                 ("#", "\\#"), ("_", "\\_"), ("$", "\\$")):
        s = s.replace(a, b)
    return s


MACROS = r"""\providecommand{\phead}[1]{{\sffamily\small\bfseries #1}}
\providecommand{\psub}[1]{{\sffamily\footnotesize\color{black!75}#1}}
\providecommand{\pnohyph}{\hyphenpenalty=10000 \exhyphenpenalty=10000 }
"""

PREAMBLE = r"""\begin{tikzpicture}[
  font=\sffamily\small,
  node distance=5mm and 8mm,
  box/.style={draw=black!60, fill=white, rounded corners=1.5pt, line width=0.5pt,
              align=left, inner xsep=7pt, inner ysep=6pt, text width=66mm,
              execute at begin node=\pnohyph},
  side/.style={box, text width=66mm, fill=black!3},
  phase/.style={fill=black!12, text=black!80, font=\sffamily\small\bfseries,
                inner xsep=4pt, inner ysep=2pt, rounded corners=1.5pt},
  colhead/.style={font=\sffamily\small\bfseries, align=center, inner xsep=0pt,
                  inner ysep=4pt, fill=black!6, draw=black!30, rounded corners=1.5pt},
  note/.style={font=\sffamily\footnotesize\itshape, text=black!60, align=left},
  arr/.style={-{Latex[length=2.2mm, width=1.8mm]}, draw=black!70, line width=0.6pt},
]
"""


def build_tikz(info, scr, elig, snow):
    s2 = int(info.get("s2_unique_papers", 0))
    acl = int(info.get("acl_unique_papers", 0))
    dupes = int(info.get("Cross-source duplicates merged", 0))
    screened = s2 + acl - dupes
    run_date = (info.get("Run date", "") or "")[:10]
    if scr["total"] != screened:
        print(f"warning: reading list has {scr['total']} records but the run "
              f"yields {screened} after deduplication", file=sys.stderr)
    excl_screen = sum(scr["excluded"].values())
    assessed = scr["passed"]
    if elig["total"] != assessed:
        print(f"warning: {elig['total']} core-pool reports vs. {assessed} "
              "records passing K1-K4", file=sys.stderr)

    L = [PREAMBLE]
    a = L.append

    # ---- identification ---------------------------------------------------
    a(r"\node[box] (id) {")
    a(r"  \phead{Records identified from databases}\\[1pt]")
    a(f"  Semantic Scholar ({n(s2)})\\\\")
    a(f"  ACL Anthology ({n(acl)})\\\\[1pt]")
    a(f"  \\psub{{search run {tex(run_date)}}}}};")
    a(r"\node[side, right=of id] (dup) {")
    a(r"  \phead{Records removed before screening}\\[1pt]")
    a(f"  Duplicates across sources ({n(dupes)})}};")
    a(r"\draw[arr] (id) -- (dup);")

    # ---- screening --------------------------------------------------------
    a(r"\node[box, below=8mm of id] (scr) {")
    a(r"  \phead{Records screened}\\[1pt]")
    a(r"  Criteria K1--K4 applied to title")
    a(f"  and abstract ({n(screened)})}};")
    a(r"\draw[arr] (id) -- (scr);")
    a(r"\node[side, right=of scr] (scrx) {")
    a(f"  \\phead{{Records excluded}} ({n(excl_screen)})\\\\[1pt]")
    reasons = [(K_LABELS[k], scr["excluded"][k]) for k in K_LABELS
               if scr["excluded"][k]]
    for i, (label, cnt) in enumerate(reasons):
        end = "" if i == len(reasons) - 1 else r"\\"
        a(f"  \\psub{{{tex(label)}\\hskip 0pt plus 1fill {n(cnt)}}}{end}")
    a("};")
    a(r"\draw[arr] (scr) -- (scrx);")

    # ---- eligibility ------------------------------------------------------
    a(r"\node[box, below=8mm of scr] (elg) {")
    a(r"  \phead{Reports assessed for eligibility}\\[1pt]")
    a(f"  Full-text reading ({n(assessed)})}};")
    a(r"\draw[arr] (scr) -- (elg);")
    a(r"\node[side, right=of elg] (elgx) {")
    a(f"  \\phead{{Reports excluded}} ({n(elig['excluded'])})\\\\[1pt]")
    a(r"  \psub{out of scope on full-text reading}};")
    a(r"\draw[arr] (elg) -- (elgx);")

    # ---- included ---------------------------------------------------------
    total = elig["included"] + (snow["included"] if snow else 0)
    a(r"\node[box, below=8mm of elg, fill=black!6] (inc) {")
    a(r"  \phead{Studies included in the review}\\[1pt]")
    if snow:
        a(f"  via databases ({n(elig['included'])})\\\\")
        a(f"  via citation searching ({n(snow['included'])})\\\\")
        a(f"  total ({n(total)})}};")
    else:
        a(f"  ({n(total)})}};")
    a(r"\draw[arr] (elg) -- (inc);")

    # ---- other methods column --------------------------------------------
    if snow:
        a(r"\node[box, right=14mm of dup.north east, anchor=north west] (sn) {")
        a(r"  \phead{Records identified via citation searching}\\[1pt]")
        a(f"  Reference hopping from included studies ({n(snow['total'])})}};")
        a(r"\node[box, below=8mm of sn] (sne) {")
        a(r"  \phead{Reports assessed for eligibility}\\[1pt]")
        a(f"  ({n(snow['total'])})}};")
        a(r"\draw[arr] (sn) -- (sne);")
        a(r"\node[side, right=of sne] (snx) {")
        a(f"  \\phead{{Reports excluded}} ({n(snow['excluded'])})")
        if snow["pending"]:
            a(f"\\\\ \\psub{{not yet decided ({n(snow['pending'])})}}")
        a("};")
        a(r"\draw[arr] (sne) -- (snx);")
        a(r"\draw[arr] (sne.south) |- (inc.east);")

    # ---- column headers spanning main + exclusion column ------------------
    cols = [("hd", "(id)(dup)", "Identification of studies via databases")]
    if snow:
        cols.append(("hs", "(sn)(snx)",
                     "Identification of studies via other methods"))
    for name, nodes, label in cols:
        a(f"\\node[fit={nodes}, inner sep=0pt] ({name}f) {{}};")
        a(f"\\path let \\p1=({name}f.north west), \\p2=({name}f.north east) in "
          f"node[colhead, minimum width=\\x2-\\x1, anchor=south] "
          f"at ([yshift=5mm]{name}f.north) {{{label}}};")

    # ---- progress note ----------------------------------------------------
    pend = elig["pending"] + (snow["pending"] if snow else 0)
    if pend:
        a(r"\node[note, below=4mm of inc.south west, anchor=north west, "
          r"text width=120mm] {")
        a(f"  Reading in progress: {pend} of {elig['total']} reports "
          "not yet decided.};")

    # ---- phase bars (left) ------------------------------------------------
    for name, label, nodes in (("p1", "Identification", "(id)(dup)"),
                               ("p2", "Screening", "(scr)(scrx)(elg)(elgx)"),
                               ("p3", "Included", "(inc)")):
        a(f"\\node[fit={nodes}, inner sep=0pt] ({name}) {{}};")
        a(f"\\path let \\p1=({name}.north west), \\p2=({name}.south west) in "
          f"node[phase, rotate=90, anchor=south, minimum width=\\y1-\\y2] "
          f"at ([xshift=-3mm]{name}.west) {{{label}}};")

    a(r"\end{tikzpicture}")
    return "\n".join(L) + "\n"


# The file to \input in the paper: a figure* that spans both columns of a
# two-column (ACL) layout, pinned to the top of the page, caption below.
# The picture is drawn at roughly \textwidth (6.5in) and scaled to fit it
# exactly. Self-contained: the tikzpicture is embedded, no nested \input.
FIGURE = r"""% Generated by make_prisma_tikz.py -- do not edit, regenerate instead.
% Usage: \input{prisma_flow} in a two-column document.
% Preamble needs: \usepackage{tikz} \usetikzlibrary{positioning,arrows.meta,calc,fit}
% (graphicx for \resizebox is already loaded by acl.sty).
%MACROS%
\begin{figure*}[!t]
  \centering
  \resizebox{\textwidth}{!}{%
%BODY%
  }
  \caption{PRISMA~2020 flow diagram of the systematic search and selection.}
  \label{fig:prisma}
\end{figure*}
"""

STANDALONE = r"""\documentclass[border=4mm]{standalone}
\usepackage[T1]{fontenc}
\usepackage{helvet}
\usepackage{tikz}
\usetikzlibrary{positioning,arrows.meta,calc,fit}
%MACROS%
\begin{document}
%BODY%
\end{document}
"""


def render(template, body):
    return (template.replace("%MACROS%", MACROS.rstrip("\n"))
                    .replace("%BODY%", body.rstrip("\n")))


def main(argv=None):
    p = argparse.ArgumentParser(description="PRISMA 2020 flow diagram (TikZ)")
    p.add_argument("run_dir", nargs="?", help="run directory "
                   "(default: newest output/run_*)")
    p.add_argument("--reading-list", type=Path, default=READING_LIST)
    p.add_argument("--core-pool", type=Path, default=CORE_POOL)
    p.add_argument("--out", type=Path, default=OUT_DIR)
    args = p.parse_args(argv)

    run_dir = find_run_dir(args.run_dir)
    info = read_run_info(run_dir)
    scr = read_screening(args.reading_list)
    elig = read_eligibility(args.core_pool)
    snow = read_snowballing(run_dir / "snowballing.csv")

    args.out.mkdir(parents=True, exist_ok=True)
    body = build_tikz(info, scr, elig, snow)
    tikz_path = args.out / "prisma_flow.tex"
    tikz_path.write_text(render(FIGURE, body), encoding="utf-8")
    (args.out / "prisma_flow_standalone.tex").write_text(
        render(STANDALONE, body), encoding="utf-8")

    def rel(x):
        try:
            return x.relative_to(config.PROJECT_ROOT)
        except ValueError:
            return x
    print(f"identified: S2 {info.get('s2_unique_papers')}, ACL "
          f"{info.get('acl_unique_papers')}, duplicates "
          f"{info.get('Cross-source duplicates merged')}")
    print(f"screened: {scr['total']}, excluded "
          f"{sum(scr['excluded'].values())} "
          f"({dict(scr['excluded'])}), passed {scr['passed']}")
    print(f"eligibility: {elig['total']} assessed, {elig['excluded']} "
          f"excluded, {elig['included']} included, {elig['pending']} pending")
    if snow:
        print(f"citation searching: {snow}")
    print(f"written: {rel(tikz_path)}")
    print(f"written: {rel(args.out / 'prisma_flow_standalone.tex')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
