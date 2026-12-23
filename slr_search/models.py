"""Shared record type for retrieved papers."""

from dataclasses import dataclass


@dataclass
class Paper:
    source: str          # "Semantic Scholar" | "ACL Anthology"
    queries_hit: int     # how many keyword queries retrieved this paper
    best_rank: int       # best (lowest) rank across those queries
    ranked_by: str       # "relevance" | "citations"
    paper_id: str        # S2 paperId or ACL Anthology ID
    title: str
    authors: str
    year: object         # int or ""
    venue: str
    citations: object    # int or None (unknown)
    doi: str
    url: str
    abstract: str
    matched_terms: str
    queries: str         # per-query attribution, e.g. "Q01:1; Q08:4"
    fields_of_study: str = ""   # S2 categories, e.g. "Computer Science; Medicine"
    published_venue: str = ""   # for arXiv preprints: venue of the published version
    published_doi: str = ""     # DOI of that published version (arXiv link is kept)
    notes: str = ""
