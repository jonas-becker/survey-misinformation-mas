"""ACL Anthology source.

The ACL Anthology has no search API, so the official full export with
abstracts (anthology+abstracts.bib.gz, linked from the aclanthology.org
footer) is downloaded once, parsed, and cached locally. The keyword protocol
is then evaluated as regular expressions over title + abstract, which gives
exact wildcard/phrase semantics.

Each keyword query (term combination) is evaluated separately and its top-N
papers are kept; the result is the deduplicated union with per-query
attribution. Ranking within a query:
  * "relevance": the shared keyword score (matched distinct terms; title
    matches weighted 3x), ties broken by year.
  * "citations": the Anthology stores no citation counts, so counts for all
    matching papers are looked up on Semantic Scholar (by ACL ID, DOI, or
    title match).
"""

import gzip
import json

import requests

import config
from . import bibtex, keywords
from .models import Paper

RAW_BIB_PATH = config.CACHE_DIR / "anthology_abstracts.bib.gz"
DATASET_PATH = config.CACHE_DIR / "acl_anthology.jsonl.gz"

_KEEP_TYPES = {"inproceedings", "article", "incollection"}


# ---------------------------------------------------------------------------
# Dataset download / cache
# ---------------------------------------------------------------------------

def _download_bib(progress=print) -> None:
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    progress(f"  downloading {config.ACL_BIB_URL} (large file, one-time)...")
    with requests.get(config.ACL_BIB_URL, stream=True, timeout=120,
                      headers={"User-Agent": "slr-multiagent-misinformation/1.0"}) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("Content-Length", 0))
        done = 0
        next_report = 20 * 1024 * 1024
        with open(RAW_BIB_PATH, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                fh.write(chunk)
                done += len(chunk)
                if done >= next_report:
                    of_total = f" of {total / 1e6:.0f} MB" if total else ""
                    progress(f"    ... {done / 1e6:.0f} MB{of_total}")
                    next_report += 20 * 1024 * 1024
    progress(f"  download finished ({done / 1e6:.0f} MB)")


def _build_dataset(progress=print) -> list:
    progress("  parsing BibTeX (one-time, takes a moment)...")
    with gzip.open(RAW_BIB_PATH, "rt", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    entries = bibtex.parse_entries(text)

    records = []
    for entry_type, cite_key, fields in entries:
        if entry_type not in _KEEP_TYPES:
            continue  # skips e.g. whole-volume @proceedings entries
        title = bibtex.latex_to_text(fields.get("title", ""))
        if not title:
            continue
        url = (fields.get("url") or "").strip().rstrip("/")
        acl_id = url.rsplit("/", 1)[-1] if url else cite_key
        records.append({
            "id": acl_id,
            "title": title,
            "authors": bibtex.format_authors(fields.get("author")
                                             or fields.get("editor", "")),
            "year": fields.get("year", "").strip(),
            "venue": bibtex.latex_to_text(fields.get("booktitle")
                                          or fields.get("journal", "")),
            "url": url or f"https://aclanthology.org/{acl_id}",
            "doi": (fields.get("doi") or "").strip(),
            "abstract": bibtex.latex_to_text(fields.get("abstract", "")),
        })

    with gzip.open(DATASET_PATH, "wt", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    progress(f"  cached {len(records)} ACL Anthology papers -> {DATASET_PATH.name}")
    return records


def load_dataset(refresh: bool = False, progress=print) -> list:
    if DATASET_PATH.exists() and not refresh:
        with gzip.open(DATASET_PATH, "rt", encoding="utf-8") as fh:
            records = [json.loads(line) for line in fh]
        progress(f"  loaded {len(records)} ACL Anthology papers from cache")
        return records
    if refresh or not RAW_BIB_PATH.exists():
        _download_bib(progress)
    return _build_dataset(progress)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def search(rank_mode: str, top_n: int, s2_client=None, refresh: bool = False,
           progress=print):
    records = load_dataset(refresh=refresh, progress=progress)
    groups = keywords.compiled_groups()
    combos = keywords.combinations()

    # A paper matching any keyword query matches the full protocol, so the
    # union of all per-query match sets is found in one pass; the individual
    # queries are then attributed via the matched-term sets.
    matches = []
    for rec in records:
        text = f"{rec['title']} {rec['abstract']}"
        per_group = keywords.matched_terms(text, groups)
        if not all(per_group):
            continue
        matches.append({
            "record": rec,
            "terms": {t.raw for group in per_group for t in group},
            "score": keywords.relevance_score(rec["title"], rec["abstract"],
                                              groups),
        })
    progress(f"  {len(matches)} ACL papers match the keyword protocol "
             f"(union over all {len(combos)} queries)")

    info = {"acl_mode": rank_mode, "acl_dataset_size": len(records),
            "acl_keyword_matches": len(matches)}

    def year_key(m):
        year = m["record"]["year"]
        return int(year) if year.isdigit() else 0

    s2_details = {}
    if rank_mode == "citations":
        if s2_client is None:
            raise ValueError("citations mode for ACL needs a Semantic Scholar client")
        s2_details = s2_client.s2_details_for_acl(
            [m["record"] for m in matches], progress=progress)

    def citations_of(m):
        return s2_details.get(m["record"]["id"], {}).get("citations")

    def sort_key(m):
        if rank_mode == "citations":
            return (citations_of(m) or 0, m["score"], year_key(m))
        return (m["score"], year_key(m))

    # Per keyword query: filter, rank, keep top N, remember (query, rank).
    pool = {}
    query_stats = []
    for combo in combos:
        combo_matches = [m for m in matches
                         if all(t.raw in m["terms"] for t in combo.terms)]
        combo_matches.sort(key=sort_key, reverse=True)
        kept = combo_matches[:top_n]
        query_stats.append({"qid": combo.qid, "label": combo.label(),
                            "query": combo.label(),
                            "matches": len(combo_matches),
                            "kept": len(kept)})
        for rank, m in enumerate(kept, start=1):
            entry = pool.setdefault(m["record"]["id"],
                                    {"match": m, "hits": []})
            entry["hits"].append((combo.qid, rank))
    progress(f"  {len(pool)} unique ACL papers kept across all queries")

    # Enrich with citation counts / fields of study in relevance mode too --
    # informational.
    if rank_mode != "citations" and s2_client is not None and pool:
        try:
            s2_details = s2_client.s2_details_for_acl(
                [entry["match"]["record"] for entry in pool.values()],
                progress=progress, patient=False)
        except Exception as exc:  # informational only -> never fail the run
            progress(f"  (could not fetch Semantic Scholar details: {exc})")

    papers = []
    for entry in pool.values():
        m = entry["match"]
        rec = m["record"]
        hits = entry["hits"]
        papers.append(Paper(
            source="ACL Anthology",
            queries_hit=len(hits),
            best_rank=min(rank for _, rank in hits),
            ranked_by=rank_mode,
            paper_id=rec["id"],
            title=rec["title"],
            authors=rec["authors"],
            year=int(rec["year"]) if rec["year"].isdigit() else rec["year"],
            venue=rec["venue"],
            citations=s2_details.get(rec["id"], {}).get("citations"),
            doi=rec["doi"],
            url=rec["url"],
            abstract=rec["abstract"],
            matched_terms=keywords.describe_matches(
                f"{rec['title']} {rec['abstract']}", groups),
            queries="; ".join(f"{qid}:{rank}" for qid, rank in hits),
            fields_of_study=s2_details.get(rec["id"], {}).get("fields", ""),
            notes=f"keyword score {m['score']}",
        ))
    papers.sort(key=lambda p: (-p.queries_hit, p.best_rank,
                               -(p.citations or 0), p.title))
    info["acl_unique_papers"] = len(papers)
    return papers, info, query_stats
