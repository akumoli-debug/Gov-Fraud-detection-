# Public-Only Procurement-Integrity Guardrails

This project lane uses completely public information only. Do not route candidates to FOIA, IPRA, non-public agency files, invoice requests, COR/QASP files, internal emails, proposals, source-selection files, or other controlled records as the next proof step.

## Public-Only Promotion Rule

A candidate can advance only when public records themselves create the review issue. Acceptable public records include:

- USAspending / FPDS / SAM.gov award and opportunity records.
- SAM.gov public attachments, including J&As, notices of intent, RFI/source-sought notices, forecasts, award notices, and posted contract documents.
- Public government forecasts, procurement notices, archive mirrors, and public aggregator pages that point back to official records.
- State corporate registries, state licensing/regulated-industry registries, property records, court records, GAO bid protest dockets, SAM exclusions, SBA/DSBS records, SEC filings, and official agency directories.
- Public watchdog, congressional, OIG, court, or enforcement documents when they are tied to the contract, vendor, representation, payment, capability, or procurement claim being evaluated.

## What No Longer Counts As A Next Step

- "Request FOIA."
- "Review agency file."
- "Need invoices."
- "Need COR acceptance/QASP."
- "Need internal payment approvals."
- "Need proposal/source-selection records."
- "Need non-public subcontract consent records."

Those may describe why fraud cannot be proven publicly, but they are not workflow next steps in this lane.

## Ardent-Style Pattern To Replicate

The Ardent example works because public records supplied the load-bearing facts:

- Public SAM.gov J&A text and signatures.
- USAspending award values and related awards.
- Public forecast/RFI timing that contradicted a public J&A claim.
- Public state registry and SAM entity-type mismatch.
- Public regulated-industry registry absence, tied to a claimed regulated service.
- Public federal-contracting history and FFATA/subaward absence, tied to a specific J&A claim.
- Public law/regulation/GAO precedent.
- Public directories identifying procurement officials and signature roles.

For future candidates, prefer companies where a SAM J&A, public notice, public forecast, state/regulated registry, or public award-family record can be cross-checked against another public source. Do not advance candidates that only have high-dollar/no-bid metadata or a high subaward ratio without a public contradiction or public regulated-capability problem.

## Near-Miss Memory

The reviewer must use the near-miss ledger as negative training. A candidate should be capped when it looks like a previously tested false positive unless a new public document supplies the missing contradiction.

Recurring caps:

- IDIQ ramps: guaranteed-minimum-to-site-task-order growth is normal unless public records contradict the stated scope, site, or labor category.
- One offer / no-bid / sole-source: competition metadata is context only unless the public justification claim is contradicted by another public record.
- Facility conditions: ODO/inspection findings are oversight leads only unless the contractor, date, facility, function, standard, and public SOW requirement align.
- Missing documents: API/document absence, no exposed subaward rows, paywalls, or stale PDFs do not create concern evidence.
- Capability suspicion: public incumbent history, parent/affiliate capability, company capability pages, or prior same-scope awards can be a benign explanation.
- Labor/court context: NLRB, OSHA, DOL, and subcontract disputes need a contract-specific public tie before promotion.

See `docs/public_only_reviewer_near_miss_lessons.md` for the current named candidate ledger and search shapes.

## Next-Batch Product Rule

Rank the next batch by public collision probability, not by anomaly heat. A strong next-batch candidate should already have at least two public anchors that can be made to collide:

- Public award scope plus public regulated registry, permit, license, or operator-of-record data.
- Public SOW/order/mod text plus official inspection, incident, enforcement, GAO, court, or corrective-action text naming the same site/function/date.
- Public sole-source/J&A/SSJ claim plus public forecast, incumbent, award-history, competitor, or capability record.
- Public property/facility/lease scope plus assessor, deed, zoning, occupancy, range, or environmental records.
- Public cybersecurity/system requirement plus public GAO, FedRAMP marketplace, ATO/RAM statement, or solicitation text.

If the second public anchor is only a news article, congressional question, missing attachment, thin website, or value-growth statistic, keep the candidate closed or in `public_gap_only`.

For cybersecurity/ATO/RAM candidates, use a same-system/same-requirement gate. A GAO protest weakness becomes an escalation source only when a public ICE, USCIS, or other DHS procurement document relies on the same system, authorization posture, security requirement, or satisfactory-performance claim. Different-agency evaluation weakness alone remains a document target, not fraud proof. Component award presence or a vendor's GAO-recounted statement that a system is used by another component is not enough by itself; require public deployment, PWS, SSJ, mod, authorization, or system-name text for promotion.
