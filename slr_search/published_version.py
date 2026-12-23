"""Find officially published variants of arXiv preprints.

Many retrieved papers exist only as arXiv preprints on Semantic Scholar even
when a peer-reviewed version exists. This module checks Crossref (which
registers publisher DOIs, not arXiv's DataCite DOIs) for a published variant
by bibliographic title search with strict verification:
  * normalized title similarity >= 0.9,
  * publication type journal-article / proceedings-article / book-chapter
    with a container (venue) title,
  * publication year within 2 years of the preprint year (if known),
  * at least one overlapping author surname (if both sides list authors).

A hit fills Paper.published_venue / Paper.published_doi; the original arXiv
URL and DOI are kept unchanged.
"""

import difflib
import re
import time

import requests

import config

CROSSREF_API = "https://api.crossref.org/works"

_PUBLISHED_TYPES = {"journal-article", "proceedings-article", "book-chapter"}


def is_arxiv_preprint(paper) -> bool:
    """A paper whose retrieved version is the arXiv preprint."""
    venue = (paper.venue or "").lower()
    doi = (paper.doi or "").lower()
    return "arxiv" in venue or doi.startswith("10.48550/")


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _titles_similar(a: str, b: str) -> bool:
    norm_a, norm_b = _normalize(a), _normalize(b)
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    return difflib.SequenceMatcher(None, norm_a, norm_b).ratio() >= 0.9


def _surnames(authors: str) -> set:
    names = set()
    for name in (authors or "").split(";"):
        parts = name.strip().split()
        if parts:
            names.add(parts[-1].lower())
    return names


def _crossref_year(item: dict):
    for key in ("published-print", "published-online", "issued"):
        parts = (item.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return parts[0][0]
    return None


class CrossrefClient:
    def __init__(self):
        self.session = requests.Session()
        agent = "slr-multiagent-misinformation/1.0"
        mailto = getattr(config, "CROSSREF_MAILTO", "").strip()
        if mailto:
            agent += f" (mailto:{mailto})"
        self.session.headers["User-Agent"] = agent
        self._last_request = 0.0

    def _request(self, params):
        last_error = None
        for attempt in range(6):
            wait = 1.0 - (time.time() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.time()
            try:
                resp = self.session.get(CROSSREF_API, params=params, timeout=60)
            except requests.RequestException as exc:
                last_error = str(exc)
                time.sleep(min(2 ** attempt, 20))
                continue
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in (429, 500, 502, 503, 504):
                last_error = f"HTTP {resp.status_code}"
                time.sleep(min(2 ** attempt * 2, 30))
                continue
            raise RuntimeError(f"Crossref error {resp.status_code}: "
                               f"{resp.text[:200]}")
        raise RuntimeError(f"Crossref unreachable after retries ({last_error})")

    def find_published(self, title: str, year, authors: str):
        """Return {'venue', 'doi', 'year'} of a published variant, or None."""
        data = self._request({"query.bibliographic": title, "rows": 5,
                              "select": "DOI,title,subtitle,container-title,"
                                        "type,author,published-print,"
                                        "published-online,issued"})
        for item in (data.get("message") or {}).get("items") or []:
            if item.get("type") not in _PUBLISHED_TYPES:
                continue
            container = (item.get("container-title") or [""])[0]
            if not container:
                continue
            cr_title = (item.get("title") or [""])[0]
            subtitle = (item.get("subtitle") or [""])[0]
            if not (_titles_similar(title, cr_title)
                    or (subtitle and _titles_similar(title,
                                                     f"{cr_title}: {subtitle}"))):
                continue
            cr_year = _crossref_year(item)
            if year and cr_year and abs(int(year) - cr_year) > 2:
                continue
            cr_surnames = {(a.get("family") or "").lower()
                           for a in item.get("author") or [] if a.get("family")}
            ours = _surnames(authors)
            if cr_surnames and ours and not (cr_surnames & ours):
                continue
            venue = f"{container} ({cr_year})" if cr_year else container
            return {"venue": venue, "doi": item.get("DOI") or "",
                    "year": cr_year}
        return None


def enrich_with_published_versions(papers, progress=print) -> int:
    """Fill published_venue/published_doi on arXiv preprints in `papers`.

    Best-effort: individual lookup failures are skipped; after 5 failures the
    remaining lookups are abandoned (Crossref probably unreachable).
    Returns the number of published versions found.
    """
    client = CrossrefClient()
    found = 0
    failures = 0
    for i, paper in enumerate(papers, start=1):
        if i % 10 == 0 or i == len(papers):
            progress(f"  [{i}/{len(papers)}] checked, "
                     f"{found} published versions found so far")
        try:
            hit = client.find_published(paper.title, paper.year, paper.authors)
        except RuntimeError as exc:
            failures += 1
            progress(f"  (lookup failed for '{paper.title[:40]}...': {exc})")
            if failures >= 5:
                progress("  giving up on the remaining Crossref lookups")
                break
            continue
        if hit:
            paper.published_venue = hit["venue"]
            paper.published_doi = hit["doi"]
            found += 1
    return found
