# Legacy / Experimental Workflows

These workflows are retained for diagnostics, research history, regression coverage, or demos. They are not the v1 default path.

| Workflow | Status | Superseded by / use |
| --- | --- | --- |
| `workflows/run_subaward_network_triage.py` | Diagnostic only | Core pass-through evidence and final packet sections. |
| `workflows/run_prime_award_triage.py` | Diagnostic only | Core universe loading and award-history features. |
| `workflows/build_public_corroboration_worklist.py` | Legacy | Core evidence ledger and focused Comet prompts. |
| `workflows/run_public_corroboration.py` | Legacy | Core document/evidence checks. |
| `workflows/run_deep_near_miss_review.py` | Legacy / manual review | Use only after core queue needs analyst follow-up. |
| `workflows/run_manual_evidence_review.py` | Manual evidence support | Use only for selected core candidates. |
| `workflows/run_fluid_procurement_integrity_pipeline.py` | Superseded | `run_core_procurement_integrity_pipeline.py`. |
| `workflows/run_integrated_review_pipeline.py` | Superseded | `run_core_procurement_integrity_pipeline.py`. |
| `workflows/run_ardent_profile_scan.py` | Demo / diagnostic | Core Ardent-methodology modules. |
| `workflows/run_dhs_adverse_evidence_hunt.py` | Pre-filter input | Keep as source of known public adverse exclusions. |
| `workflows/run_latent_dhs_case_hunt.py` | Experimental | Archive; useful for gate stress tests only. |
| `workflows/run_latent_second_pass_review.py` | Experimental | Archive; benign-incumbent resolution is now a core scoring cap. |
| `workflows/export_latent_comet_task_pack.py` | Experimental | Focused core Comet pack. |
| `workflows/run_latent_comet_adjudication.py` | Experimental | Manual verification only. |
| `workflows/export_latent_source_recovery_pack.py` | Experimental | Focused core Comet pack. |
| `workflows/run_latent_source_recovery_adjudication.py` | Experimental | Manual verification only. |
| `workflows/run_fraud_indicator_first_hunt.py` | Superseded as default | Core signal audit and contradiction-first scoring. |
| `workflows/run_contradiction_resolver.py` | Superseded as default | Core route normalization and signal-quality audit. |
| `workflows/run_ardent_methodology_expansion.py` | Module source | Its document/claim/contradiction modules feed core. |
| `workflows/run_vendor_freshness_overlay.py` | Module source | Its freshness/asymmetry modules feed core. |

Price-only outlier queues, generic thin-footprint searches, broad public-gap packet generation, and broad Comet prompt exports should not be run before the core pipeline.
