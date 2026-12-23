"""Client for the Semantic Scholar Graph API.

Each keyword query (term combination) is executed separately and its top-N
papers are kept; the result is the deduplicated union with per-query
attribution. Retrieval modes:
  * "citations": one boolean query per combination against
    /paper/search/bulk, sorted by citation count server-side.
  * "relevance", engine "local" (default): the same per-combination boolean
    bulk queries, ranked by the shared keyword-relevance score -- exact
    protocol semantics, reproducible, works without an API key.
  * "relevance", engine "api": Semantic Scholar's own relevance ranking via
    /paper/search (plain-text query per combination, optionally strictly
    post-filtered). NOTE: that endpoint is near-unusable without an API key.
"""

import difflib
import os
import re
import time

import requests

import config
from . import keywords
from .models import Paper

try:
    import tokens
    _TOKENS_KEY = (tokens.SEMANTIC_SCHOLAR_API_KEY or "").strip()
except ImportError:  # tokens.py deleted/not created
    _TOKENS_KEY = ""

# Standard resolution order: SEMANTIC_SCHOLAR_API_KEY environment variable
# first, then tokens.py. The key is sent on every request via the x-api-key
# header, as specified by the Semantic Scholar API documentation.
_ENV_KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
_API_KEY = _ENV_KEY or _TOKENS_KEY
_KEY_SOURCE = ("SEMANTIC_SCHOLAR_API_KEY environment variable" if _ENV_KEY
               else "tokens.py" if _TOKENS_KEY else "")

_RETRY_STATUS = {429, 500, 502, 503, 504}


def _fields_of_study(item: dict) -> str:
    """Deduplicated S2 field-of-study categories as 'A; B; C'."""
    categories = []
    for entry in item.get("s2FieldsOfStudy") or []:
        category = (entry or {}).get("category")
        if category and category not in categories:
            categories.append(category)
    return "; ".join(categories)


def _titles_match(a: str, b: str) -> bool:
    norm_a = re.sub(r"[^a-z0-9]+", "", a.lower())
    norm_b = re.sub(r"[^a-z0-9]+", "", b.lower())
    if norm_a == norm_b:
        return True
    return difflib.SequenceMatcher(None, norm_a, norm_b).ratio() >= 0.85


class SemanticScholarClient:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "slr-multiagent-misinformation/1.0"
        if _API_KEY:
            self.session.headers["x-api-key"] = _API_KEY
        self.has_key = bool(_API_KEY)
        self.key_source = _KEY_SOURCE
        # standard authenticated rate limit is 1 req/s; slower without a key
        # (shared public pool)
        self._min_interval = 1.1 if self.has_key else 2.0
        self._last_request = 0.0

    # -- low-level ----------------------------------------------------------

    def _request(self, method: str, path: str, *, params=None, json=None,
                 allow_404: bool = False, max_attempts: int = 30):
        url = config.S2_API_BASE + path
        last_error = None
        throttled = 0
        for attempt in range(max_attempts):
            wait = self._min_interval - (time.time() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.time()
            try:
                resp = self.session.request(method, url, params=params,
                                            json=json, timeout=90)
            except requests.RequestException as exc:
                last_error = str(exc)
                time.sleep(min(2 ** attempt, 30))
                continue
            if resp.status_code == 200:
                return resp.json()
            if allow_404 and resp.status_code == 404:
                return None
            if resp.status_code == 429:
                # The shared unauthenticated pool rejects most requests but
                # lets some through: keep retrying with moderate waits.
                last_error = "HTTP 429 (rate limited)"
                throttled += 1
                if throttled % 5 == 0:
                    print("    ... still rate-limited by Semantic Scholar, "
                          "retrying (an API key in tokens.py avoids this)",
                          flush=True)
                retry_after = resp.headers.get("Retry-After")
                time.sleep(float(retry_after) if retry_after
                           else min(4.0 + 2.0 * throttled, 20.0))
                continue
            if resp.status_code in _RETRY_STATUS:
                last_error = f"HTTP {resp.status_code}"
                time.sleep(min(2 ** attempt * 1.5, 60))
                continue
            raise RuntimeError(
                f"Semantic Scholar API error {resp.status_code} for {path}: "
                f"{resp.text[:300]}")
        raise RuntimeError(
            f"Semantic Scholar API unreachable after retries ({last_error}). "
            "Consider adding an API key in tokens.py.")

    # -- retrieval modes ----------------------------------------------------

    def _bulk_search(self, query: str, sort: str = None,
                     max_records: int = 5000):
        """Boolean bulk search, following continuation tokens up to a cap."""
        params = {"query": query, "fields": config.S2_FIELDS}
        if sort:
            params["sort"] = sort
        items = []
        total = 0
        while True:
            data = self._request("GET", "/paper/search/bulk", params=params)
            batch = data.get("data") or []
            items.extend(batch)
            total = data.get("total", len(items))
            token = data.get("token")
            if not token or not batch or len(items) >= max_records:
                return items, total
            params["token"] = token

    def search_citations(self, top_n: int, progress=print):
        """Per keyword query: top-N most cited papers (boolean bulk query,
        sorted server-side). Returns the deduplicated union."""
        pool = {}
        query_stats = []
        combos = keywords.combinations()
        for combo in combos:
            query = combo.bulk_query()
            items, total = self._bulk_search(query, sort="citationCount:desc",
                                             max_records=max(top_n, 1000))
            kept = items[:top_n]
            progress(f"  [{combo.qid}] {total:>5} matches | {combo.label()}")
            query_stats.append({"qid": combo.qid, "label": combo.label(),
                                "query": query, "matches": total,
                                "kept": len(kept)})
            self._pool_add(pool, combo.qid, kept)
        papers = self._pool_to_papers(pool, "citations")
        info = {"s2_mode": "citations (top per query, server-sorted)",
                "s2_queries": len(combos),
                "s2_unique_papers": len(papers)}
        return papers, info, query_stats

    def search_relevance(self, top_n: int, progress=print):
        """Per keyword query: top-N by the shared keyword-relevance score
        over the query's boolean match set (default relevance engine)."""
        groups = keywords.compiled_groups()
        pool = {}
        query_stats = []
        combos = keywords.combinations()
        for combo in combos:
            query = combo.bulk_query()
            items, total = self._bulk_search(query)
            items.sort(key=lambda it: (
                keywords.relevance_score(it.get("title") or "",
                                         it.get("abstract") or "", groups),
                it.get("citationCount") or 0, it.get("year") or 0),
                reverse=True)
            kept = items[:top_n]
            progress(f"  [{combo.qid}] {total:>5} matches | {combo.label()}")
            query_stats.append({"qid": combo.qid, "label": combo.label(),
                                "query": query, "matches": total,
                                "kept": len(kept)})
            self._pool_add(pool, combo.qid, kept)
        papers = self._pool_to_papers(pool, "relevance")
        for paper in papers:
            paper.notes = "keyword score {}".format(
                keywords.relevance_score(paper.title, paper.abstract, groups))
        info = {"s2_mode": "relevance (local keyword scoring per query)",
                "s2_queries": len(combos),
                "s2_unique_papers": len(papers)}
        return papers, info, query_stats

    def search_relevance_api(self, top_n: int, strict: bool = True,
                             progress=print):
        """Per keyword query: top-N by Semantic Scholar's own relevance
        ranking (plain-text query per combination). Rate-limited hard
        without an API key."""
        pool = {}
        query_stats = []
        dropped_total = 0
        combos = keywords.combinations()
        for combo in combos:
            query = combo.plain_query()
            data = self._request("GET", "/paper/search", params={
                "query": query,
                "limit": min(100, max(config.S2_API_RELEVANCE_FETCH, top_n)),
                "fields": config.S2_FIELDS,
            })
            items = data.get("data") or []
            total = data.get("total", len(items))
            kept = []
            for item in items:
                text = (f"{item.get('title') or ''} "
                        f"{item.get('abstract') or ''}")
                if strict and not combo.matches(text):
                    dropped_total += 1
                    continue
                kept.append(item)
                if len(kept) >= top_n:
                    break
            progress(f"  [{combo.qid}] {total:>7} matches | {combo.label()}")
            query_stats.append({"qid": combo.qid, "label": combo.label(),
                                "query": query, "matches": total,
                                "kept": len(kept)})
            self._pool_add(pool, combo.qid, kept)
        papers = self._pool_to_papers(pool, "relevance")
        if strict:
            progress(f"  {dropped_total} results dropped by the strict "
                     "keyword filter across all queries")
        info = {"s2_mode": "relevance (Semantic Scholar API ranking per query)",
                "s2_queries": len(combos),
                "s2_unique_papers": len(papers),
                "s2_dropped_by_strict_filter":
                    dropped_total if strict else "n/a (disabled)"}
        return papers, info, query_stats

    @staticmethod
    def _pool_add(pool, qid, kept_items):
        for rank, item in enumerate(kept_items, start=1):
            pid = item.get("paperId")
            if not pid:
                continue
            entry = pool.setdefault(pid, {"item": item, "hits": []})
            entry["hits"].append((qid, rank))

    def _pool_to_papers(self, pool, mode):
        papers = [self._to_paper(entry["item"], entry["hits"], mode)
                  for entry in pool.values()]
        papers.sort(key=lambda p: (-p.queries_hit, p.best_rank,
                                   -(p.citations or 0), p.title))
        return papers

    # -- support for the ACL Anthology source -------------------------------

    _ACL_LOOKUP_FIELDS = "citationCount,s2FieldsOfStudy"

    def s2_details_for_acl(self, records, progress=print,
                           patient: bool = True):
        """Look up citation counts + fields of study for ACL Anthology papers.

        `records` are dicts with "id", "doi" and "title". Resolution is
        attempted in three stages, because Semantic Scholar often has not yet
        linked recent ACL papers to their ACL IDs or DOIs:
          1. batch lookup by ACL ID,
          2. batch lookup by DOI,
          3. title match (one request per remaining paper).
        Returns {acl_id: {"citations": int_or_None, "fields": str}}. With
        patient=False the title-match stage gives up quickly on rate limiting
        (for lookups that are informational only).
        """
        details = {rec["id"]: {"citations": None, "fields": ""}
                   for rec in records}
        resolved = set()

        def unresolved():
            return [r for r in records if r["id"] not in resolved]

        self._batch_fill(details, resolved, unresolved(),
                         lambda r: f"ACL:{r['id']}", "ACL ID", progress)
        remaining = [r for r in unresolved() if r.get("doi")]
        self._batch_fill(details, resolved, remaining,
                         lambda r: f"DOI:{r['doi']}", "DOI", progress)

        remaining = unresolved()
        capped = remaining[:config.S2_TITLE_MATCH_CAP]
        if len(remaining) > len(capped):
            progress(f"  note: only the first {len(capped)} of {len(remaining)} "
                     "unresolved papers are looked up by title "
                     "(S2_TITLE_MATCH_CAP in config.py)")
        if capped:
            progress(f"  resolving {len(capped)} remaining papers by title match "
                     "(one request each)...")
            for rec in capped:
                item = self._match_by_title(
                    rec["title"], max_attempts=30 if patient else 5)
                if item is not None:
                    details[rec["id"]] = {
                        "citations": item.get("citationCount"),
                        "fields": _fields_of_study(item)}
                    resolved.add(rec["id"])

        progress(f"  Semantic Scholar details found for "
                 f"{len(resolved)}/{len(records)} papers")
        return details

    def _batch_fill(self, details, resolved, records, id_of, label, progress):
        if not records:
            return
        progress(f"  resolving {len(records)} papers on Semantic Scholar by {label}")
        for start in range(0, len(records), 500):
            chunk = records[start:start + 500]
            result = self._batch_lookup([id_of(r) for r in chunk])
            for rec, item in zip(chunk, result):
                if item and item.get("citationCount") is not None:
                    details[rec["id"]] = {
                        "citations": item["citationCount"],
                        "fields": _fields_of_study(item)}
                    resolved.add(rec["id"])

    def _batch_lookup(self, ids):
        try:
            return self._request("POST", "/paper/batch",
                                 params={"fields": self._ACL_LOOKUP_FIELDS},
                                 json={"ids": ids})
        except RuntimeError as exc:
            # "No valid paper ids given" = none of the ids is known to S2
            if "No valid paper ids" in str(exc):
                return [None] * len(ids)
            raise

    def _match_by_title(self, title, max_attempts: int = 30):
        data = self._request("GET", "/paper/search/match",
                             params={"query": title,
                                     "fields": self._ACL_LOOKUP_FIELDS + ",title"},
                             allow_404=True, max_attempts=max_attempts)
        items = (data or {}).get("data") or []
        if not items:
            return None
        candidate = items[0]
        if _titles_match(title, candidate.get("title") or ""):
            return candidate
        return None

    # -- helpers -------------------------------------------------------------

    @staticmethod
    def _to_paper(item: dict, hits: list, mode: str) -> Paper:
        external = item.get("externalIds") or {}
        authors = "; ".join(a.get("name", "") for a in item.get("authors") or [])
        title = item.get("title") or ""
        abstract = item.get("abstract") or ""
        return Paper(
            source="Semantic Scholar",
            queries_hit=len(hits),
            best_rank=min(rank for _, rank in hits),
            ranked_by=mode,
            paper_id=item.get("paperId", ""),
            title=title,
            authors=authors,
            year=item.get("year") or "",
            venue=item.get("venue") or "",
            citations=item.get("citationCount"),
            doi=external.get("DOI") or "",
            url=item.get("url") or "",
            abstract=abstract,
            matched_terms=keywords.describe_matches(f"{title} {abstract}"),
            queries="; ".join(f"{qid}:{rank}" for qid, rank in hits),
            fields_of_study=_fields_of_study(item),
        )
