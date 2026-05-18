# Subaward Network Triage

This workspace contains a public-source subaward/network triage workflow. It is designed to surface candidates for review, anomalies, and data-quality warnings only; it does not label fraud or wrongdoing.

## Run

Put raw USASpending-style files in `data/raw/`:

- `Contracts_Subawards_*.csv`
- `Contracts_PrimeTransactions_*.csv`
- zip files containing CSVs with those same filename patterns

Then run:

```bash
python3 workflows/run_subaward_network_triage.py
```

The critical join is:

```text
subawards.prime_award_unique_key = primes.contract_award_unique_key
```

The script concatenates all loaded prime transaction parts before joining. If only `part01_of03` or another incomplete prime part set is present, unmatched subawards are reported as data-quality context, not as suspicious.

## Outputs

- `outputs/schema_profile_subawards.md`
- `outputs/subaward_relationships_scored.csv`
- `outputs/entity_network_edges.csv`
- `outputs/entity_network_nodes.csv`
- `outputs/subaward_candidates_for_public_corroboration.csv`
- `outputs/subaward_findings.md`

## Master Corroboration Worklist

After the prime and subaward pipelines have produced their CSVs, run:

```bash
python3 workflows/build_public_corroboration_worklist.py
```

This writes:

- `outputs/master_candidates.csv`
- `outputs/public_corroboration_worklist.csv`
- `outputs/referral_memo_template.md`
- `outputs/executive_summary.md`

Contract-data-only candidates remain Tier 3. Tier 2 and Tier 1 require analyst-filled public corroboration fields and documented innocent-explanation testing.

## Public Corroboration Workflow

Run the next-stage public-source triage workflow from the repository root:

```bash
python3 workflows/run_public_corroboration.py \
  --worklist outputs/public_corroboration_worklist.csv \
  --output-dir outputs \
  --limit 10
```

For an offline dry run that only generates source URLs and empty evidence fields:

```bash
python3 workflows/run_public_corroboration.py \
  --worklist outputs/public_corroboration_worklist.csv \
  --output-dir outputs \
  --limit 10 \
  --offline
```

Optional API keys:

- `SAM_API_KEY` for SAM.gov entity registration checks
- `OPENCORPORATES_API_KEY` for OpenCorporates registry checks
- `GOOGLE_MAPS_API_KEY` for address geocoding
- `SERPAPI_API_KEY` or `GOOGLE_CSE_API_KEY` plus `GOOGLE_CSE_ID` for website and media search leads
- `COURTLISTENER_API_KEY` for authenticated CourtListener access, when needed

Outputs:

- `outputs/public_corroboration_enriched.csv`
- `outputs/public_corroboration_evidence.jsonl`
- `outputs/public_corroboration_summary.md`
- `outputs/public_corroboration_memos/<candidate_id>.md`

The workflow uses cautious language throughout. Candidates start as Tier 3. A candidate is suggested for Tier 2 only when a configured independent public source returns a corroborating lead, and every Tier 2 suggestion still requires analyst review. The workflow never assigns Tier 1 automatically. Public-source results can reflect data-quality issues, ambiguous entity names, normal subcontracting, parent/subsidiary relationships, shared offices, missing API keys, or other benign explanations.

## Review Dashboard

After the public corroboration workflow has produced its outputs, launch the Streamlit review dashboard:

```bash
pip install -r requirements.txt
streamlit run app.py
```

The dashboard opens at `http://localhost:8501`.

### Expected input files

The dashboard looks for these files in `outputs/` and loads the first one found:

| File | Written by |
|------|-----------|
| `outputs/candidate_public_scores.csv` | Custom scored output (primary) |
| `outputs/public_corroboration_enriched.csv` | `run_public_corroboration.py` |
| `outputs/public_corroboration_worklist.csv` | `build_public_corroboration_worklist.py` |
| `outputs/master_candidates.csv` | `build_public_corroboration_worklist.py` |

Evidence records are loaded from `outputs/evidence/*.json` (one JSON per candidate) or from
`outputs/public_corroboration_evidence.jsonl` (single JSONL file written by the pipeline).

Analysis dossiers (markdown memos) are loaded from `outputs/dossiers/*.md` or
`outputs/public_corroboration_memos/*.md`.

If none of the expected files exist the dashboard displays the full run instructions.

### Dashboard features

- **Filters** — evidence grade, recommended label (tier), recommended next step, source completeness, entity name / UEI search
- **Candidate table** — rank, entity name, UEI, pipeline score, evidence grade, tier suggested, next step, analyst confidence, incomplete sources
- **Detail view** — four tabs per candidate:
  - *Overview*: why surfaced, risk indicators, tier before/after, public records confirm/do not confirm, source status, unresolved questions
  - *Source Evidence*: source-by-source records with match status, confidence, snippets, and source links
  - *Explanations & Risks*: possible innocent explanations, tested explanations, false-positive risks, recommended public checks
  - *Dossier*: full markdown analysis memo
- **Export** — download the filtered candidate set as CSV

### Screenshots

<!-- Add screenshots here after first launch. -->

### Interpretation notes

- **Tier 3** (⚪): Contract-data candidate only. No independent public-source match has been validated. Requires corroboration before any escalation.
- **Tier 2** (🟡): At least one independent public-source lead was matched. Still requires analyst review and innocent-explanation testing. Not a finding.
- **Tier 1** (🟢): Reserved for analyst-documented public corroboration after independent validation and explicit disconfirmation of innocent explanations. Never assigned automatically.

Source status icons:

| Icon | Meaning |
|------|---------|
| ✅ | Source was queried live and returned a result |
| 🔗 | Offline mode — a search URL was generated but not fetched |
| 🔑 | API key not configured; source was skipped |
| ⚠️ | HTTP error from the source |
| 🔴 | Network error or timeout |
| 📋 | Locally computed (e.g., address-reuse count) |

A high pipeline score or Tier 2 suggestion is not a fraud determination. All results require
public-source corroboration, innocent-explanation testing, and analyst review before any
action is taken.
