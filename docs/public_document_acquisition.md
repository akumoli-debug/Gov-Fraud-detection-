# Public Document Acquisition

The public-document acquisition layer fills the evidence gaps surfaced by `outputs/core_review/no_promotion_diagnostic.md`. It creates collection plans for source documents; it does not promote candidates, loosen evidence gates, or treat missing evidence alone as concern evidence.

## Command

```bash
python3 workflows/run_public_document_acquisition.py \
  --core-queue outputs/core_review/final_triage_queue.csv \
  --output-dir outputs/document_acquisition \
  --top-n 250
```

Optional environment variables:

- `SAM_API_KEY`
- `HIGHERGOV_API_KEY`
- `SERPAPI_API_KEY`
- `GOOGLE_CSE_API_KEY`
- `GOOGLE_CSE_ID`

When API access is unavailable, outputs are manual collection tasks rather than fabricated search results.

## Acquisition Ranking

Targets are ranked by `acquisition_priority_score`, not entity name or CSV order. The score is only for deciding which public documents to collect first; it is not a promotion score.

Award-history labels are conservative. Unless an entity-level historical USAspending lookup has populated `award_history_scope=full_usaspending_entity_history`, loaded-export freshness is labeled as:

- `first_seen_in_loaded_data`
- `no_prior_awards_in_loaded_data`
- `no_prior_DHS_awards_in_loaded_data`
- `possible_first_federal_award_unverified`
- `possible_first_DHS_award_unverified`

Those unverified labels receive small acquisition-priority points only. Full “first federal” priority points are reserved for `full_usaspending_entity_history` with high confidence.

The score gives weight to:

- vendor freshness and award-history asymmetry, with honest confidence labels for loaded-data-only history
- sole-source, no-bid, one-offer, urgency, letter-contract, ratification, and modification-growth context
- likely J&A, SAM notice, forecast, RFI, incumbent/no-incumbent, or alternate-source comparison value
- regulated or high-complexity services where registry/license evidence may matter
- missing state/SAM/entity evidence, possible entity-type mismatch, new registration, or CMRA/residential address context
- pass-through, workshare, or subcontracting-mismatch evidence collection value

The planner applies collection-only deprioritizers for source-backed benign explanations, obvious incumbent/public-authority/utility explanations, price-only outliers with no other high-signal factor, repeated same-vendor clusters, many prior similar DHS awards, and generic absence-only context. Name-pattern suppressors are used only to rank acquisition work; they do not mark a candidate benign forever.

Suppressors include obvious large integrators/incumbents, major federal contractors, utilities, public authorities, AbilityOne/SourceAmerica-style providers, JV/mentor-protege capability context, and parent/affiliate capability context. These entities can still rank highly when a real contradiction-shaped acquisition signal exists, such as J&A/forecast inconsistency, state/SAM/entity mismatch, regulated registry issue, pass-through mismatch, letter-contract/ratification issue, or other official/quasi-official contradiction potential.

Construction is not automatically treated as a regulated registry priority. The planner now records:

- `regulated_category_confidence`
- `registry_check_required`
- `registry_check_reason`

Construction registry collection requires license/bonding/professional-service context, a high-confidence regulated category, or high-value no-bid freshness context where a registry check is specifically useful.

`acquisition_summary.md` includes top-25 quality checks for obvious incumbents, utilities/public authorities, unverified first-federal claims, candidates with no true contradiction potential, and candidates with actual J&A/forecast/registry/state/SAM acquisition value. If more than 30% of the top 25 are obvious incumbents/utilities/public authorities, the summary prints a warning.

By default, `benign_explanation_confirmed` candidates are excluded from top manual collection. Use `--include-benign` to include them in the acquisition plan.

## Outputs

```text
outputs/document_acquisition/document_acquisition_plan.csv
outputs/document_acquisition/sam_notice_candidates.csv
outputs/document_acquisition/sam_attachment_manifest.csv
outputs/document_acquisition/procurement_forecast_targets.csv
outputs/document_acquisition/state_entity_targets.csv
outputs/document_acquisition/regulated_registry_targets.csv
outputs/document_acquisition/manual_collection_tasks.md
outputs/document_acquisition/acquisition_summary.md
```

`document_acquisition_plan.csv` includes:

- `acquisition_priority_score`
- `acquisition_priority_rank`
- `acquisition_priority_reasons`
- `deprioritization_reasons`
- `cluster_id`
- `regulated_category_confidence`
- `registry_check_required`
- `registry_check_reason`
- `suppressor_flags`
- `selected_for_manual_collection`

## Local Re-Ingestion

Save collected public documents under:

```text
data/public_documents/
  sam_notices/
  justifications/
  forecasts/
  state_entities/
  regulated_registries/
  other/
```

The v1 core pipeline includes `data/public_documents/` in its default document roots. After collecting documents, rerun:

```bash
python3 workflows/run_core_procurement_integrity_pipeline.py \
  --raw-dir data/raw \
  --output-dir outputs/core_review \
  --min-amount 1000000 \
  --top-n 50
```

The core pipeline will re-run document inventory, J&A/load-bearing claim extraction, official-document contradiction checks, regulated capability checks, entity representation diff, timeline/signature checks, route normalization, and bounded final scoring.
