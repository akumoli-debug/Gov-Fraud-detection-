# DHS Subaward Network Triage

This workspace contains a DHS-focused public-source contract and subaward anomaly triage workflow. It surfaces candidates for analyst review, public-source corroboration, and innocent-explanation testing only. It does not label an entity or relationship as fraud, guilty, or legally responsible for misconduct.

Default project framing:

- DHS-only by default, using awarding/funding agency, department, subagency, office, and DHS component fields.
- Tier 3 means contract/data anomaly only.
- Tier 2 requires meaningful public corroboration tied to the same vendor, award, relationship, or procurement pattern.
- Tier 1 is only Tier 1-eligible when official enforcement-style evidence is found, such as DOJ, DHS OIG, court, GAO sustained protest, SAM exclusion/debarment, settlement, indictment, judgment, civil complaint, or equivalent official records.
- High-risk DHS contexts increase review priority only. They do not imply wrongdoing.

## Run

Put raw USASpending-style files in `data/raw/`:

- `Contracts_Subawards_*.csv`
- `Contracts_PrimeTransactions_*.csv`
- zip files containing CSVs with those same filename patterns

Then run:

```bash
python3 workflows/run_subaward_network_triage.py --raw-dir data/raw --output-dir outputs --dhs-only
python3 workflows/run_prime_award_triage.py --raw-dir data/raw --output-dir outputs --dhs-only
```

The critical join is:

```text
subawards.prime_award_unique_key = primes.contract_award_unique_key
```

The script concatenates all loaded prime transaction parts before joining. If only `part01_of03` or another incomplete prime part set is present, unmatched subawards are reported as data-quality context, not as suspicious.

By default the scripts process all loaded rows. They only cap input rows when `--limit` is explicitly passed.

Useful options:

- `--dhs-only` / `--no-dhs-only`
- `--min-award-amount 1000000`
- `--limit N`
- `--top-n N` for an optional per-stage candidate cap; final top-10 ranking is handled by the worklist/public corroboration stages after full scoring.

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
python3 workflows/build_public_corroboration_worklist.py --min-award-amount 1000000 --top-n 10
```

This writes:

- `outputs/master_candidates.csv`
- `outputs/public_corroboration_worklist.csv`
- `outputs/referral_memo_template.md`
- `outputs/executive_summary.md`
- `outputs/top_10_high_priority_candidates.csv`
- `outputs/top_10_high_priority_memos.md`
- `outputs/top_10_high_priority_summary.md`

The top-10 list is selected after the full candidate file is scored. Tier 2 candidates are listed first, followed by the highest-priority Tier 3 candidates. Candidates with missing amount fields are marked `amount_unknown`; they are not silently dropped.

The priority score combines local anomaly score, public corroboration score when present, high-value score, DHS context score, evidence quality score, optional public operating-reality priority effect, and an innocent-explanation discount.

## Amount Provenance Guardrail

Relationship/subaward candidates use the exact relationship amount by default: `subaward_amount`. Prime award totals and entity aggregate exposure are preserved as separate context fields, but they must not inflate the relationship-level `amount_at_issue`.

Required amount provenance fields include `amount_at_issue_source`, `amount_at_issue_basis`, `amount_at_issue_award_key`, and `amount_at_issue_piid`. For relationship candidates, `amount_at_issue_award_key` must match the candidate's `prime_award_unique_key` / matched prime award key. A same-award prime total may appear as `prime_award_total_for_matched_key`, but it is not treated as the subawardee's amount unless the subaward itself has that value.

Entity aggregate exposure is labeled with `amount_at_issue_source = entity_aggregate` and an aggregate basis. It should not be described as a relationship amount.

If amount provenance is missing or a relationship amount appears to come from a different award key or PIID, the pipeline marks an amount reconciliation warning and treats the issue as data-quality review context rather than a promotion signal. Run:

```bash
python3 workflows/check_amount_reconciliation.py
```

This writes `outputs/amount_reconciliation_warnings.csv` and prints counts for checked candidates, relationship candidates, mismatches, corrected/recommended corrections, and unresolved missing-provenance rows.

## Integrated Review Pipeline

The integrated pipeline runs the normal DHS anomaly triage, amount reconciliation, corrected candidate export, automated public evidence review, and final routed queue creation in one command.

## Fluid Procurement-Integrity Review Pipeline

The main end-to-end review command is the fluid pipeline. It moves DHS candidates through suspicion/anomaly detection, public-source evidence collection, automated reviewer scoring, deep threshold review, confirmation classification, and finalization into case packets and reviewer queues.

Full run:

```bash
python3 workflows/run_fluid_procurement_integrity_pipeline.py \
  --raw-dir data/raw \
  --output-dir outputs \
  --top-n 25 \
  --refresh \
  --live
```

Reuse existing raw/worklist outputs:

```bash
python3 workflows/run_fluid_procurement_integrity_pipeline.py \
  --output-dir outputs \
  --skip-raw-rebuild \
  --top-n 25 \
  --refresh \
  --live
```

Live source configuration is read from `.env` or the shell environment:

- `SAM_API_KEY` — recommended for SAM.gov entity registration / exclusion lookups.
- `SERPAPI_API_KEY` — **optional**. If absent, web-search probes are skipped with
  `provider_status = disabled_manual_comet_mode` (not treated as negative evidence)
  and the Comet-assisted public-evidence workflow takes over.
- `GOOGLE_CSE_API_KEY` and `GOOGLE_CSE_ID` — **optional**. Same behaviour as
  SerpAPI when absent.

The command prints only whether each provider is configured. It does not print
credential values. `.env` is ignored by git. The pipeline never requires the web-search
keys; the Comet-assisted workflow below is the supported substitute.

Fluid outputs are written under `outputs/fluid_review/`, including:

- `01_suspicion_queue.csv`
- `02_auto_reviewer_results.csv`
- `final_summary.md`
- `final_summary.csv`
- `final_candidates.md`
- `final_candidates.csv`
- `queues/*.csv`
- `case_packets/*.md`
- `case_packets/*.json`
- `evidence/live_public_evidence.jsonl`
- `evidence/negative_searches.csv`
- `evidence/source_coverage.csv`
- `agency_file_questions.csv`

Final confirmation statuses describe public-record review posture only: `confirmed_public_record_contradiction`, `confirmed_public_record_gap`, `confirmed_benign_explanation`, `confirmed_data_quality_issue`, `confirmed_basic_relationship`, `source_incomplete_hold`, `agency_file_needed_not_publicly_confirmable`, `insufficient_public_evidence`, `ardent_grade_case_candidate`, and `reporter_grade_case_candidate`.

If SAM.gov or USASpending coverage is unavailable, candidates are routed to
`source_incomplete_hold` unless partial coverage is explicitly allowed. Google
CSE and SerpAPI are optional; when absent, web-search probes are recorded as
`disabled_manual_comet_mode` and the Comet-assisted public-evidence workflow
described below supersedes them — they are never treated as negative evidence
or used to lower source coverage. Negative searches are logged as coverage and
cannot promote a candidate by themselves. Relationship candidates use
`subaward_amount` as the amount at issue; entity aggregates and cross-award
amount contamination route to data-quality handling.

### Comet-assisted public-evidence review

When SerpAPI / Google CSE quotas are exhausted or those keys are not configured,
use the Comet-assisted manual-evidence workflow. Comet (or any browser agent)
performs the citation gathering; the pipeline ingests structured JSON evidence
and feeds it into the conviction-scoring rules. SerpAPI and Google CSE are no
longer required at any step.

Workflow:

a. **Export Comet prompts** for candidates that need a second-pass review:

   ```bash
   python3 workflows/export_comet_research_prompts.py \
     --input outputs/fluid_review/final_candidates.csv \
     --output-dir outputs/fluid_review
   ```

   By default this targets `confirmed_public_record_gap`,
   `agency_file_needed_not_publicly_confirmable`, `public_gap_followup_needed`,
   `elevated_public_concern_review`, `high_public_record_concern_review`, and
   `public_record_contradiction_review_needed`. Use `--names "ALPHA MARINE
   SERVICES LLC,CHEROKEE STRATEGIC SOLUTIONS,..."` to override.

   Outputs:
   - `outputs/fluid_review/comet_research_prompts.md` — self-contained tasks to
     paste into Comet.
   - `outputs/fluid_review/comet_research_tasks.csv` — tracking sheet.
   - `outputs/fluid_review/comet_evidence_template.jsonl` and `.csv` — empty
     schema-shaped stubs.

b. **Run each task in Comet.** Comet returns a JSON object per candidate
   matching the schema in the prompt. Comet must cite a `source_url` for every
   evidence item that is not flagged `uncited` — uncited claims are capped at a
   maximum ±5 score impact and cannot drive `high_public_record_concern` or
   `public_record_contradiction_review_needed`.

c. **Paste Comet output** as one JSON object per line into
   `outputs/fluid_review/comet_evidence_filled.jsonl`.

d. **Ingest the evidence:**

   ```bash
   python3 workflows/ingest_comet_evidence.py \
     --input outputs/fluid_review/comet_evidence_filled.jsonl
   ```

   Outputs:
   - `outputs/fluid_review/comet_ingested_evidence.jsonl`
   - `outputs/fluid_review/comet_ingested_scores.csv`
   - `outputs/fluid_review/comet_augmented_conviction_review.md`
   - `outputs/fluid_review/comet_source_matrix.csv`

   Evidence is validated, deduplicated by `(candidate_id, source_url,
   claim_type)`, and scored: cited official public contradictions raise
   concern, official benign signals lower it, missing or `not_checked`
   negative searches do not change the score, and uncited claims have hard-capped
   impact.

e. **Rerun the survivor conviction review with the manual evidence:**

   ```bash
   python3 workflows/run_survivor_conviction_review.py \
     --manual-evidence outputs/fluid_review/comet_evidence_filled.jsonl \
     --manual-comet-mode
   ```

   `--manual-comet-mode` tells the workflow not to require any live web-search
   API; SAM, USAspending, local exports, and the Comet-supplied evidence are
   sufficient. Source coverage grades upgrade automatically when Comet supplies
   cited evidence (A: official APIs + Comet cited evidence + negative searches;
   B: official/local + Comet cited evidence; C: local + partial Comet evidence;
   D: local only).

Every markdown report includes:

```text
These are public-source anomaly triage and procurement-integrity review candidates only. They are not fraud findings or conclusions of wrongdoing.
```

Full rebuild:

```bash
python3 workflows/run_integrated_review_pipeline.py --raw-dir data/raw --output-dir outputs --limit 100 --refresh
```

Daily refresh:

```bash
python3 workflows/run_daily_review_refresh.py --output-dir outputs --top-n 25 --refresh
```

Top 10 only:

```bash
python3 workflows/run_integrated_review_pipeline.py --output-dir outputs --skip-raw-rebuild --top-n 10 --refresh
```

Offline smoke test:

```bash
python3 workflows/run_integrated_review_pipeline.py --output-dir outputs --skip-raw-rebuild --top-n 10 --offline
```

Validation commands:

```bash
python3 -m py_compile workflows/run_integrated_review_pipeline.py workflows/run_daily_review_refresh.py src/reviewer/*.py tests/*.py
python3 -m unittest tests/test_integrated_review_pipeline.py
python3 workflows/run_integrated_review_pipeline.py --output-dir outputs --skip-raw-rebuild --top-n 10 --refresh
```

Integrated outputs are written under `outputs/integrated_review/`, including final summaries, final top candidates, routed queues, evidence JSONL, and negative-search coverage CSVs.

## Subaward Data-Quality Guardrails

Same-UEI rows are handled conservatively because public subaward files can contain source-system artifacts.

- Zero-dollar subaward rows are marked `zero_dollar_subaward_record`. If the prime and subawardee UEI are also the same, the row is marked `same_uei_zero_dollar_data_quality_artifact` and `zero_dollar_same_uei_artifact`.
- Zero-dollar or missing subaward amounts suppress ratio and workshare flags, including `subaward_ratio_over_50_percent`, `subaward_ratio_over_80_percent`, `subaward_ratio_over_95_percent`, `subaward_ratio_over_100_percent`, `cumulative_subawards_exceed_loaded_prime_value`, and `pass_through_review`.
- Same-UEI zero-dollar rows must not be treated as subcontracting evidence, pass-through evidence, or high-ratio evidence. They remain Tier 3 data-quality candidates unless independent external evidence supports a separate review signal.
- Same-UEI duplicate rows are marked `probable_duplicate_self_reporting_artifact` when they mirror another row for the same prime award, subaward number, amount, and action date but the other row reports a different non-prime subawardee UEI.
- Probable duplicate self-reporting artifact rows are preserved in evidence output with `excluded_from_ratio = true` and `exclusion_reason = probable_duplicate_self_reporting_artifact`, but they are excluded from deduped cumulative ratio calculations by default.
- Candidate memos distinguish `prime_current_total_value`, `prime_potential_total_value`, `raw_subaward_amount`, `deduped_cumulative_subaward_amount`, raw ratio, deduped ratio, and `ratio_calculation_status`.

## Typologies

The scoring layer maps review signals into DHS public-source review-signal typologies, while preserving cautious language:

- subcontracting, workshare, or front-company review signals
- overbilling / price-review signals, only when supported by unit/modification/public evidence
- no-bid, sole-source, one-offer, or low-competition awards
- recently incorporated or low-track-record vendors receiving large DHS awards
- opaque operations, missing public footprint, unclear capabilities, or weak past-performance signals
- contract splitting or values just below oversight thresholds, especially near `$100,000`
- rushed procurement, cancelled/reissued contracts, limited competition, or unusual timing
- political favoritism, lobbying, revolving-door, or conflict-of-interest signals only when externally corroborated by a credible public source
- pass-through/workshare review where subawards exceed 50% of prime value or repeat with the same partner
- high-risk DHS operating contexts such as immigration enforcement, detention, aviation, advertising/media, surveillance/biometrics, emergency procurement, and professional services

## Public Operating Reality Checks

The public corroboration workflow adds an optional public operating-reality layer. It is a soft prioritization layer only; it does not create findings and cannot promote a candidate above Tier 3 by itself.

Outputs include `operating_reality_score`, `public_footprint_score`, `capability_alignment_score`, `operating_reality_flags`, and `operating_reality_summary`.

Soft flags include:

- `public_footprint_thin_for_award_size`
- `no_relevant_public_capability_found`
- `no_active_hiring_for_large_service_award`
- `address_appears_shared_or_registered_agent`
- `headcount_publicly_observed_under_5`
- `company_website_missing_or_thin`
- `job_postings_match_award_scope`
- `strong_past_performance_match`
- `public_capability_match_found`
- `public_footprint_signal_inconclusive`

Interpretation rules:

- A thin public footprint increases review priority only when paired with a hard contract anomaly such as a high deduped subaward ratio, same address across prime/sub, set-aside workshare concern, limited competition, unusual modification pattern, or validated official/public record hit.
- No public office evidence, no LinkedIn data, or no active job postings are weak or inconclusive by themselves.
- Use the phrase "public footprint appears thin relative to award scope" rather than treating headcount, hiring, or website thinness as a standalone negative conclusion.
- Strong public capability match, strong past performance match, or relevant job postings can reduce review priority.
- The operating-reality priority effect is capped at 25 points.

LinkedIn handling:

- Do not scrape LinkedIn.
- Do not automate LinkedIn login, browser sessions, profile collection, employee downloads, or hidden data collection.
- Do not rely on LinkedIn as hard evidence.
- The workflow may store analyst-supplied observations in `linkedin_manual_headcount_observed`, `linkedin_manual_observation_date`, and `linkedin_manual_source_note`.
- If no manual observation is supplied, `headcount_signal.status` remains `not_checked`.
- The workflow may generate `linkedin_search_url_generated` for a human analyst to review manually.

Job listing handling:

- Use only public, visible-without-login sources such as company careers pages, Greenhouse public boards, Lever public boards, Workable public boards, or public job pages found by search.
- Relevant active jobs can corroborate capability.
- No jobs found is recorded as `no_active_jobs_found`, a weak/inconclusive signal rather than negative evidence.

## Public Corroboration Workflow

Run the next-stage public-source triage workflow from the repository root:

```bash
python3 workflows/run_public_corroboration.py \
  --worklist outputs/public_corroboration_worklist.csv \
  --output-dir outputs \
  --min-award-amount 1000000 \
  --top-n 10
```

For an offline dry run that only generates source URLs and empty evidence fields:

```bash
python3 workflows/run_public_corroboration.py \
  --worklist outputs/public_corroboration_worklist.csv \
  --output-dir outputs \
  --min-award-amount 1000000 \
  --top-n 10 \
  --offline
```

Optional API keys:

- `SAM_API_KEY` for SAM.gov entity registration checks
- `OPENCORPORATES_API_KEY` for OpenCorporates registry checks
- `GOOGLE_MAPS_API_KEY` for address geocoding
- `SERPAPI_API_KEY` and/or `GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_ID` are **optional**; when absent the workflow uses the Comet-assisted public-evidence path (see the "Comet-assisted public-evidence review" section above).
- `COURTLISTENER_API_KEY` for authenticated CourtListener access, when needed

Outputs:

- `outputs/public_corroboration_enriched.csv`
- `outputs/public_corroboration_evidence.jsonl`
- `outputs/public_corroboration_summary.md`
- `outputs/public_corroboration_memos/<candidate_id>.md`
- `outputs/top_10_high_priority_candidates.csv`
- `outputs/top_10_high_priority_memos.md`
- `outputs/top_10_high_priority_summary.md`

The workflow uses cautious language throughout. Candidates start as Tier 3. A candidate is suggested for Tier 2 only when a configured independent public source returns a corroborating lead, and every Tier 2 suggestion still requires analyst review. Tier 1 remains disabled except for a Tier 1-eligible label when official enforcement-style evidence is present; even then it is public enforcement history, not this system's finding. Public-source results can reflect data-quality issues, ambiguous entity names, normal subcontracting, parent/subsidiary relationships, shared offices, missing API keys, or other benign explanations.

## Automatic Reviewer / Ardent-Style Methodology Layer

Run the reviewer after public corroboration:

```bash
python3 workflows/run_automatic_review.py \
  --input-dir outputs/live_full_methodology_hardened \
  --master-candidates outputs/master_candidates.csv \
  --worklist outputs/public_corroboration_worklist.csv \
  --output-dir outputs/reviewer_full_methodology_hardened_1m \
  --strict-safety \
  --min-high-priority-amount 1000000
```

The reviewer now adds a separate Ardent-style public-record methodology layer. It does not replace `priority_score`; it computes `ardent_style_stack_score` and only sets `high_confidence_public_record_case` when the public-source stack is strong enough for an agency-file review candidate.

The layer separates:

- confirmed public-record facts;
- hypothesis-only items that require agency-file verification;
- negative searches, only where a source was actually checked.

High-priority reviewer exports require DHS linkage, at least `$1M` at issue, a load-bearing claim, documented negative searches, and a stacked public-record concern such as a public-record contradiction, a scope-tied vendor capability mismatch, or multiple procurement-process signals. Same-UEI/same-entity artifacts and generic web/SAM presence cannot become high-confidence cases automatically.

Reviewer outputs include:

- `reviewer_queue.csv`
- `high_priority_agency_file_review.csv`
- `high_priority_agency_file_review.md`
- `high_priority_dhs_agency_file_review.csv`
- `high_priority_dhs_agency_file_review.md`
- `top_10_dhs_high_priority_after_full_review.csv`
- `ardent_style_methodology_summary.md`

These are public-source procurement-integrity review aids only. Actual confirmation requires non-public contract-file materials such as proposals, representations/certifications, contracting officer notes, invoices, deliverables, subcontracting records, payment records, and communications.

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

## Automated Public Evidence Review

The automated public evidence reviewer replaces most manual public-source triage with a
structured, evidence-scored, conservatively labelled review pipeline.

### What it automates

For each candidate the workflow automatically:

1. Looks up the prime award in USASpending by PIID or award key.
2. Looks up the subaward / FFATA record in USASpending by subawardee name or UEI.
3. Queries SAM.gov for the prime and subawardee entity registration, NAICS, and active/inactive status.
4. Runs web searches for capability evidence: website, capability statement, past performance, federal contract references.
5. Runs a six-source negative-search battery: GAO bid protests, DHS OIG, Oversight.gov, CourtListener, SAM exclusion/debarment, and a debarment web search.
6. Scores the collected evidence across eight buckets (award linkage, amount provenance, capability support, negative search coverage, contradiction, benign explanation, public gap, overall priority).
7. Assigns a single conservative routing label to each candidate.

### What it cannot conclude

- It **cannot** label any relationship as fraud, corruption, or misconduct.
- It **cannot** treat missing public evidence as proof of wrongdoing. Missing evidence is recorded as a public-record gap, not a negative finding.
- It **cannot** make a final legal, investigative, or enforcement conclusion.
- It **cannot** access login-gated sources, confidential agency files, or non-public records.
- Offline mode and missing API keys produce `not_checked_offline` or `skipped_missing_client` stubs — never negative evidence.

### Conservative routing labels

| Label | Meaning |
|---|---|
| `downgrade_public_records_support_benign_explanation` | Public records support a benign explanation; no escalation recommended |
| `public_records_support_basic_relationship` | Award and relationship confirmed in public sources; no contradiction |
| `public_record_gap_agency_file_needed` | Public sources insufficient; agency file review required before routing |
| `public_record_contradiction_review_needed` | A public source may contradict the expected pattern; analyst validation needed |
| `amount_or_award_linkage_data_quality_issue` | Amount provenance or award linkage has unresolved data-quality questions |
| `unresolved_public_evidence_deeper_review_needed` | Inconclusive; deeper research or agency file review required |

### How to run — Top 10 review

```bash
python3 workflows/run_auto_public_evidence_review.py \
    --input outputs/top_10_review_candidates_relationship_scoped.csv \
    --output-dir outputs/auto_public_review \
    --limit 10 \
    --offline
```

Remove `--offline` to make live network calls (requires API keys where applicable).
Add `--refresh` to ignore the local evidence cache and re-fetch all sources.

### How to run — Full deep-review candidate set

```bash
python3 workflows/run_auto_public_evidence_review.py \
    --input outputs/deep_near_miss_review/deep_review_candidates.csv \
    --output-dir outputs/auto_public_review_deep \
    --offline
```

### Output files

| File | Contents |
|---|---|
| `auto_public_review_results.csv` | One row per candidate with all scores, label, and evidence references |
| `auto_public_review_evidence.jsonl` | One JSON object per evidence item with source, subject, and confidence |
| `auto_public_review_negative_searches.csv` | One row per negative-search source per candidate |
| `auto_public_review_summary.md` | Human-readable run summary with label distribution and skipped sources |
| `top_10_after_auto_review.csv` | Top 10 re-ranked after automated review |
| `top_10_after_auto_review.md` | Markdown narrative of the top 10 |

### Evidence scores (0–10 each)

| Score | Measures |
|---|---|
| `award_linkage_score` | How well the prime award / subaward links up in USASpending |
| `amount_provenance_score` | Cleanliness of amount tracking (reconciliation status, source field) |
| `capability_support_score` | Public capability evidence found for the subawardee |
| `negative_search_coverage_score` | How many negative sources were actually checked (not offline) |
| `contradiction_score` | Strength of any public-record contradiction found |
| `benign_explanation_score` | How strongly public records support a benign explanation |
| `public_gap_score` | How much of the expected public record is missing (checked, not found) |
| `overall_review_priority_score` | Weighted 0–100 score for analyst queue ordering |
