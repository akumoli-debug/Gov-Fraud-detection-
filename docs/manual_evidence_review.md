# Manual Public-Evidence Review

This third stage is for analyst-entered public findings after the deep near-miss workflow has generated research questions. It does not run searches, fabricate negative-search results, or loosen the automatic high-priority gate.

## 1. Run Deep Near-Miss Review

```bash
python3 workflows/run_deep_near_miss_review.py \
  --near-misses outputs/reviewer_full_methodology_hardened_1m/high_priority_near_misses.csv \
  --evidence outputs/live_full_methodology_hardened/public_corroboration_evidence.jsonl \
  --master-candidates outputs/master_candidates.csv \
  --worklist outputs/public_corroboration_worklist.csv \
  --output-dir outputs/deep_near_miss_review \
  --limit 50 \
  --min-amount 1000000
```

## 2. Create Manual Evidence Template

```bash
python3 workflows/create_manual_evidence_template.py \
  --deep-candidates outputs/deep_near_miss_review/deep_review_candidates.csv \
  --research-queries outputs/deep_near_miss_review/deep_review_research_queries.csv \
  --output outputs/deep_near_miss_review/manual_public_findings_template.csv \
  --limit 50
```

The template is blank except for candidate identity, award, amount, generated research question, and suggested source type. Blank rows do not count as evidence.

## 3. Fill In Public Findings

For each search you actually perform, set `search_performed` to `True` and fill in the source and finding fields. At minimum, provide a `source_name` or `source_url`; rows without either are blocked from promotion.

Use the controlled values in the template:

- `source_type`: public source class such as `usaspending`, `sam_entity`, `state_sos`, `court_record`, `gao`, `oig`, `company_website`, or `other_public_source`.
- `finding_type`: what the search established, such as `confirmed_public_record_fact`, `public_record_contradiction`, `unsupported_load_bearing_claim`, `capability_scope_mismatch`, `required_registration_absent`, `procurement_process_defect`, `benign_explanation_supported`, or `not_found_despite_searching`.
- `reliability`: `high`, `medium`, or `low`.

Only mark `negative_search_documented` as `True` when a targeted public search was actually performed and the absence of a record is relevant to a load-bearing capability, claim, registration, process, or footprint question.

## 4. Run Manual Evidence Review

```bash
python3 workflows/run_manual_evidence_review.py \
  --manual-findings outputs/deep_near_miss_review/manual_public_findings_template.csv \
  --deep-candidates outputs/deep_near_miss_review/deep_review_candidates.csv \
  --reviewer-queue outputs/reviewer_full_methodology_hardened_1m/reviewer_queue.csv \
  --output-dir outputs/manual_evidence_review \
  --min-high-priority-amount 1000000
```

## 5. Inspect Outputs

- `outputs/manual_evidence_review/manual_evidence_scored.csv`
- `outputs/manual_evidence_review/promoted_public_record_contradiction_cases.csv`
- `outputs/manual_evidence_review/promoted_high_priority_agency_file_review_candidates.csv`
- `outputs/manual_evidence_review/unresolved_deeper_research_candidates.csv`
- `outputs/manual_evidence_review/manual_evidence_referral_packets.md`
- `outputs/manual_evidence_review/manual_evidence_diagnostics.md`

## 6. Safety Rules And Evidence Examples

Rows count as manual evidence only when all of these are true:

- `search_performed` is `True`
- `source_name` or `source_url` is present
- `source_type` is one of the allowed public-source values
- `finding_type` is one of the allowed finding values
- `reliability` is `high`, `medium`, or `low`

Examples that can count:

- A SAM.gov opportunity or justification attachment with a source URL and a documented procurement-process issue.
- A state registry or licensing search with a source URL showing a required registration was absent for the tested capability claim.
- A court, GAO, OIG, or other public record with a source name or URL that contradicts a load-bearing public claim.
- A targeted search marked `not_found_despite_searching` only when the missing record is relevant to a load-bearing capability, process, registration, or claim.

Examples that do not count:

- Blank generated-query rows.
- Rows where `search_performed` is blank or `False`.
- Rows with no `source_name` and no `source_url`.
- A finding summary without an allowed `finding_type` or allowed `reliability`.
- Generic web presence by itself.
- Duplicated USAspending evidence by itself.
- Evidence that only supports a benign explanation.
- Same-UEI, self-reference, or name-normalization artifacts.

The manual review can promote to `public_record_contradiction_case` or `high_priority_agency_file_review_candidate`, but it never assigns Tier 1, confirmed wrongdoing, or fraud labels.

Promoted candidates remain public-source procurement-integrity review candidates only. They are not allegations, adjudications, or findings, and confirmation requires non-public agency-file materials.
