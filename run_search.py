"""Run the systematic keyword search against Semantic Scholar and/or the
ACL Anthology and export the results as CSV + formatted Excel.

Every keyword query (one term from each concept group, e.g. Q001 =
"large language model*" AND agent* AND misinform* AND spread*) is executed
separately and all of its matches are kept (see TOP_N in config.py). The
exported result is the deduplicated union with per-query attribution.

Examples:
    python run_search.py                                # both sources, ranked by relevance
    python run_search.py --rank citations               # both sources, ranked by citations
    python run_search.py --rank-s2 relevance --rank-acl citations
    python run_search.py --source acl --refresh-acl     # re-download the ACL dataset
    python run_search.py --dry-run                      # show all keyword queries, no API calls
"""

import argparse
import dataclasses
import datetime
import re
import sys

import config
from slr_search import acl, export, keywords, published_version
from slr_search.semantic_scholar import SemanticScholarClient


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Keyword search: LLMs x agents x misinformation x spread/mitigation")
    parser.add_argument("--source", choices=["all", "s2", "acl"], default="all",
                        help="which database(s) to query (default: all)")
    parser.add_argument("--rank", choices=["relevance", "citations"],
                        default=config.DEFAULT_RANK_MODE,
                        help="rank papers by relevance or by citation count "
                             f"(default: {config.DEFAULT_RANK_MODE})")
    parser.add_argument("--rank-s2", choices=["relevance", "citations"],
                        help="override the ranking mode for Semantic Scholar only")
    parser.add_argument("--rank-acl", choices=["relevance", "citations"],
                        help="override the ranking mode for the ACL Anthology only")
    parser.add_argument("--limit", type=int, default=config.TOP_N,
                        help="papers to keep per keyword query "
                             f"(default: {config.TOP_N})")
    parser.add_argument("--s2-relevance-engine", choices=["local", "api"],
                        default="local",
                        help="relevance mode for Semantic Scholar: 'local' runs the "
                             "boolean query once and ranks by keyword score "
                             "(reliable, reproducible; default); 'api' uses Semantic "
                             "Scholar's own relevance ranking via fused sub-queries "
                             "(API key recommended)")
    parser.add_argument("--no-strict", action="store_true",
                        help="S2 relevance 'api' engine: keep papers even if "
                             "title+abstract do not strictly match all "
                             "keyword groups")
    parser.add_argument("--refresh-acl", action="store_true",
                        help="re-download and re-parse the ACL Anthology dataset")
    parser.add_argument("--outdir",
                        help="output directory (default: output/run_<timestamp>)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the translated queries and exit")
    return parser.parse_args(argv)


def combine(all_papers):
    """Deduplicate across sources.

    Two records count as the same paper if their DOIs match OR their
    normalized titles match: the same paper often carries different DOIs
    on Semantic Scholar and in the ACL Anthology (preprint vs. anthology
    version), so DOI alone is not enough.
    """
    combined = []
    by_doi = {}
    by_title = {}
    for paper in all_papers:
        doi = (paper.doi or "").lower().strip()
        title = re.sub(r"[^a-z0-9]+", "", (paper.title or "").lower())
        existing = by_doi.get(doi) if doi else None
        if existing is None and title:
            existing = by_title.get(title)
        if existing is not None:
            existing.source = f"{existing.source} + {paper.source}"
            extra = (f"also retrieved via {paper.source} "
                     f"({paper.queries_hit} queries, best rank "
                     f"{paper.best_rank})")
            existing.notes = f"{existing.notes} | {extra}" if existing.notes else extra
            if existing.citations is None and paper.citations is not None:
                existing.citations = paper.citations
            continue
        copy = dataclasses.replace(paper)
        combined.append(copy)
        if doi:
            by_doi[doi] = copy
        if title:
            by_title[title] = copy
    return combined


class _Tee:
    """Mirror everything written to a console stream into the run log."""

    def __init__(self, stream, log_fh):
        self._stream = stream
        self._log = log_fh

    def write(self, text):
        self._stream.write(text)
        self._log.write(text)

    def flush(self):
        self._stream.flush()
        self._log.flush()


def print_summary(name, papers, shown=15):
    print(f"\n{name}: {len(papers)} unique papers across all queries "
          f"(sorted by queries hit, best rank):")
    for p in papers[:shown]:
        citations = "?" if p.citations is None else p.citations
        title = p.title if len(p.title) <= 66 else p.title[:63] + "..."
        print(f"  [{p.queries_hit:>2} queries, best rank {p.best_rank:>2}, "
              f"{citations:>5} cit.] ({p.year}) {title}")
    if len(papers) > shown:
        print(f"  ... and {len(papers) - shown} more (see output files)")


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace",
                               line_buffering=True)
    except Exception:
        pass
    args = parse_args(argv)

    if args.dry_run:
        combos = keywords.combinations()
        print(f"{len(combos)} keyword queries (one per term combination); "
              f"top {args.limit} papers are kept per query.\n")
        for combo in combos:
            print(f"{combo.qid}: {combo.label()}")
            print(f"     S2 boolean query: {combo.bulk_query()}")
            print(f"     S2 plain query (relevance engine 'api'): "
                  f"{combo.plain_query()}")
        print("\nACL Anthology term regexes (matched on title+abstract):")
        for name, group in zip(config.GROUP_NAMES, keywords.compiled_groups()):
            print(f"  {name}: " + " | ".join(t.regex.pattern for t in group))
        return 0

    # Determine the output directory up-front so the complete console log
    # can be stored alongside the results, from the very first line on.
    if args.outdir:
        outdir = config.PROJECT_ROOT / args.outdir
    else:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        outdir = config.OUTPUT_DIR / f"run_{stamp}"
    outdir.mkdir(parents=True, exist_ok=True)

    log_fh = open(outdir / "run.log", "w", encoding="utf-8", buffering=1)
    log_fh.write(f"# Command: {' '.join(sys.argv)}\n")
    log_fh.write("# Started: "
                 f"{datetime.datetime.now().isoformat(timespec='seconds')}\n\n")
    original_stdout, original_stderr = sys.stdout, sys.stderr
    sys.stdout = _Tee(original_stdout, log_fh)
    sys.stderr = _Tee(original_stderr, log_fh)
    try:
        return _run(args, outdir)
    finally:
        sys.stdout, sys.stderr = original_stdout, original_stderr
        log_fh.close()


def _run(args, outdir):
    rank_s2 = args.rank_s2 or args.rank
    rank_acl = args.rank_acl or args.rank
    strict = config.STRICT_KEYWORD_FILTER and not args.no_strict

    client = SemanticScholarClient()
    if client.has_key:
        print(f"Using the Semantic Scholar API key from {client.key_source} "
              "(authenticated, 1 request/s).\n")
    else:
        print("Note: no Semantic Scholar API key found (checked the "
              "SEMANTIC_SCHOLAR_API_KEY environment variable and tokens.py), "
              "using the shared public rate limit (slower, retries "
              "automatically).\n")

    run_info = [
        ("Run date", datetime.datetime.now().isoformat(timespec="seconds")),
        ("Sources", args.source),
        ("Rank mode Semantic Scholar", rank_s2),
        ("S2 relevance engine", args.s2_relevance_engine),
        ("Rank mode ACL Anthology", rank_acl),
        ("Papers kept per source", args.limit),
        ("Strict keyword filter (S2 relevance 'api' engine)", strict),
        ("Semantic Scholar API key used",
         f"yes (from {client.key_source})" if client.has_key else "no"),
        ("Keyword groups", " AND ".join(
            "(" + " OR ".join(g) + ")" for g in config.KEYWORD_GROUPS)),
    ]

    results = []  # (sheet_name, papers)
    query_stats_by_source = {}

    if args.source in ("all", "s2"):
        print(f"Searching Semantic Scholar (top {args.limit} per query, "
              f"ranked by {rank_s2})...")
        if rank_s2 == "citations":
            papers, info, stats = client.search_citations(args.limit)
        elif args.s2_relevance_engine == "api":
            papers, info, stats = client.search_relevance_api(args.limit,
                                                              strict=strict)
        else:
            papers, info, stats = client.search_relevance(args.limit)
        results.append(("Semantic Scholar", papers))
        query_stats_by_source["s2"] = stats
        run_info.extend(sorted(info.items()))
        print_summary("Semantic Scholar", papers)

    if args.source in ("all", "acl"):
        print(f"\nSearching ACL Anthology (top {args.limit} per query, "
              f"ranked by {rank_acl})...")
        papers, info, stats = acl.search(rank_acl, args.limit,
                                         s2_client=client,
                                         refresh=args.refresh_acl)
        results.append(("ACL Anthology", papers))
        query_stats_by_source["acl"] = stats
        run_info.extend(sorted(info.items()))
        print_summary("ACL Anthology", papers)

    # Check retrieved arXiv preprints for an officially published version
    # (Crossref); the arXiv link is kept, the published venue/DOI are stored
    # in separate fields. Runs before combine() so all sheets carry the info.
    if config.ARXIV_PUBLISHED_LOOKUP:
        preprints = [p for _, papers in results for p in papers
                     if published_version.is_arxiv_preprint(p)]
        if preprints:
            print(f"\nChecking {len(preprints)} arXiv preprints for published "
                  "versions on Crossref...")
            found = published_version.enrich_with_published_versions(preprints)
            print(f"  published versions found for {found}/{len(preprints)} "
                  "arXiv preprints")
            run_info.append(("arXiv preprints checked on Crossref",
                             len(preprints)))
            run_info.append(("arXiv preprints with published version found",
                             found))

    combined = combine([p for _, papers in results for p in papers])
    duplicates = sum(len(papers) for _, papers in results) - len(combined)
    run_info.append(("Cross-source duplicates merged", duplicates))

    queries = export.queries_table(query_stats_by_source, config.GROUP_NAMES)

    for name, papers in results:
        export.write_csv(papers, outdir / f"{name.lower().replace(' ', '_')}.csv")
    export.write_csv(combined, outdir / "combined.csv")
    export.write_queries_csv(*queries, outdir / "queries.csv")
    export.write_run_info_csv(run_info, outdir / "run_info.csv")
    export.write_workbook([("Combined", combined)] + results, run_info,
                          queries, outdir / "results.xlsx")

    print(f"\nDone. {len(combined)} unique papers "
          f"({duplicates} cross-source duplicate(s) merged).")
    print(f"Output written to: {outdir}")
    for f in sorted(outdir.iterdir()):
        print(f"  - {f.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
