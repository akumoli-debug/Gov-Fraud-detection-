# Public Document Autocollect

The SAM.gov autocollection layer automates public-source evidence acquisition for candidates already ranked by `outputs/document_acquisition/document_acquisition_plan.csv`. It does not promote candidates, loosen evidence gates, or make findings.

## Command

```bash
python3 workflows/run_public_document_autocollect.py \
  --acquisition-plan outputs/document_acquisition/document_acquisition_plan.csv \
  --output-root data/public_documents \
  --manifest-dir outputs/document_acquisition \
  --top-n 25 \
  --mode public-only
```

Useful options:

- `--dry-run`: write planned SAM queries and source notes without API calls or downloads.
- `--max-api-results 10`: cap results per query.
- `--no-download-attachments`: save exposed attachment URLs but skip download.
- `--rerun-core`: rerun the v1 core pipeline after collection completes.
- `--sleep-seconds 0.5`: throttle API calls.
- `--raw-dir data/raw`: local USAspending/FPDS export directory used only as an award-linkage fallback when SAM Contract Awards API returns zero.

Environment:

- `SAM_API_KEY`: enables SAM.gov API calls.
- `HIGHERGOV_API_KEY`: enables HigherGov API calls when a HigherGov-backed collector is used.
- `SERPAPI_API_KEY`, `GOOGLE_CSE_API_KEY`, `GOOGLE_CSE_ID`: reserved for optional future public-search fallback; the current collector does not use them.

## Public Sources

The collector supports public SAM.gov acquisition sources:

- SAM.gov Get Opportunities Public API for Contract Opportunities notice metadata and exposed attachment links.
- SAM.gov Contract Awards API for award metadata where available.
- SAM.gov Entity Management API for public entity profile fields when account/API access permits.
- SAM.gov Exclusions API lookup when API access permits. No-result exclusion lookups are recorded only as negative evidence context.
- Local USAspending/FPDS raw exports as award-linkage fallback only when SAM Contract Awards API returns zero for a candidate already present in the local raw data.

The collector must not bypass authentication, CAPTCHA, robots, paywalls, or access controls. If an API response does not expose a notice, entity, or attachment, it writes manual fallback tasks with direct SAM search URLs for manual verification. API no-results and local raw fallbacks do not promote candidates or score concern evidence.

## Debug Known-Positive API Lookup

Use the debug command to inspect SAM endpoint/query behavior without changing candidate routing:

```bash
python3 workflows/debug_sam_api_lookup.py \
  --piid HSCG2317JPFP022 \
  --referenced-idv HSCG2317DPGC002 \
  --uei KE2XM24AMAG8 \
  --cage 6YRV5 \
  --entity "ALUTIIQ ADVANCED SECURITY SOLUTIONS, LLC" \
  --output-dir outputs/document_acquisition/debug_sam
```

The debug workflow writes:

```text
outputs/document_acquisition/debug_sam/
  attempted_endpoints.csv
  raw_responses/
  parsed_results.json
  debug_summary.md
```

`attempted_endpoints.csv` records the endpoint family, redacted URL, HTTP status, byte length, top-level keys, result count, API error message, and whether PIID, referenced IDV, or UEI/CAGE/entity matched. The raw responses keep the API payload for schema diagnosis, with the API key omitted from the endpoint CSV.

## API Separation

The autocollector keeps SAM domains separate:

- Opportunities searches target notices, solicitations, award notices, J&A/justification references, sources-sought/RFI records, and exposed attachments. They try solicitation number, title/keyword, referenced IDV, entity, PIID plus entity, and J&A/sole-source terms. A PIID is not assumed to equal a solicitation number.
- Contract Awards searches target award/order metadata. They try exact PIID, referenced IDV PIID, awardee UEI, awardee CAGE, awardee legal name, DHS department where supported, and free-text PIID/name fallback. They do not use the Opportunities API for award records.
- Entity searches prioritize exact UEI, then CAGE, then legal business name.
- Exclusions searches use UEI, CAGE, or legal name and are saved only as negative evidence context.

## What Gets Saved

Original public source files and metadata are saved under the core pipeline's watched document tree:

```text
data/public_documents/
  sam_notices/
  justifications/
  forecasts/
  state_entities/
  regulated_registries/
  other/
```

File names include rank, entity, PIID, and source type:

```text
001_ALUTIIQ_ADVANCED_SECURITY_SOLUTIONS_HSCG2317JPFP024_sam_notice.json
001_ALUTIIQ_ADVANCED_SECURITY_SOLUTIONS_HSCG2317JPFP024_sam_notice.txt
001_ALUTIIQ_ADVANCED_SECURITY_SOLUTIONS_HSCG2317JPFP024_ja.pdf
001_ALUTIIQ_ADVANCED_SECURITY_SOLUTIONS_HSCG2317JPFP024_ja.pdf.txt
001_ALUTIIQ_ADVANCED_SECURITY_SOLUTIONS_HSCG2317JPFP024_autocollect_notes.txt
```

Downloaded PDFs are preserved as originals. If PyMuPDF or pypdf is installed, the collector also writes a `.txt` sidecar. If extraction fails, the manifest records `pdf_downloaded_text_extraction_failed`; if no PDF library is available, it records `pdf_downloaded_text_extraction_skipped_no_library`.

## Manifests

The workflow writes:

```text
outputs/document_acquisition/autocollection_manifest.csv
outputs/document_acquisition/autocollection_failures.csv
outputs/document_acquisition/manual_fallback_tasks.md
outputs/document_acquisition/autocollection_summary.md
```

The manifest distinguishes:

- `direct`: exact candidate PIID appears in the source metadata.
- `related`: IDV, award-family, entity, or keyword context only.
- `planned`: dry-run query rows.

The result parser classifies matches more specifically in the manifest notes: `direct_exact_piid_match`, `direct_exact_referenced_idv_match`, `direct_exact_uei_match`, `direct_exact_cage_match`, `entity_name_match`, `related_award_family_context`, and `unrelated_name_match`.

Exact PIID match is direct evidence. Referenced IDV without candidate PIID, same entity plus same IDV but a different PIID, UEI/CAGE-only, and entity-name-only matches are related context only unless another source ties them to the exact candidate award. Related context should not be treated as direct contradiction evidence without corroboration.

When a SAM award response shows competed procurement context, such as full-and-open competition after exclusion of sources with multiple offers or competed 8(a) context, the award metadata is classified as `benign_procurement_context`, not no-bid concern evidence.

## Manual Fallback Groups

Fallback tasks are grouped as:

- exact PIID not found
- opportunity found but attachments not exposed
- award record found but no J&A/notice
- SAM award API zero but local raw award available
- SAM entity lookup failed
- state registry still needed
- regulated registry still needed

## Re-Ingestion

After collecting documents, rerun:

```bash
python3 workflows/run_core_procurement_integrity_pipeline.py \
  --raw-dir data/raw \
  --output-dir outputs/core_review \
  --min-amount 1000000 \
  --top-n 50
```

The core pipeline will ingest `data/public_documents/`, including text sidecars created by autocollection.
