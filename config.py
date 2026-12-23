"""Central configuration for the systematic literature search.

Edit the keyword groups here if the search protocol changes. Terms follow the
syntax of the review protocol: a trailing ``*`` is a wildcard and double-quoted
terms are phrases (a wildcard is allowed on the last word of a phrase).
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent

# ---------------------------------------------------------------------------
# Search protocol
# ---------------------------------------------------------------------------

# The four concept groups. A paper must match at least one term from EVERY
# group (groups are AND-combined, terms inside a group are OR-combined).
KEYWORD_GROUPS = [
    # Concept 1: large language models
    ['"large language model*"', "LLM*"],
    # Concept 2: agents / multi-agent systems
    ["agent*", "multiagent*", '"multi-agent"'],
    # Concept 3: misinformation
    [
        "misinform*",
        "disinform*",
        '"false information"',
        '"incorrect information"',
        '"misleading information"',
        '"false belief*"',
        '"fake news"',
        "rumor*",
        "poison*",
        "inject*",
    ],
    # Concept 4: spread / countermeasures / study methods
    [
        "spread*",
        "propagat*",
        "disseminat*",
        "mitigat*",
        "defen*",
        "detect*",
        "verif*",
        "simulat*",
        "measur*",
    ],
]

GROUP_NAMES = ["LLM", "agent", "misinformation", "spread/counter"]

# One keyword query = one combination of a term from each group (cartesian
# product), e.g. Q001 = "large language model*" AND agent* AND misinform*
# AND spread*. With the groups above that makes 2 x 3 x 10 x 9 = 540 queries.
# Each query is run separately; the per-source result is the deduplicated
# union with per-query attribution.

# ---------------------------------------------------------------------------
# Retrieval behaviour
# ---------------------------------------------------------------------------

# "relevance" or "citations" -- can be overridden per source on the CLI.
DEFAULT_RANK_MODE = "relevance"

# How many papers to keep PER KEYWORD QUERY. Set high enough that no query is
# truncated: the search retrieves ALL boolean matches (complete retrieval, no
# ranking cutoff). 5000 is the bulk paginator's per-query cap; the largest
# real query is far below it.
TOP_N = 5000

# S2 relevance engine "api": results fetched per query before the strict
# keyword filter is applied (the first TOP_N passing papers are kept).
# The endpoint returns at most 100 per request; the code fetches at least
# TOP_N regardless of this setting.
S2_API_RELEVANCE_FETCH = 100

# ACL citation lookup: papers that Semantic Scholar cannot resolve by ACL ID
# or DOI are matched by title, one request per paper. This caps how many.
S2_TITLE_MATCH_CAP = 300

# Retrieved arXiv preprints are checked on Crossref for an officially
# published version. Optionally add your e-mail to use Crossref's "polite"
# pool (recommended etiquette, faster and more reliable): CROSSREF_MAILTO =
# "you@example.org". Set ARXIV_PUBLISHED_LOOKUP = False to skip the check.
ARXIV_PUBLISHED_LOOKUP = True
CROSSREF_MAILTO = ""

# S2 relevance engine "api": drop papers whose title+abstract do not strictly
# match the query's keyword terms (the relevance engine also returns
# purely semantic matches). Disable with --no-strict for higher recall.
STRICT_KEYWORD_FILTER = True

# ---------------------------------------------------------------------------
# Endpoints, caching, output
# ---------------------------------------------------------------------------

S2_API_BASE = "https://api.semanticscholar.org/graph/v1"
S2_FIELDS = ("title,abstract,year,venue,authors,citationCount,externalIds,"
             "url,s2FieldsOfStudy")

ACL_BIB_URL = "https://aclanthology.org/anthology+abstracts.bib.gz"

CACHE_DIR = PROJECT_ROOT / "cache"
OUTPUT_DIR = PROJECT_ROOT / "output"
