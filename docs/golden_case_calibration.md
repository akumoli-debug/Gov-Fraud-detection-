# Golden-Case Calibration

The golden-case calibration is a product harness for the v1 core pipeline. It answers one narrow question: would the conservative public-source triage path catch an Ardent-style case if the relevant public documents and source-backed facts were loaded?

This is public-source procurement-integrity triage only. The fixture is synthetic and representative. It is not an allegation, adjudication, or finding.

## Command

```bash
python3 workflows/run_golden_case_calibration.py \
  --output-dir outputs/calibration
```

## Fixture

The default fixture is:

```text
tests/fixtures/ardent_style_case.json
```

It includes a synthetic DHS/ICE award over $20M with source-backed calibration facts such as a sole-source emergency letter contract, J&A prior-performance claims, public forecast/RFI contradictions, no loaded prior prime or FFATA subaward history, regulated-service registry gaps, SAM/state mismatch, CMRA/residential address context, and a letter-contract timeline issue.

Generic absence is included only as a negative control. Weak public footprint or a missing website should classify as `generic_absence` and should not independently support elevation.

## Outputs

```text
outputs/calibration/ardent_style_calibration_report.md
outputs/calibration/ardent_style_calibration_scorecard.csv
```

The report answers:

- whether the v1 core pipeline caught the synthetic Ardent-style case
- which signal classes fired
- which expected signal classes failed to fire
- which modules appear underpowered
- which missing fields block elevation
- what document/evidence ingestion is needed for real-world use

## Expected Standard

A known Ardent-style fixture should route at least to `agency_file_needed_not_publicly_confirmable` when it has partial contradiction support. It should route to `elevated_public_record_concern` when multiple official/public-record contradictions are present. It should route to `high_public_record_concern` only when the existing 80+ gate is satisfied with enough official/quasi-official sources and independent source-backed factors.

This harness does not loosen global thresholds and does not add a broad hunter. It replays one golden case through the same conservative route-normalization and signal-quality audit logic used by the v1 core pipeline.
