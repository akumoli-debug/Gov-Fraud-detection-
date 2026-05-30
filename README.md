# DHS Procurement-Integrity Triage

## Quickstart

```bash
python3 workflows/run_core_procurement_integrity_pipeline.py \
  --raw-dir data/raw \
  --output-dir outputs/core_review \
  --min-amount 1000000 \
  --top-n 50
```

## What This Product Does

This workspace runs public-source DHS procurement-integrity triage. The v1 product is contradiction-first: it prioritizes candidates where public procurement documents, award history, entity records, regulated capability sources, subaward relationships, or negative-evidence ledgers create a review-shaped public-record issue.

The default output is a concise final queue, evidence ledger, negative evidence ledger, signal-quality audit, focused Comet prompt pack, and case packets for the highest-priority candidates.

## What It Does Not Do

It does not make allegations, adjudications, or findings. It does not treat new vendors, missing websites, thin public footprints, price outliers, limited competition, or no-bid metadata as concern evidence by themselves. It does not promote a candidate above the hardened gates without source-backed official or quasi-official contradiction/concern evidence.

## Final Labels

- `high_public_record_concern`
- `elevated_public_record_concern`
- `agency_file_needed_not_publicly_confirmable`
- `public_gap_only`
- `benign_explanation_confirmed`
- `excluded_known_public_case`
- `source_incomplete_hold`

## Evidence Standard

USAspending/FPDS metadata can support award identity, amount, competition status, NAICS, PSC, and modification pattern. It is not automatically an official concern source. It becomes elevation-relevant only when paired with another public record to create a hard contradiction or when an official/quasi-official source independently supports a public-record concern.

Missing evidence alone is not enough. Absence becomes meaningful only when a J&A, sole-source notice, forecast, or other public procurement record makes an affirmative claim that should be corroborable in public records, such as prior same-service federal performance.

## Current Public-Only Lane

For the DHS/ICE procurement-integrity workflow currently being developed, do not use FOIA, IPRA, non-public agency files, invoices, COR/QASP files, source-selection files, or internal contract files as confirmation steps. Candidates advance only when completely public records create the contradiction or concern. See `docs/public_only_procurement_integrity_guardrails.md`.

## Core Outputs

- `outputs/core_review/final_triage_queue.csv`
- `outputs/core_review/high_priority_review_candidates.csv`
- `outputs/core_review/agency_file_needed_candidates.csv`
- `outputs/core_review/benign_explanation_confirmed.csv`
- `outputs/core_review/evidence_ledger.csv`
- `outputs/core_review/negative_evidence_ledger.csv`
- `outputs/core_review/signal_quality_audit.csv`
- `outputs/core_review/executive_summary.md`
- `outputs/core_review/comet_core_verification_prompts.md`
- `outputs/core_review/case_packets/`

## Comet Verification

Run Comet verification only after the core queue exists. Use:

```text
outputs/core_review/comet_core_verification_prompts.md
```

The pack excludes price-only candidates, benign incumbents, and generic public-gap-only rows. Each prompt asks for exact award identity, J&A/load-bearing claims, official contradiction sources, vendor freshness, no-bid context, regulated capability evidence, state/SAM mismatch, pass-through evidence, benign explanations, and negative adverse searches.

## Product Docs

- `docs/v1_core_pipeline.md`
- `docs/product_manager_cleanup_review.md`
- `docs/legacy_workflows.md`
- `docs/manual_evidence_review.md`

## Legacy / Experimental Workflows

Older workflows remain available for diagnostics, regression coverage, or research history, but they are no longer the first path a user should run.

Examples:

- subaward and prime anomaly triage
- public corroboration worklists
- deep near-miss and manual evidence review
- fluid/integrated review wrappers
- Ardent profile scan
- adverse-evidence pre-filtering
- latent DHS case hunt and second/third/fourth pass latent reviews
- fraud-indicator-first hunt
- contradiction resolver
- standalone Ardent methodology expansion
- standalone vendor freshness overlay

See `docs/legacy_workflows.md` for the recommended status of each workflow.
