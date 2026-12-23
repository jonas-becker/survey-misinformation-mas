"""Parse the keyword protocol from config.py and translate it per backend.

One keyword query = one Combination of a term from each concept group
(cartesian product, Q001..Q540). Each Combination can be rendered as:
  * a boolean query for the Semantic Scholar bulk-search endpoint
    (which supports (), |, +, "phrases" and * wildcards),
  * a plain-text query for the Semantic Scholar relevance endpoint
    (which supports no special syntax),
  * compiled regular expressions matched locally against title + abstract
    (used for the ACL Anthology and for strict post-filtering).
"""

import itertools
import re
from dataclasses import dataclass

import config


@dataclass(frozen=True)
class Term:
    raw: str            # term exactly as written in config.py
    words: tuple        # tokenized words (quotes/wildcard stripped)
    phrase: bool        # was double-quoted
    wildcard: bool      # had a trailing *
    regex: re.Pattern   # compiled matcher for local search


def _parse_term(raw: str) -> Term:
    text = raw.strip()
    phrase = text.startswith('"') and text.endswith('"')
    if phrase:
        text = text[1:-1]
    wildcard = text.endswith("*")
    text = text.rstrip("*")
    words = tuple(w for w in re.split(r"[\s\-]+", text) if w)
    pattern = r"\b" + r"[\s\-]+".join(re.escape(w) for w in words)
    pattern += r"\w*" if wildcard else r"\b"
    return Term(raw=raw, words=words, phrase=phrase, wildcard=wildcard,
                regex=re.compile(pattern, re.IGNORECASE))


def compiled_groups() -> list:
    """The concept groups as lists of compiled Terms."""
    return [[_parse_term(t) for t in group] for group in config.KEYWORD_GROUPS]


def matched_terms(text: str, groups) -> list:
    """For each group, the list of Terms that match `text`."""
    return [[t for t in group if t.regex.search(text)] for group in groups]


def matches_all_groups(text: str, groups) -> bool:
    return all(matched_terms(text, groups))


def relevance_score(title: str, abstract: str, groups) -> int:
    """Keyword-relevance score shared by all sources: number of distinct
    matched terms, with terms appearing in the title weighted 3x."""
    distinct = sum(len(g) for g in matched_terms(f"{title} {abstract}", groups))
    in_title = sum(len(g) for g in matched_terms(title, groups))
    return distinct + 2 * in_title


def describe_matches(text: str, groups=None) -> str:
    """Human-readable summary of which terms matched, e.g. for the output table."""
    groups = groups or compiled_groups()
    parts = []
    for name, terms in zip(config.GROUP_NAMES, matched_terms(text, groups)):
        if terms:
            parts.append(f"{name}: " + ", ".join(t.raw for t in terms))
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Semantic Scholar bulk-search boolean query rendering
# ---------------------------------------------------------------------------

def _bulk_variants(term: Term) -> list:
    """Render one Term in the bulk-search match syntax.

    The bulk API supports `word*` prefixes but no wildcard inside a phrase,
    so a phrase wildcard ("false belief*") is expanded to the base phrase
    plus its plural.
    """
    if term.phrase:
        core = " ".join(term.words)
        if term.wildcard:
            return [f'"{core}"', f'"{core}s"']
        return [f'"{core}"']
    word = "".join(term.words)
    return [word + ("*" if term.wildcard else "")]


def s2_bulk_query() -> str:
    """The whole protocol as a single boolean query (documentation/dry-run)."""
    parts = []
    for group in compiled_groups():
        variants = [v for term in group for v in _bulk_variants(term)]
        parts.append("(" + " | ".join(variants) + ")")
    return " + ".join(parts)


# ---------------------------------------------------------------------------
# Keyword queries (term combinations)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Combination:
    """One keyword query: a term from each concept group, AND-combined."""
    qid: str      # "Q001" ... "Q540"
    terms: tuple  # one Term per group

    def label(self) -> str:
        return " AND ".join(t.raw for t in self.terms)

    def bulk_query(self) -> str:
        parts = []
        for term in self.terms:
            variants = _bulk_variants(term)
            parts.append(variants[0] if len(variants) == 1
                         else "(" + " | ".join(variants) + ")")
        return " + ".join(parts)

    def plain_query(self) -> str:
        """Plain-text form for the relevance endpoint (no syntax, no hyphens)."""
        return " ".join(" ".join(t.words) for t in self.terms)

    def matches(self, text: str) -> bool:
        return all(t.regex.search(text) for t in self.terms)


def combinations() -> list:
    """All keyword queries, in stable config order."""
    combos = list(itertools.product(*compiled_groups()))
    width = max(2, len(str(len(combos))))
    return [Combination(qid=f"Q{i:0{width}d}", terms=terms)
            for i, terms in enumerate(combos, start=1)]
