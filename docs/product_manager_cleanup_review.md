# Product Manager Cleanup Review

This repo has matured from anomaly exploration into a narrower product: public-source DHS procurement-integrity triage that finds contradiction-shaped review candidates, not generic anomalies. The default path should now reward clean award linkage, public-document claims, public-record contradictions, vendor freshness, procurement asymmetry, entity representation mismatches, regulated capability gaps, pass-through mismatch, negative-evidence context, and benign explanation testing.

## Current Repo Map

| Area | Main files | What it does | Recommendation | Signal quality | User value | Confusion risk | Why |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Subaward triage | `workflows/run_subaward_network_triage.py`, network modules | Scores prime/subaward relationship anomalies and exports graph/worklist artifacts. | Archive from default; keep diagnostic. | Medium | Useful for relationship context. | High | Generates many anomaly rows before public-record contradiction checks. |
| Prime triage | `workflows/run_prime_award_triage.py` | Scores prime award anomalies. | Archive from default; keep diagnostic. | Medium | Useful universe builder. | Medium | Superseded by core pipeline loading/reconciliation. |
| Public corroboration | `workflows/run_public_corroboration.py`, `auto_public_review.py` | Searches/scores public corroboration evidence. | Merge concepts into evidence ledger; archive broad workflow. | Medium | Helps source-backed review. | High | Earlier route labels and broad searches blur evidence standards. |
| Deep near-miss/manual evidence | `run_deep_near_miss_review.py`, `run_manual_evidence_review.py` | Human/Comet evidence review for near misses. | Archive from default; keep as manual verification tooling. | Medium | Useful after focused queue. | Medium | Too much manual surface before core queue exists. |
| Fluid/integrated review | `run_fluid_procurement_integrity_pipeline.py`, `run_integrated_review_pipeline.py` | Older end-to-end wrappers around anomaly and corroboration stages. | Supersede with v1 core command. | Medium | Demonstrated full run. | High | Too broad and label-heavy for v1. |
| Ardent profile scan | `run_ardent_profile_scan.py`, `ardent_profile_scorer.py` | Profile-specific scan for Ardent-style patterns. | Archive as demo/diagnostic. | Medium | Useful methodology seed. | Medium | Narrow historical profile, not default product. |
| Adverse-evidence hunt | `run_dhs_adverse_evidence_hunt.py`, adverse modules | Excludes known public adverse cases. | Keep as pre-filter/input, not final hunter. | High | Prevents duplicative demos. | Low | Direct official/quasi-official adverse sources are high-value when carefully linked. |
| Latent DHS case hunt | `run_latent_dhs_case_hunt.py`, `latent_*` | Finds large/weird DHS latent candidates. | Archive from default. | Low/Medium | Useful for stress-testing gates. | High | Produced many public-gap rows and benign incumbents. |
| Latent second/third/fourth pass | latent diversification, Comet adjudication, source recovery | Resolves latent leads and benign explanations. | Archive as research history; keep test coverage. | Medium | Proven guardrail design. | High | Multi-pass naming makes default path hard to explain. |
| Fraud-indicator-first hunt | `run_fraud_indicator_first_hunt.py`, typology modules | Builds typology queues before scoring. | Merge useful typology concepts into core; not default command. | Medium | Better than amount-first triage. | Medium | Still produced many public-gap rows without contradiction evidence. |
| Contradiction resolver | `run_contradiction_resolver.py`, `source_quality_audit.py`, `typology_intersections.py` | Separates procurement metadata from actual concern sources. | Keep concepts; merge source semantics into core signal audit. | High | Clarifies what can elevate. | Low/Medium | Valuable as product guardrail, too many standalone outputs. |
| Ardent methodology expansion | `run_ardent_methodology_expansion.py`, document/claim/contradiction modules | Ingests documents, extracts claims, checks contradictions, capability, entity, timeline, signatures. | Keep modules in core. | High | Best match to v1 promise. | Low | Directly finds contradiction-shaped candidates. |
| Vendor freshness overlay | `run_vendor_freshness_overlay.py`, freshness/asymmetry/history modules | Adds first federal/DHS contract, award leap, no-bid, and J&A interaction features. | Keep modules in core; archive standalone command. | High when combined | Strong triage prioritizer. | Medium | Newness alone can be misread; core caps it. |

## Recommended V1 Default Path

Use one default command:

```bash
python3 workflows/run_core_procurement_integrity_pipeline.py \
  --raw-dir data/raw \
  --output-dir outputs/core_review \
  --min-amount 1000000 \
  --top-n 50
```

Default modules kept:

- DHS universe and amount/award linkage loading.
- Vendor freshness and award history features.
- Procurement asymmetry/no-bid features.
- Procurement document ingest.
- J&A/load-bearing claim extraction.
- Official document contradiction checks.
- Regulated capability checks.
- Entity representation diff.
- Pass-through/subcontracting evidence where present through loaded typology and evidence rows.
- Negative evidence ledger.
- Benign explanation testing where source-backed fields exist.
- Route normalization and signal-quality audit.
- Final concise case packets and focused Comet prompts.

## Recommended Archive / Deprecated Path

Move old workflows below a "Legacy / Experimental Workflows" section in docs and README. Keep tests, raw data, and modules that still feed the core path. Do not delete old outputs automatically.

Deprecated from default:

- Standalone price-only outlier queues.
- Broad latent/near-miss hunts.
- Broad Comet prompts over all candidates.
- Case packets for every public-gap-only row.
- Repeated same-vendor cluster passes.
- Any route vocabulary outside the final seven v1 labels.

## Product Rule

If a module does not help produce a final label or a case-packet section, it should not be in the default v1 path. It may remain as diagnostic or legacy tooling, but it should not be the first workflow a user sees.
