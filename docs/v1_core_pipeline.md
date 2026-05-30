# V1 Core Pipeline

Product promise: public-source DHS procurement-integrity triage that finds contradiction-shaped review candidates, not generic anomalies.

## Default Command

```bash
python3 workflows/run_core_procurement_integrity_pipeline.py \
  --raw-dir data/raw \
  --output-dir outputs/core_review \
  --min-amount 1000000 \
  --top-n 50
```

## Default Steps

1. Load the DHS over-$1M universe from reconciled candidate files and raw USASpending files.
2. Reconcile amount and award linkage, preserving PIID, award key, amount source, and DHS component.
3. Apply vendor freshness and award history features: first federal award, first DHS award, first prime award, first NAICS/PSC award, prior awards, prior obligations, and award leap.
4. Apply procurement asymmetry/no-bid features: no-bid, one-offer, sole-source, limited competition, urgency, bridge/follow-on, letter contract, ratification, and modification growth.
5. Ingest locally available J&A, sole-source, limited-source, urgency, forecast, notice, amendment, and award documents.
6. Extract load-bearing justification claims.
7. Compare claims against USAspending, FFATA, SAM, forecasts, state records, and regulated registries.
8. Run regulated capability checks for specialized services.
9. Run pass-through/subcontracting mismatch checks when relationship/subaward evidence is available.
10. Build a negative evidence ledger only where absence is meaningful because an affirmative public claim requires corroboration.
11. Apply the near-miss false-positive ledger so known non-fraud patterns are capped unless a new public record creates the missing contradiction.
12. Apply the closed-candidate/reopen-trigger logic for named false positives and near misses.
13. Apply benign explanation tests and route caps.
14. Produce the final triage queue and concise case packets.

## Acquisition Logistics-Like Review Lane

Add a focused public-only review lane for detention-expansion vendors that resemble the Acquisition Logistics / Camp East Montana pattern. This lane is a candidate-finding overlay, not an allegation engine.

Trigger signals:

- ICE, DHS, Army, Navy, WEXMAC, TITUS, EDRSSV, or military-base procurement tied to immigration detention, warehouse conversion, emergency detention, short-term detention, staging, wraparound services, processing centers, transportation, medical, food, guard, or facility operations.
- Very large award or ceiling relative to the vendor's public federal-award history, especially where public reporting says the vendor has little or no detention-facility operating experience.
- Federal-land, military-base, or federally owned warehouse sites used to avoid local zoning or ordinary siting controls.
- Publicly identified subcontractors that perform core detention, construction, food, medical, guard, processing, or life-support functions.
- Public scrutiny from congressional letters, court filings, state AG complaints, official inspection reports, OSHA/DOL/enforcement records, or mainstream/local reporting tied to the same facility, PIID, order, vehicle, or named subcontractor.

Public-only promotion gates:

- Do not promote for high value, new-vendor status, thin websites, residential addresses, bad conditions, political attention, or missing subcontract lists alone.
- Promote only when public records create a contradiction or concrete concern: for example, public award scope versus public facility/operator timeline; public capability claims versus public award history/registries; public subcontractor responsibility versus official enforcement history; public environmental/safety/court findings versus procurement or transition claims; or public price/market claims versus public property/award records.
- If the only next step is an internal file, invoice, COR/QASP record, source-selection record, or FOIA/IPRA request, cap at `public_gap_only` or `agency_file_needed_not_publicly_confirmable`.

Seed terms and entities for this lane:

- Acquisition Logistics LLC, Camp East Montana, Fort Bliss, Disaster Management Group, Amentum Services.
- KVG LLC, Williamsport warehouse, Hagerstown warehouse.
- GardaWorld Federal Services, Surprise Arizona warehouse.
- Deployed Resources, Fort Bliss, El Paso tent facility.
- Rapid Deployment, Response AI Solutions, WEXMAC TITUS, Emergency Detention and Related Services Strategic Sourcing Vehicle.

Unreported-lookalike filter:

- For "next candidate" discovery, exclude companies already covered in topical news, NGO, congressional-summary, or investigative articles about the detention-expansion issue.
- Award aggregators, SAM.gov, USAspending, FPDS, GAO, court dockets, state records, OSHA/DOL records, and official inspection records may still be used; they are public records, not disqualifying "already reported" articles.
- Keep the public-only promotion gates intact: an unreported candidate is not better because it is quiet. It is only worth review if public records can create a concrete contradiction, responsibility question, or official concern.

## Core Outputs

- `outputs/core_review/final_triage_queue.csv`
- `outputs/core_review/high_priority_review_candidates.csv`
- `outputs/core_review/agency_file_needed_candidates.csv`
- `outputs/core_review/benign_explanation_confirmed.csv`
- `outputs/core_review/evidence_ledger.csv`
- `outputs/core_review/negative_evidence_ledger.csv`
- `outputs/core_review/near_miss_false_positive_ledger.csv`
- `outputs/core_review/signal_quality_audit.csv`
- `outputs/core_review/executive_summary.md`
- `outputs/core_review/comet_core_verification_prompts.md`
- `outputs/core_review/case_packets/`
- `outputs/public_only_next_batch_candidate_review_2026-05-27.md`
- `outputs/public_only_next_batch_candidate_review_2026-05-27.csv`

## Final Labels

- `high_public_record_concern`
- `elevated_public_record_concern`
- `agency_file_needed_not_publicly_confirmable`
- `public_gap_only`
- `benign_explanation_confirmed`
- `excluded_known_public_case`
- `source_incomplete_hold`

## Evidence Standard

Ordinary USAspending/FPDS metadata can support award linkage, amount, competition status, NAICS, PSC, and modification pattern. It does not become an official concern source unless it creates a hard contradiction with another public record.

Missing evidence alone cannot elevate a candidate. Absence becomes meaningful only when a J&A or other public procurement document makes an affirmative claim that should be publicly corroborable.

## Reviewer Memory From Near Misses

The pipeline now treats the last manual tranche as negative training:

- Arora/NESW-style medical staffing: do not promote IDIQ ramps or ODO findings unless public SOW/labor categories tie the contractor to the deficient function.
- Spectrum/Go & Zalez/Ahtna-style incumbent support: do not promote one-offer or bridge awards once public incumbent/facility/capability history explains the structure.
- Salient-style operations support: do not promote large one-offer task orders when public bridge/recompete records align; require RFP/PWS/mod contradiction.
- Tridant-style regulated services: close unless public SOW/order/subcontract/disposal-chain text identifies the actual regulated performer and can be checked against official registry/enforcement records.
- Corrections Consulting-style stop-work/mod leads: require public mod text before treating the label as an official concern.
- Cinka/PIDC-style regulated-facility leads: the desired shape is public award scope plus official incident/permit record at the same facility and function; promotion still requires public SOW/operator-of-record evidence tying the contractor to the regulated responsibility.
- Dentrust-style cybersecurity/medical-support leads: public GAO/SSJ statements can be high-value claim sources, but the reviewer must distinguish an evaluated weakness or protest loss from a contradiction in the ICE procurement itself. A same-system/same-requirement gate is required: the public ICE/USCIS record must identify or rely on the same EMR/medical-data system, FedRAMP/ATO/RAM/SSA/SCA posture, or satisfactory-performance claim that the GAO/FedRAMP/SAM record contradicts. GAO-recounted component-use statements and DHS-component award presence can elevate the document target, but they do not independently confirm the same system unless a public record names or describes the deployment.
- Acentra-style transition leads: public implementation delays or provider notices are oversight/performance context unless a public J&A/SOW/mod makes a specific operational or timeline claim that those notices contradict.
- TRSS/Kpler-style pass-through leads: high subaward ratio and platform-license workshare are document targets only unless a public procurement record makes a self-performance, unique-capability, no-subcontract-reliance, pricing, or LOS-relevant claim.

This memory is implemented in `src/reviewer/near_miss_false_positive_ledger.py` and documented in `docs/public_only_reviewer_near_miss_lessons.md`.

## Product Manager Review Notes

The main product defect in prior queues was not lack of scoring; it was lack of an explicit public-confirmation path. The next-batch selector should prefer rows where the confirmation record is knowable before research starts: permit/operator registry, public SSJ/J&A, GAO decision, official incident statement, public mod narrative, or property record. A candidate with a lower dollar value but a concrete public registry test should outrank a billion-dollar no-bid row whose only decisive proof would live in an agency file.
