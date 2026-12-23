# A Survey on Misinformation Spread and Mitigation in Multi-Agent Systems

Code and data for the systematic search and selection behind the survey
(PRISMA 2020): keyword search over Semantic Scholar and the ACL Anthology,
screening workbooks, and the PRISMA flow diagram.

## Setup

```bash
pip install -r requirements.txt
```

A Semantic Scholar API key is optional but makes the search much faster. Set
the `SEMANTIC_SCHOLAR_API_KEY` environment variable, or create a `tokens.py`
(gitignored) containing `SEMANTIC_SCHOLAR_API_KEY = "..."`. The ACL Anthology
needs no key.

## Search protocol

Four concept groups, combined with AND and matched against title and abstract
(`*` is a prefix wildcard, quoted terms are phrases):

1. **LLM:** `"large language model*"`, `LLM*`
2. **Agents:** `agent*`, `multiagent*`, `"multi-agent"`
3. **Misinformation:** `misinform*`, `disinform*`, `"false information"`,
   `"incorrect information"`, `"misleading information"`, `"false belief*"`,
   `"fake news"`, `rumor*`, `poison*`, `inject*`
4. **Spread/mitigation/method:** `spread*`, `propagat*`, `disseminat*`,
   `mitigat*`, `defen*`, `detect*`, `verif*`, `simulat*`, `measur*`

One query is one term from each group, which gives 2 x 3 x 10 x 9 = 540
queries. Each query is run separately against both sources and all matches
are kept. The groups are defined in [config.py](config.py).

- **Semantic Scholar:** boolean query against the bulk search endpoint.
- **ACL Anthology:** there is no search API, so the official export with
  abstracts is downloaded once to `cache/` (about 42 MB) and the queries are
  evaluated locally as regular expressions.

Results are deduplicated across sources by DOI or normalized title. arXiv
preprints are looked up on Crossref for a published version.

## Pipeline

| Step | Command | Output |
|---|---|---|
| 1. Search | `python run_search.py` | `output/run_<timestamp>/` with `combined.csv`, `queries.csv`, `run_info.csv`, `results.xlsx`, `run.log` |
| 2. Screening workbook | `python make_reading_list.py` | `reading_list.xlsx` with one checkbox per criterion K1-K4 for every record |
| 3. Core pool workbook | `python make_core_pool_sheet.py` | `papers/core_pool.xlsx` with the records that meet K1-K4, for full-text reading |
| 4. PRISMA diagram | `python make_prisma_tikz.py` | `papers/figures/prisma_flow.tex` |

Steps 2 and 4 use the newest run in `output/` unless a run directory is
given. `python run_search.py --dry-run` prints all queries without calling
any API, and `--help` lists the remaining options.

Screening (ticking K1-K4 after step 2) and full-text assessment (setting
`Status` after step 3) are manual. The criteria are:

- **K1** Does the paper study two or more interacting LLM-based components
  (agents), described concretely (architecture, communication)?
- **K2** Is false, misleading, unsupported, or corrupted information
  introduced or generated within the system, and is its uptake, transmission,
  persistence, mitigation, or downstream effect examined?
- **K3** Does it present evidence: experiment, simulation, formal analysis,
  or measurement? Exclude proposals, visions, or positions.
- **K4** Is it a full paper (not an abstract-only record)?

## Data

The search was run on 25 August 2026. Its results and our manual decisions
are included:

| File | Content |
|---|---|
| `output/run_20260825-134940/` | Search results: all 1,227 records with the queries that retrieved them, the 540 queries with match counts, and the run settings |
| `papers/reading_list.xlsx` | Title and abstract screening of all 1,227 records against K1-K4 |
| `papers/core_pool.csv` | The 164 records that meet K1-K4 |
| `papers/core_pool.xlsx` | Full-text assessment of the core pool (`Status`: `read` or `skimmed` = included, `skip` = excluded) with reading notes |
| `papers/figures/` | PRISMA flow diagram and the query term table (LaTeX) |

## Citation

```
Coming soon.
```