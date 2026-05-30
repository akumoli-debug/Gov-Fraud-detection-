# Startup Routine and Living Memory

Before doing any work in this repository, load the maximum available context from disk. Start by reading this `AGENT.md` file completely, then read `MEMORY.md`. Then read the key guardrail, pipeline, review, ledger, and current-candidate files listed below before selecting candidates, running workflows, browsing, or making edits. Treat this as the project foundation, not as optional background.

If a `context/` directory exists in a future version of this workspace, read it next and use it together with `AGENT.md` and `MEMORY.md` to shape every task. `MEMORY.md` is the live memory system; `AGENT.md` is the longer handoff and project context.

When the user corrects a method, closes a candidate, reopens a lane, identifies a false-positive pattern, validates a workflow, or teaches a new preference, update the relevant section of `MEMORY.md` and, when the project context changes materially, update the relevant section of this file too. Do not just append stale notes at the bottom. Replace outdated status, promotion conditions, close conditions, and process guidance so these files always reflect the latest state.

Use the `MEMORY.md` sections for voice, process, people/entities, projects, output, and tools. Keep those sections current as the short operational memory; keep this file current as the fuller project handoff.

Before finalizing any material research or artifact update, re-check this file against the newest outputs and make sure the next agent can continue without reconstructing the chat history.

# Agent Context: Public-Only DHS/ICE Procurement Integrity Review

This workspace is focused on public-only DHS/ICE contractor triage. The mission is to identify contractor candidates where public records themselves create a procurement-integrity contradiction, official concern, or regulated-capability issue worth escalation. This is deliberately not "fraud by vibes." A candidate should advance only when the public record supplies the contradiction, public claim collision, official concern tied to the contractor/function, or regulated-capability mismatch.

## Core Operating Rule

Use public records only. Do not use or recommend FOIA/IPRA, non-public agency files, proposals/source-selection records that are not public, invoices, COR/QASP/internal files, or reporter-confirmed but non-public sourcing as the next proof step. The desired proof pattern is:

1. A public award, solicitation, SOW/PWS, J&A/SSJ/LSJ, forecast, registry, license, official inspection, official directory, or official public decision makes a claim or imposes a requirement.
2. A separate public record contradicts that claim, requirement, status, capability, date, function, facility, system, scope, or representation.
3. The two public records can be tied to the same award, contractor, facility, system, time period, function, labor category, or regulated activity.

The best prior model is the "Ardent-style" pattern: a public procurement record makes a concrete claim or relies on a concrete representation, and another public source directly conflicts with it. The goal is referral-grade inconsistency, not criminal allegation.

## Ruled-Out Candidate Gate

Before selecting, searching, or rerunning any candidate, check these files for prior dispositions:

- `outputs/public_only_closed_false_positive_ledger_2026-05-27.csv`
- `outputs/public_only_next_batch_candidate_review_2026-05-27.csv`
- `outputs/public_only_next_batch_candidate_review_2026-05-27.md`
- `outputs/public_only_chat_context_summary_2026-05-27.md`
- `docs/public_only_reviewer_near_miss_lessons.md`
- `MEMORY.md`

Do not rerun or reselect any candidate whose status starts with `closed_`, `closed`, `benign_`, `excluded_`, `public_gap_only`, `agency_file_needed_not_publicly_confirmable`, or `parked_` unless the exact public reopen trigger recorded for that candidate is already present in the repo or has been newly found in a public source. High score, large value, one-offer/no-bid status, topical interest, missing attachments, or a broad desire for "another look" is not enough to override a prior close.

When a scored output surfaces a ruled-out candidate again, skip it and preserve the prior disposition. If a candidate appears under a variant name, parent/child PIID, subcontract relationship, DBA, affiliate, or composite award ID, normalize it against the ledger before treating it as new. Reopen only by writing down the specific new public record that satisfies the recorded trigger, then update the ledger, review CSV/MD, `MEMORY.md`, and this file if the status materially changes.

Treat parked candidates the same way unless their public reopen trigger is met. For example, Amivero is now closed exact-trigger-only and should not be rerun unless a public task-order package, team/subcontract record, NAICS rationale, similarly situated entity record, or payment/cost record appears; do not keep rerunning general web or score-output searches for it.

## Mandatory Candidate Lifecycle

Do not end a run by merely reporting that the queue is unchanged. Every reviewed candidate must leave behind a structured disposition in the relevant outputs.

Allowed dispositions:

- `promote` / `elevate`: public records themselves create a procurement-integrity contradiction, official concern tied to the contractor/function, or regulated-capability problem.
- `park`: a concrete public reopen trigger exists and the remaining proof can plausibly be found in public records. Parked candidates must not be rerun in general searches unless that exact trigger appears.
- `close_false_positive`: public records explain the lane, the proof would require non-public material, the candidate lacks a public contractor/function bridge, the theory repeats a capped weak pattern, or no concrete public reopen trigger exists.
- `reserve`: a lower-priority lane with a specific public bridge to seek. Reserve is not a place to store weak suspicion indefinitely.

No Forever Parking rule:

- A candidate may be parked only once the exact public reopen trigger is written down.
- Do not repeatedly re-check a parked candidate unless that exact trigger is already present in the repo or newly found in a public source.
- After the named public source families have been checked once and no trigger appears, convert the candidate to `closed_public_gap_exact_trigger_only` or equivalent false-positive/closed status. Keep the reopen trigger, but remove the candidate from active work.
- Parked means "reference only until trigger appears," not "continue spending cycles."

Reserve cap:

- A reserve candidate must have an exact public bridge to seek, such as a named public SOW/facility list/mod narrative/license/registry/teaming/payment record.
- If no exact public bridge exists, close or backlog it as a false positive/public-gap lane; do not carry it as reserve.
- Reserve candidates may not outrank a fresh next-batch candidate with a clearer public claim-versus-record path.

For every candidate reviewed, answer both questions:

1. What further public information would prove or elevate the lane?
2. If that information is unavailable publicly, the public record aligns, or the lead is only a capped weak pattern, why is it a false positive and what exact public reopen trigger would be required?

If proof would require FOIA, non-public agency files, invoices, source-selection records, internal COR/QASP files, unnamed agency confirmation, or other private material, close the candidate as a public-only false positive. Save why it was false positive in the closed ledger, review CSV/MD, and candidate pull memo. Do not keep a candidate active just because it might be provable privately.

Minimum disposition fields:

- Candidate name and award/subaward identifiers.
- Public records tested.
- Fraud/risk categories checked from the Comprehensive Public-Only Coverage Matrix below.
- Public contradiction or official concern found, if any.
- Missing public proof, phrased as exact public records needed.
- False-positive rationale if closed.
- Final status.
- Exact reopen trigger.
- Artifacts updated.

## Comprehensive Public-Only Coverage Matrix

Analyze every candidate across all public-record-checkable procurement-fraud and integrity-risk categories below. This does not mean allege fraud. It means each category should be marked `checked_no_public_issue`, `not_applicable`, `public_gap_exact_trigger_only`, `closed_false_positive`, `reserve_exact_bridge`, or `elevated_public_contradiction`.

Do not stop after the first interesting theory. A candidate pull memo or batch-review row should make clear which categories were actually checked and which public record would be needed to advance any unresolved category.

Coverage categories:

1. **Competition / J&A / urgency integrity**: public J&A/SSJ/LSJ, sole-source, urgency, bridge, limited-source, or brand-name claims versus public forecast, RFI, solicitation, incumbent, amendment, offer-count, or market-capability records.
2. **False statement or misrepresentation in procurement records**: SAM reps/certs, legal entity type, address, registration, size/status, experience, incumbent, unique capability, or certification claim versus public SAM/SBA/state/court/exclusion/corporate records.
3. **Socioeconomic eligibility and set-aside integrity**: 8(a), ANC, HUBZone, SDVOSB/VOSB, WOSB/EDWOSB, small-business size, similarly situated entity, mentor-protege, joint venture, or affiliation claims versus SBA/SAM/FPDS/GSA/state/corporate/public ownership records.
4. **Pass-through, limitation-on-subcontracting, and self-performance**: public set-aside/order terms, FAR 52.219-14, team/subcontract/no-subcontract-reliance statements, FFATA/subaward records, GSA eLibrary size status, and public payment/workshare records.
5. **Subcontracting-plan / FFATA / undisclosed subcontractor integrity**: subcontracting-plan requirement, reported or absent FFATA subawards, public team members, affiliate/entity relationships, and public subcontract descriptions. Absence of subawards alone is not enough.
6. **Collusion, bid-rigging, affiliate, or sham-competition indicators**: same addresses/officers/registered agents, related bidders, repeated one-offer patterns, public protest/court/agency findings, or official antitrust/debarment records. Do not elevate without a public procurement representation or official record tying the concern to the award.
7. **Conflict of interest, OCI, revolving-door, or approval/signature integrity**: public official directories, signatures, competition advocate roles, procurement chain independence, public employment/corporate roles, protest/GAO/court findings, or public OCI mitigation records.
8. **Pricing, defective-pricing, overcharge, or price-reasonableness issues**: public unit prices, catalog/GSA schedule prices, public price lists, award/mod pricing, duplicate CLINs, public IG/settlement findings, or public market-price records. If proof requires invoices, timesheets, or non-public cost data, close as public-only gap.
9. **Duplicate payment, overlapping scope, ratification, unauthorized commitment, or double-billing risk**: public overlapping awards, ratifications, letter contracts, modification timelines, performance periods, same-scope orders, or public payment records.
10. **Product substitution, counterfeit, supply-chain, TAA/BAA, FDA/EUA, or letter-of-supply issues**: public SOW/brand-name/authorized-reseller/product requirement versus FDA, EUA, manufacturer, reseller, import, GSA, or public supplier/subaward records.
11. **Regulated capability, license, permit, registry, or professional qualification**: medical, pharmacy/PBM, waste transport/disposal, security guard, transportation, aviation, environmental, construction, facility, telecom, data/cloud, or other regulated work versus official registry/license/permit records.
12. **Cybersecurity, privacy, cloud, FedRAMP, ATO/RAM, PIA/PTA, and controlled-data claims**: public PWS/security requirements, FedRAMP/ATO/RAM/PIA/PTA claims, public marketplace listings, GAO decisions, agency privacy records, or product/security documentation.
13. **Performance, stop-work, cure, corrective action, default, or inspection bridge**: public mod text, stop-work/cure/show-cause, ODO/IHSC/IG/GAO/state inspection, facility report, or public corrective-action record tied to the same contractor, SOW function, period, and facility.
14. **Labor, wage, staffing, SCA/DBA, OSHA, NLRB, or qualification issues**: public wage determinations, labor-category requirements, staffing certifications, OSHA/NLRB/DOL/court records, and public SOW ties. Labor records alone are not enough unless tied to procurement representation/SOW/action.
15. **Facility, property, lease, occupancy, zoning, safety, or site-control issues**: public lease/SSJ/SOW/facility claim versus assessor, deed, certificate of occupancy, zoning, business-license, fire/safety/code, or site-control records.
16. **Sanctions, exclusions, responsibility, criminal/civil settlement, or debarment**: SAM exclusions, state exclusions, HHS-OIG/GSA/agency debarment, public court/settlement records, or responsibility determinations. Do not infer from unrelated litigation without a same-award/SOW bridge.
17. **Grant/cooperative/agreement or non-procurement funding mismatch**: if a candidate touches non-contract awards, check public assistance/grant/direct-payment records for duplicate or conflicting funding, but keep the main lane contract-focused unless public records tie them together.
18. **Public reporting / transparency defects that become material**: SAM posting omissions, missing attachments, blank fields, or inconsistent descriptions matter only when they contradict a public requirement, claim, approval, timeline, or statutory/regulatory obligation. Missing documents alone are capped.

Categories that often cannot be proven publicly include invoice fraud, timesheet fraud, kickbacks, bribery, undisclosed private communications, internal evaluation manipulation, non-public source-selection errors, and actual delivery/acceptance disputes. If those are the only remaining paths, close the lane as public-only false positive/public gap and preserve any exact public reopen trigger.

## Batch Exhaustion Rule

When all active/elevated/parked candidates in the current queue have been resolved, do not stop and do not keep looping on those same exhausted names. Generate the next batch and run the same public-only lifecycle again.

Treat "no stronger successor found" as incomplete unless the agent has actually generated or refreshed the next batch from repository sources. Use existing scored outputs and workflows before manually inventing names:

- `outputs/prime_awards_scored.csv`
- `outputs/subaward_relationships_scored.csv`
- `outputs/subaward_candidates_for_public_corroboration.csv`
- `outputs/prime_candidates_for_public_corroboration.csv`
- `outputs/public_only_next_highergov_candidate_list.csv`
- `outputs/next_candidates_after_torrance.md`
- `outputs/live_full_methodology_hardened/`
- `outputs/reviewer_full_methodology_hardened_1m/`
- `workflows/run_core_procurement_integrity_pipeline.py`
- any existing candidate-generation scripts under `workflows/` or `scripts/`

Required exhausted-queue artifact:

- When the queue is exhausted, create or update dated next-batch artifacts: `outputs/public_only_next_batch_candidate_review_YYYY-MM-DD.md` and `outputs/public_only_next_batch_candidate_review_YYYY-MM-DD.csv`.
- The dated artifact must include at least five fresh candidates that survived the ruled-out gate, or an explicit audited statement that no qualifying candidates were found after scanning the named source files/workflows.
- Each candidate row/section must include public information needed to prove/elevate, false-positive risk, final disposition for this pass, and exact reopen trigger if not active.

Zero-fresh-candidate rule:

- `generated=0` is not a successful continuation result after checking only the current batch, existing next-batch file, or already-ruled-out exact-trigger lanes.
- If fewer than five fresh candidates survive the ruled-out gate, expand the search to the next tranche of source data before stopping. Use broader scored files, subaward relationships, prime candidates, master candidates, HigherGov/SAM/USAspending-derived artifacts, and candidate-generation workflows.
- HigherGov API must be included in candidate generation and candidate review when a PIID, parent IDV, UEI, CAGE, solicitation identifier, or awardee name is available. Do not rely only on existing stale HigherGov artifacts or public web pages if the API can be queried.
- A true `generated=0` result is allowed only with an audited no-candidate statement that names every source file/workflow checked, approximate row counts or candidate counts scanned, filters applied, and the reason no candidate survived.
- Do not write "only one unruled-out candidate remained in the checked batch sources" as a completed run unless the agent also expanded beyond those exhausted batch sources.
- If a source file is too large to scan exhaustively in one run, scan the next bounded tranche and produce the best five survivors from that tranche, then record the cursor/filter for the next run.

Cursor-advance rule:

- A bounded-tranche `generated=0` audit must record the exact source-file cursor(s) where the scan stopped.
- The next continuation run must resume after the recorded cursor(s). It must not restart at the top of the same file or re-scan the same exhausted tranche unless the user explicitly asks for a re-audit.
- Current continuation cursors as of 2026-05-30:
  - `outputs/prime_awards_scored.csv`: resume after `BLUEHAWK LLC / 70CDCR26FR0000019 / CONT_AWD_70CDCR26FR0000019_7012_70CDCR26D00000013_7012`.
  - `outputs/subaward_relationships_scored.csv`: resume after `PBCI-PKS JV LLC -> ATLANTIC PACIFIC STANDARD LLC / 70CMSW25C00000020` under the stable review sort `priority_score desc`, `prime_award_piid`, `subawardee_name`; the next fresh survivor after that cursor is `PERSPECTA ENTERPRISE SOLUTIONS LLC -> SIMPLE TECHNOLOGY SOLUTIONS INC. / 70CTD021FR0000204`.
  - `outputs/subaward_candidates_for_public_corroboration.csv`: current-file ICE rows are exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`; resume only if file regeneration creates new ICE rows beyond that point.
  - `outputs/master_candidates.csv`: current-file ICE residual normalization is exhausted after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- If a cursor cannot be found due to file regeneration, resume from the next deterministic sort/filter position and document the fallback.

The next-batch loop is:

1. Load the ruled-out ledger and normalize names, UEIs, PIIDs, parent/child IDs, DBAs, affiliates, and prime/sub relationships.
2. Exclude closed, parked-without-trigger, benign, public-gap-only, agency-file-needed, and not-cold candidates.
3. Select candidates where public records could plausibly create a claim-versus-record contradiction or official/function bridge.
4. Review each selected candidate under the Mandatory Candidate Lifecycle.
5. Save the result: promoted/elevated, parked with exact trigger, reserve with exact public bridge, or closed false positive with rationale.
6. If the batch closes out with no live candidates, repeat with the next scored tranche instead of reporting that the old queue is unchanged.

## Per-Run Success Criteria

Every automation or agent run must report measurable throughput using these fields:

- `reviewed`: number of candidates actually reviewed against public records.
- `closed`: number closed as false positives/public gaps, with rationale saved.
- `elevated`: number promoted/elevated because public records created a contradiction, official/function bridge, or regulated-capability issue.
- `generated`: number of fresh next-batch candidates generated after applying the ruled-out gate.
- `validated`: CSV/JSON parse checks, secret/signature scan, and tests if code changed.

For a pure bounded-tranche audit, `reviewed=0`, `closed=0`, and `elevated=0` are acceptable only if `generated=0` includes the audited no-candidate statement and cursor advancement. A run that only says "unchanged" without reviewed/closed/elevated/generated/validated counts is incomplete.

## Current Active Lane

There is currently **no active contradiction-grade public-only lane**.

2026-05-28 closure update:

- **Corrections Consulting Services LLC / PREA Auditors of America LLC / `70CDCR25FR0000093`** is now `closed_public_gap_exact_trigger_only`.
- Public source families checked in-repo and live-public review: HigherGov, GovTribe, FederalCompass, GCB/USAspending mirror text, and the local transaction extract.
- Result: public records confirm only a zero-dollar `P00001` stop-work sentence dated `2025-09-29`, a later zero-dollar `P00002` date-extension action dated `2025-12-16`, and unresolved aggregator chronology. No public FPDS/CAR narrative, facility list, SOW, or second official record ties the order to a same-facility/same-function official concern.
- Reopen only if a public FPDS/CAR or USAspending transaction narrative resolves the stop-work chronology in a contradictory way, or a public fuller mod narrative or facility/SOW list creates a same-order contradiction or official same-function bridge.
- 2026-05-28 seventh refresh update:
- `Palantir Technologies / 70CTD019C00000001`, `General Dynamics Information Technology / 70CMSD24FR0000050`, `RELX / 70CDCR23P00000003`, `Bowhead Communication Services / 70CMSD18C00000003`, and `LexisNexis Special Services / 70CMSD23C00000004` all closed on a fresh-batch pass.
- Result: none produced an Ardent-style public contradiction. Palantir's public sole-source FALCON continuity award aligned with a public presolicitation planning later competition and RAVEn transfers; GDIT exposed only a public stop-work note without a public reason or same-order contradiction; RELX exposed only an ordinary detention-law-library purchase order; Bowhead exposed prior ICE and DoD vendor history that weakened thin-footprint and exact-services-gap theories; and LexisNexis Special Services exposed public 2018 and 2023 same-service continuity.
- There is still no active contradiction-grade lane after this refresh.

## What Has Not Been Working

The following patterns keep producing false positives and should be capped unless a public record adds an Ardent-style claim-versus-record contradiction:

- High dollar value, rapid growth, or high subaward ratio by itself.
- One-offer, no-bid, sole-source, ANC, 8(a), bridge, urgency, or fair-opportunity metadata by itself.
- Missing SAM attachments, thin websites, paywalls, absent subaward rows, or no public SOW by itself.
- Public scrutiny or press attention without a same-award public procurement representation.
- ODO/IHSC/detention deficiencies without a public SOW/order/mod tying the contractor to the deficient function, date, and facility.
- Capability suspicion when there is public incumbent, parent, affiliate, IDIQ, or predecessor history that plausibly explains capability.
- Labor, OSHA, NLRB, court, licensing, or local enforcement context that is not tied to a procurement representation, SOW responsibility, mod, corrective action, or regulated task.
- GAO protest losses or evaluation weaknesses unless a public record in the same system, same requirement, or same agency reliance path creates a contradiction.
- NAICS/PSC oddities alone, especially on IDIQ or GWAC orders where parent-vehicle or domain coding may explain the mismatch.
- "Subcontracting plan not required" as a contradiction. Subcontracting-plan rules and limitation-on-subcontracting rules are distinct.

The common failure mode has been finding an interesting public concern but not the public bridge tying it to the contractor's specific SOW/function. Close those lanes cleanly and preserve the reopen trigger.

## What Has Been Working

The useful search shapes are narrow and record-driven:

- J&A/SSJ/LSJ/notice claim versus award history, incumbent record, forecast, RFI, amendment timeline, or source relied upon.
- SOW/PWS labor category or performance requirement versus official inspection findings naming the same function and period.
- Regulated scope versus official license, permit, registry, enforcement, or certification records for the same entity or named performer.
- Entity representation versus SAM, SBA, state registry, court, exclusion, or official directory records.
- Bridge/urgency/continuity claim versus public forecast, recompete, RFI, solicitation, amendment, or incumbent timeline.
- Subcontract/workshare/self-performance statement versus FFATA, SBA, teaming, affiliate, public subcontract, or public payment/cost record.
- Facility/property claim versus assessor, deed, certificate of occupancy, zoning, business license, safety/code, or official facility records.
- Mod/stop-work/cure/corrective-action text versus the public performance or official-oversight record.

The best candidates now are those where most of the bridge already exists publicly and the remaining proof step is another public document, not a non-public agency file.

2026-05-28 eighth refresh update:

- `West Publishing / 70CDCR18P00000017`, `Dev Technology Group / 70CTD022C00000002`, `Dell Federal Systems / 70CTD021FC0000031`, `Motorola Solutions / 70CMSW21FR0000117`, and `CACI / 70CMSW21FR0000115` all closed on a fresh ICE-prime pass.
- Result: none produced an Ardent-style public contradiction. West's LSJ/LPR/privacy record aligned around ordinary continuity access to a commercial LPR dataset without a contemporaneous public market-capability contradiction; Dev exposed only benign same-domain DHS application-development history without a public J&A/SOW claim to contradict; Dell exposed only an ordinary data-center-products/OEM BPA call without a public brand-name or source-of-supply conflict; Motorola exposed only ordinary public-safety communications capability history; and CACI exposed only ordinary tactical-communications vehicle and capability history.
- There is still no active contradiction-grade lane after this refresh.
- 2026-05-28 ninth refresh exhaustion audit:
- The required ruled-out, scored, corroboration, HigherGov-ready, next-candidate, and core-review source files were rescanned after the eighth refresh.
- Result: no additional qualifying fresh candidates survived the ruled-out gate. The remaining pool is exhausted into exact-trigger-only closures, not-cold/public-scrutiny exclusions, or metadata-only rows that still require a missing public J&A/SSJ/LSJ/SOW/mod/facility packet before an Ardent-style contradiction can be tested.
- Treat the queue as exhausted until a new public trigger appears for a closed exact-trigger-only lane such as Corrections, Amivero, GDIT, Amergis, or InGenesis.
- 2026-05-28 tenth refresh ruled-out recheck:
- The ruled-out ledger, both dated batch-review files, HigherGov-ready list, scored prime/subaward outputs, public corroboration worklist, core-review queue, and workflow `workflows/run_core_procurement_integrity_pipeline.py` were rechecked after the ninth refresh.
- Result: still no qualifying fresh candidate survived the ruled-out gate. The only apparent ICE survivors are capped not-cold detention/operator or transport lanes (`Family Endeavors`, `CoreCivic`, `CSI Aviation`) or metadata-only product/integrator rows (`Cellebrite`, `Amentum`) that still lack a public J&A/SSJ/LSJ, forecast, order-level SOW/PWS, mod narrative, facility/site list, or regulated-performer record.
- Treat the queue as exhausted until one of those exact public bridge documents appears for a closed exact-trigger-only lane; do not repopulate the queue from score-only survivors.
- 2026-05-28 twelfth continuation sweep:
- A current public-web recheck over Corrections, Amivero, GDIT, Amergis, and InGenesis still found no public reopen trigger.
- New public observations were non-decisive only: HigherGov still shows Corrections stop-work plus end-date extension context without a public reason or facility/SOW bridge; Amivero still shows the same OASIS+ SB order and Guidehouse subaward without an order-level RFQ/SOW/team/payment packet; and GDIT now has public subcontract breadcrumbs visible through GovTribe vendor pages, but still no public stop-work reason or order-level team/self-performance representation that would create a contradiction.
- A ruled-out source-file audit also confirmed that the only unruled-out ICE PIID left in the checked batch sources was `Talton Communications Inc. / 70CDCR22C00000002`, already `not_cold`, so it does not qualify as a fresh public-only lane.
- There is still no active contradiction-grade lane after this sweep.
- 2026-05-29 bounded-tranche continuation audit:
- The next bounded tranche beyond the exhausted dated queue was scanned in local source files, not just the prior batch outputs.
- Result: no fresh qualifying candidate survived. The scan covered the first `120` unruled-out ICE prime rows in `outputs/prime_awards_scored.csv` through `SPARTAN CHEMICAL COMPANY, INC. / 70CDCR18FR0000111`, the first `50` unruled-out ICE relationship rows in `outputs/subaward_candidates_for_public_corroboration.csv` through `ATLANTIC DIVING SUPPLY, INC. -> KIWI BREACHING PRODUCTS LLC / 70CMSW22P00000050`, plus `outputs/public_only_next_highergov_candidate_list.csv`, `outputs/public_corroboration_worklist.csv`, `outputs/prime_candidates_for_public_corroboration.csv`, and `outputs/master_candidates.csv`.
- The bounded tranche again collapsed into capped categories: commodity or facility-supply buys, not-cold detention or transport lanes, medical-service rows without a current site or labor-category bridge, metadata-only services rows without a named public claim packet, and raw subaward rows with no public order-level representation to contradict.
- Treat the queue as still exhausted. Resume only if a new public bridge document appears for an exact-trigger-only lane or when the next tranche after those scan cursors contains a row with an already-identifiable public J&A/SSJ/LSJ, forecast, SOW/PWS, mod narrative, facility/site list, or regulated-performer record.
- 2026-05-29 broader-source continuation closeout:
- After the second bounded tranche advanced the source-file cursors to `QUALITY WALLS AND WINDOWS LLC` and `ROLLS-ROYCE CORPORATION -> PARKER-HANNIFIN CORPORATION`, the continuation expanded into `outputs/public_corroboration_worklist.csv`, `outputs/master_candidates.csv`, and the saved corroboration packets instead of stopping at `generated=0`.
- Five fresh ICE relationship rows were reviewed and closed: `DELOITTE CONSULTING LLP -> GOOGLE LLC / 70CMSD25FR0000022`, `DELOITTE CONSULTING LLP -> TECHOP SOLUTIONS INTERNATIONAL, INC. / 70CDCR24FR0000002`, `DELOITTE CONSULTING LLP -> GUIDEPOST SOLUTIONS LLC / 70CDCR24FR0000002`, `SALIENT CRGT, INC. -> DEV TECHNOLOGY GROUP INC / 70CTD023FR0000133`, and `THE MITRE CORPORATION -> SOFT TECH CONSULTING, INC. / 70CMSD20FR0000060`.
- Result: each lane reduced to local subaward rows, denominator/data-quality warnings, and identity or unrelated-award presence. No public ICE order-level J&A/SSJ/LSJ, SOW/PWS, mod narrative, team chart, self-performance statement, pricing record, regulated-capability record, or same-order official concern created an Ardent-style contradiction.
- Treat relationship-only denominator clusters like Deloitte/Salient/MITRE as closed public-gap false positives unless a public same-order claim packet appears. Do not keep them active on FFATA/workshare ratios alone.
- 2026-05-29 broader-source continuation correction:
- A same-day audited `generated=0` row in the dated batch artifact was superseded because `outputs/master_candidates.csv`, `outputs/public_corroboration_worklist.csv`, and the saved public corroboration memo corpus still contained five unclosed fresh ICE rows with no ledger entry.
- Those five rows were `PERATON INC. -> INTEGRATED BIOMETRICS, LLC / 70CMSD20P00000070`, `BATTELLE MEMORIAL INSTITUTE -> L3HARRIS TECHNOLOGIES, INC. / 70CMSD23P00000006`, `SOLUTIONS & MANAGEMENTS SERVICES LLC -> MCGRATH RENTCORP / 70CMSW25C00000003`, `BLUESTONE ANALYTICS LLC -> SECURITY ONION SOLUTIONS, LLC / 70CMSD23FR0000232`, and `TFC CONSULTING INC. -> GRANT THORNTON LLP / 70CMSW21FR0000035`.
- Result: public records showed ordinary biometric-device hardware, armored-vehicle equipment and parts, modular-training-facility construction, cyber-support/server supply, and customer-service support continuity. No public same-order J&A/SSJ/LSJ, SOW/PWS, team chart, self-performance statement, site-control packet, pricing contradiction, or corrective-action document created an Ardent-style contradiction.
- Treat these lanes as closed benign goods/construction/support lanes unless a public same-order claim packet appears. No prime or relationship cursor advanced in this correction pass because the work came from broader corroboration sources rather than a new bounded source-file tranche.
- 2026-05-29 residual same-order relationship closeout:
- A same-day broader-source residual pass then closed five more fresh ICE relationship rows under already-tested prime orders: `DELOITTE CONSULTING LLP -> UNIVERSAL STRATEGIC ADVISORS LLC / 70CDCR24FR0000002`, `DELOITTE CONSULTING LLP -> CALNET INC / 70CDCR24FR0000002`, `DELOITTE CONSULTING LLP -> BOW WAVE LLC / 70CDCR24FR0000002`, `SALIENT CRGT, INC. -> BLOOM TECHNOLOGY GROUP LLC / 70CTD023FR0000133`, and `SALIENT CRGT, INC. -> METAPHASE CONSULTING LLC / 70CTD023FR0000133`.
- 2026-05-29 exact-trigger continuation update:
- A direct HigherGov API retry with the configured local key was attempted against `70CDCR25FR0000093`, but the environment returned a DNS resolution failure. The run therefore fell back to saved redacted HigherGov JSON plus current public HigherGov, GovTribe, GSA eLibrary, and GAO records and recorded the API failure explicitly rather than silently skipping HigherGov.
- Result: no public reopen trigger appeared for `Corrections`, `Amivero`, or `GDIT`.
- New public nuance: GAO docket `B-422389.2` for solicitation `70CDCR24R00000003` now publicly names the solicitation-level medical-staffing facility set as `El Paso`, `Houston`, `Montgomery`, `Port Isabel`, and `Taylor`.
- Disposition effect: this new GAO record narrows the public search space for `Amergis` (`70CDCR24FR0000021`; `70CDCR24FR0000061`) and `InGenesis` (`70CDCR24FR0000032`), but it does not reopen either lane because it still does not allocate those specific orders to a specific facility or tie a named order to a same-site/same-function oversight or licensing contradiction.
- Queue state remains exhausted. Resume only when a public exact-trigger document appears for `Corrections`, `Amivero`, `GDIT`, `Amergis`, or `InGenesis`, or when regenerated source files create fresh ICE rows beyond the exhausted cursors.
- 2026-05-29 exact-trigger public-page refresh:
- The local `.env` still contains the HigherGov key, but live HigherGov contract probes for `70CDCR25FR0000093`, `70CMSD25FR0000140`, and `70CMSD24FR0000050` all failed again with DNS resolution (`curl` code `6`), so HigherGov absence still cannot be used as evidence in this environment.
- The fallback recheck used public HigherGov contract pages for Corrections, Amivero, and GDIT; GovTribe's Amivero mod page; GCB's Corrections award page; GAO decision `B-422389.2`; and FederalCompass/GovTribe order-history pages for `70CDCR24FR0000021`, `70CDCR24FR0000061`, and `70CDCR24FR0000032`.
- Result: no public reopen trigger appeared. Corrections still exposes only stop-work plus end-date-extension snippets; Amivero still exposes only the zero-dollar COR-change modification plus the already-known Guidehouse workshare context; GDIT still exposes only a stop-work flag without a public reason; and Amergis/InGenesis still expose only solicitation-level Texas facility scope rather than order-specific facility allocation, labor-category text, or a mod narrative.
- Queue state remains exhausted. Resume only when a public exact-trigger document appears for `Corrections`, `Amivero`, `GDIT`, `Amergis`, or `InGenesis`, or when regenerated source files create fresh ICE rows beyond the exhausted cursors.
- Result: these residual rows failed for the same reason as the earlier Deloitte and Salient relationship cluster. The repo still exposed only local subaward rows, denominator/data-quality warnings, entity-presence corroboration, and one weak officer-reuse signal, not any public same-order J&A/SSJ/LSJ, SOW/PWS, mod narrative, team chart, self-performance statement, OCI record, pricing record, regulated-capability record, or official concern that could create an Ardent-style contradiction.
- 2026-05-29 audited exhausted-state continuation:
- The later same-day correction proved `outputs/prime_awards_scored.csv` was not exhausted after `TOWN OF ISLIP / 70CDCR21P00000029`; the next bounded tranche after that cursor contained five fresh ICE prime rows.
- `outputs/subaward_candidates_for_public_corroboration.csv` remains exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`.
- `outputs/master_candidates.csv` now has `0` ICE residual rows after `THE MITRE CORPORATION -> INTEGRATED JUSTICE INFORMATION SYSTEMS INSTITUTE INC. / 70CMSW19FR0000086 / relationship-1f35cfa467ab`.
- The remaining `18` ICE-tagged rows in `outputs/public_corroboration_worklist.csv` are already-normalized repeats, and the remaining `5` ICE rows in `outputs/public_only_next_highergov_candidate_list.csv` are already closed exact-trigger-only or not-cold lanes.
- Treat the queue as exhausted again. Resume only if a public bridge document appears for `Corrections`, `Amivero`, `GDIT`, `Amergis`, or `InGenesis`, or if a regenerated source file creates fresh ICE rows beyond those exhausted cursors.
- Treat residual same-order relationship rows under Deloitte `70CDCR24FR0000002` and Salient `70CTD023FR0000133` as closed public-gap false positives unless a public same-order claim packet appears.
- 2026-05-29 audited no-fresh-candidate continuation:
- The continuation advanced another bounded tranche instead of rechecking exhausted lanes. The next `120` ICE prime rows in `outputs/prime_awards_scored.csv` ran from immediately after `QUALITY WALLS AND WINDOWS LLC / 70CDCR18P00000121` through `MUZICOM INC / 70CDCR19FR0000068`.
- The prior subaward cursor no longer matched the regenerated `outputs/subaward_candidates_for_public_corroboration.csv` exactly, so the documented fallback was to resume after the last current-file occurrence of old cursor PIID `70Z03821FW0000071`. The next `50` relationship rows then ran through `CH2M HILL - CDM PA-TAC RECOVERY SERVICES -> K-RISE ENTERPRISES INC / 70FBR924F00000163`.
- Result: the prime tranche again collapsed into commodity, hygiene, footwear, lease, courier, paper, and ordinary detention-operator/incumbent rows with no already-identifiable public J&A/SSJ/LSJ, forecast, order-level SOW/PWS, mod narrative, facility/site list, or regulated-performer record. The relationship tranche contained `0` ICE rows and reduced to non-ICE supplier-chain or denominator-warning lanes.
- Broader ruled-out audit result: `outputs/prime_candidates_for_public_corroboration.csv`, `outputs/master_candidates.csv`, `outputs/public_corroboration_worklist.csv`, and `outputs/public_only_next_highergov_candidate_list.csv` currently expose `0` surviving ICE rows after PIID normalization against the closed ledger.
- Treat the queue as still exhausted. Resume only if a new public bridge document appears for an exact-trigger-only lane or after the new source-file cursors above.
- 2026-05-29 follow-on bounded-tranche continuation audit:
- The continuation then advanced another bounded tranche instead of rechecking `MUZICOM` and `K-RISE`. The next `120` ICE prime rows in `outputs/prime_awards_scored.csv` ran through `ASSET PROTECTION & SECURITY SERVICES, L.P. / 70CDCR20FR0000004`, while the next `50` rows in `outputs/subaward_candidates_for_public_corroboration.csv` ran through `SCIENCE APPLICATIONS INTERNATIONAL CORPORATION -> ACQUIRED DATA SOLUTIONS, INC. / 70T05025F7500N001`.
- Result: the prime tranche exposed `60` score-true ICE rows, but they again collapsed into capped categories rather than fresh public-only leads. Examples included commodity, parking, training, translation, county-lookup, and hygiene microbuys (`WOLCOTT GUNS`, `ABM`, `PACER`, `COUNTY OF SANTA CLARA`, `COUNTY OF SACRAMENTO`), ordinary detention/operator or transport incumbents (`THE GEO GROUP`, `MVM`, `AKIMA`, `G4S`, `SPECTRUM`), and already-closed or exact-trigger-only families resurfacing under different PIIDs (`TRIDANT`, `AHTNA`, `ASSET PROTECTION`).
- The relationship tranche reduced to non-ICE DHS warnings, already-closed repeats like `DIGITAL CONSULTANTS -> AVI SYSTEMS`, and exact-trigger-only `AMIVERO -> GUIDEHOUSE` resurfacing. No row supplied an already-identifiable public J&A/SSJ/LSJ, forecast, order-level SOW/PWS, mod narrative, facility/site list, or regulated-performer record.
- Treat the queue as still exhausted. Resume only if a new public bridge document appears for an exact-trigger-only lane or when the next tranche after those new cursors contains a row with an already-identifiable public claim packet.
- 2026-05-29 further bounded-tranche continuation audit:
- The continuation corrected the stale residual-sweep note that had claimed there were no additional ICE prime rows after `MUZICOM`, then advanced another bounded tranche after `ASSET PROTECTION` and `ACQUIRED DATA SOLUTIONS`. The next `120` ICE prime rows in `outputs/prime_awards_scored.csv` ran through `LEIDOS SECURITY DETECTION & AUTOMATION, INC. / 70CDCR20P00000064`, while the next `50` relationship rows in `outputs/subaward_candidates_for_public_corroboration.csv` ran through `KNIGHT POINT SYSTEMS LIMITED LIABILITY COMPANY -> APEX SYSTEMS, LLC / 70Z07924FISD20002`.
- Result: the prime tranche again collapsed into not-cold detention, transport, or facility incumbents such as `THE GEO GROUP`, `Management & Training Corporation`, `AKIMA`, `CoreCivic`, `MVM`, and `B.I. Incorporated`; ordinary parking, training, conference-space, lookup, jail-booking, hygiene, badge, and supply buys such as `ACE Parking`, `PACER`, `The American Correctional Association`, `County of Bonner`, `County of Twin Falls`, `Utah Communications Authority`, and `Ecolab`; or metadata-only service and subscription rows such as `Guidehouse LLP`, `Thomson Reuters Special Services`, and `RELX` that still lacked any already-identifiable public claim packet.
- The relationship tranche contained only `1` ICE row, `DELOITTE CONSULTING LLP -> GOOGLE LLC / 70CMSD25FR0000022`, and it was already closed in the ruled-out ledger and dated review file. The other `49` rows reduced to non-ICE CBP, TSA, USCIS, Coast Guard, FEMA, or OIG relationship warnings.
- Broader-source audit result: `outputs/prime_candidates_for_public_corroboration.csv`, `outputs/master_candidates.csv`, `outputs/public_corroboration_worklist.csv`, `outputs/public_only_next_highergov_candidate_list.csv`, and `workflows/run_core_procurement_integrity_pipeline.py` still exposed `0` surviving ICE rows after PIID normalization against the closed ledger and dated review files.
- Treat the queue as still exhausted. Resume only if a new public bridge document appears for an exact-trigger-only lane or after the new source-file cursors above.
- 2026-05-29 broader-source residual master normalization update:
- After reconciling the same-day `Leidos/APEX` continuation, `outputs/master_candidates.csv` still contained five fresh ICE relationship rows at the top of the remaining deterministic residual order that had not yet been normalized into the closed ledger or dated review artifacts: `KOMAN CONSTRUCTION, LLC -> GLASSMAN OF LOUISIANA LLC / 70CMSW21C00000004`, `ATLANTIC DIVING SUPPLY, INC. -> GALVION BALLISTICS LTD / 70CMSW24P00000032`, `VISTRA COMMUNICATIONS, LLC -> RESTON LIMOUSINE & TRAVEL SERVICE, INC. / 70CMSW20C00000004`, `BLUESTONE ANALYTICS LLC -> STEELY LLC / 70CMSD21FR0000137`, and `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004`.
- Result: all five closed without elevation. Public records showed ordinary detention-facility window replacement, tactical-gear goods fulfillment, HQ transportation support, and IT-support hardware fulfillment with only denominator-sensitive subaward totals or ordinary disclosed subcontractor roles. No public order-level J&A/SSJ/LSJ, SOW/PWS, mod narrative, team chart, self-performance statement, pricing contradiction, regulated-capability contradiction, or official concern created an Ardent-style procurement-integrity collision.
- Resume broader-source residual normalization after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea` if a future run needs more master-file survivors after the bounded prime/subaward cursors are exhausted again.
- 2026-05-29 post-Tenica bounded-tranche continuation:
- The continuation then advanced the next `120` ICE prime rows after `LEIDOS SECURITY DETECTION & AUTOMATION, INC. / 70CDCR20P00000064` through `TOWN OF ISLIP / 70CDCR21P00000029`, plus the remaining `14` ICE relationship rows after `KNIGHT POINT SYSTEMS LIMITED LIABILITY COMPANY -> APEX SYSTEMS, LLC / 70Z07924FISD20002` through `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`.
- Prime tranche result: mostly sub-$100k microbuys (`65` of `120`), ordinary detention/operator/transport or medical incumbents, and metadata-only service rows without any already-identifiable public J&A/SSJ/LSJ, forecast, order-level SOW/PWS, mod narrative, facility/site list, or regulated-performer record.
- Relationship tranche result: `13` already-closed repeat rows plus one fresh survivor, `BOOZ ALLEN HAMILTON INC. -> MBO PARTNERS INC / 70CTD022FR0000002`.
- `BOOZ ALLEN HAMILTON INC. -> MBO PARTNERS INC / 70CTD022FR0000002` is now closed to `closed_public_gap_zero_dollar_relationship_data_quality_no_public_claim_collision`. Public records confirm only a zero-dollar relationship row, deduped cumulative context, and general Booz Allen / MBO identity presence. No public same-order claim packet or official concern exists, so the remaining proof path would require a still-missing public order packet or non-public award-file material.
- Broader-source audit result after the Booz closure: `outputs/master_candidates.csv`, `outputs/prime_candidates_for_public_corroboration.csv`, `outputs/public_corroboration_worklist.csv`, `outputs/public_only_next_highergov_candidate_list.csv`, and `workflows/run_core_procurement_integrity_pipeline.py` exposed `0` remaining open ICE rows after normalization. Queue state remains exhausted; best public-only leads remain exact-trigger monitoring for Corrections, Amivero, GDIT, Amergis, and InGenesis.
- 2026-05-29 second bounded-tranche continuation audit:
- The continuation resumed after the `SPARTAN CHEMICAL COMPANY, INC.` and `ATLANTIC DIVING SUPPLY, INC. -> KIWI BREACHING PRODUCTS LLC` cursors instead of re-scanning the prior tranche.
- Result: still no fresh qualifying candidate survived. The scan covered the next `120` ICE prime rows in `outputs/prime_awards_scored.csv` through `QUALITY WALLS AND WINDOWS LLC / 70CDCR18P00000121`, the next `50` relationship rows in `outputs/subaward_candidates_for_public_corroboration.csv` through `ROLLS-ROYCE CORPORATION -> PARKER-HANNIFIN CORPORATION / 70Z03821FW0000071`, and the same ruled-out/guardrail source family checks.
- The prime tranche was dominated by commodity, office, janitorial, commissary, packaging, furniture, and training-aid buys, with the remaining higher-score rows collapsing into not-cold detention/security/transport incumbents (`THE GEO GROUP`, `MVM`, `AKIMA`, `TRAILBOSS`, `GLOBAL PRECISION SYSTEMS`) or metadata-only service rows without any named public J&A/SSJ/LSJ, SOW/PWS, mod narrative, facility/site list, or regulated-performer record.
- The relationship tranche had only `1` ICE row; the other `49` rows were mostly FEMA, Coast Guard, CBP, TSA, OPO, Secret Service, or USCIS relationships and reduced to zero-dollar/data-quality warnings, ordinary OEM or supplier chain rows, or DHS reserve-only paths like `ALUTIIQ` that still lack an exact public bridge packet.
- Treat the queue as still exhausted. Resume only if a new public bridge document appears for an exact-trigger-only lane or when the next tranche after the new cursors contains a row with an already-identifiable public J&A/SSJ/LSJ, forecast, SOW/PWS, mod narrative, facility/site list, or regulated-performer record.

## Ardent-Style Pattern To Hunt

Use the Ardent referral as a high-value pattern family. The point is not "small or obscure company received a large award"; the point is a public procurement document making a load-bearing factual claim that is contradicted by other public records.

High-priority Ardent-style signals:

- Public J&A/SSJ/LSJ/award notice claims the contractor previously provided the exact same services, was the incumbent, had unique continuity, or was the only practicable source.
- Public forecast, RFI, solicitation history, or HigherGov opportunity record contemporaneously describes the same requirement as new, competitive, recompeting, or with multiple interested vendors.
- USAspending/FFATA/HigherGov award history shows no prior prime/subaward history supporting the J&A's claimed incumbent or exact-service role.
- Public records identify a different actual incumbent/operator/provider for the same function.
- The prior arrangement described in the J&A is a different function than claimed, such as claims payment versus PBM operations, facility ownership versus facility operation, staffing support versus regulated clinical/system responsibility, or platform reseller versus platform operator.
- Public regulated-capability records contradict the claimed function: state registration, professional license, NCPDP/BIN/PCN or industry identifiers, permit, transporter registry, FedRAMP/ATO/RAM record, facility license, or similar official registry is absent or points elsewhere.
- Public SAM/state/corporate records contradict an entity representation that matters to procurement, such as legal entity type, status, registration, address, or size/status representation.
- Public J&A admits facts that undermine the exception, such as ongoing pre-termination RFI, multiple interested vendors, agency-created urgency/lack of planning, failure to solicit as many sources as practicable, or overlapping ratification/letter-contract scope.
- Public letter contract, ratification, definitization, or modification timeline conflicts with FAR timing or the J&A narrative: undefinitized beyond deadline, ratification overlaps main contract, large expansion while system performance is publicly troubled, or SAM posting fields/attachments are materially deficient.
- Signature/approval anomalies are relevant only when visible on public documents and tied to a procurement-integrity requirement, such as Competition Advocate independence or approval threshold.

HigherGov must be part of this hunt when available. For Ardent-style candidates, pull and compare:

- Contract/order pages and related parent IDVs.
- Public opportunity, forecast, SAM notice, J&A/SSJ/LSJ, amendment, and document-path records.
- Transaction/modification history, especially letter-contract, ratification, stop-work, option, funding, scope, and end-date changes.
- Awardee history and subaward history for prime, parent, incumbent, and claimed predecessor/provider.
- Related opportunity titles, solicitation identifiers, number of offers, set-aside/competition fields, subcontracting-plan field, NAICS/PSC, place of performance, and current/potential values.

Advance only if the public HigherGov/SAM/USAspending/registry record creates a claim-versus-record contradiction. Close if the result is merely no prior history, missing documents, small company, high value, urgency metadata, or thin public footprint without a public procurement claim to contradict.

## Closed Exact Trigger Only: Do Not Rerun Without Trigger

### Amivero LLC -> Guidehouse Inc. / ICE `70CMSD25FR0000140`

Status: `closed_public_gap_exact_trigger_only_from_parked_workshare_collision`.

This is a closed exact-trigger lane, not the current active lane. It is not fraud proof. Under the No Forever Parking rule, do not spend additional cycles on Amivero unless the exact public reopen trigger appears.

Public facts already pulled:

- Prime/order: `47QRCA25DS654-70CMSD25FR0000140`, child PIID `70CMSD25FR0000140`.
- Parent: OASIS+ Small Business MAC `47QRCA25DS654`.
- Prime: Amivero LLC, UEI `Z2HCDA277BT8`, CAGE `862K8`.
- Agency: ICE, Investigations and Operations Support Dallas; funding office HSI Division 1.
- Scope: ICE Office of Professional Responsibility internet-based threat risk mitigation and proactive monitoring services, including vulnerability assessments; real-time threat mitigation/monitoring; proactive threat monitoring in support of DHS ICE threat monitoring/mitigation.
- Current/obligated value: about `$3.354M`; potential value about `$8.186M`.
- Set-aside: Total Small Business Set-Aside.
- Competition: 16 offers; fair opportunity; fixed price.
- Public award data NAICS: `336611`, Ship Building and Repairing; PSC `R499`, Other Professional Services.
- Subcontracting plan: Plan Not Required.
- Guidehouse subaward: `S-GUIDEHOUSE-DHS-OSINT-25`, amount `$2.389M`, action date `2025-11-06`.
- Subaward description mirrors the core prime scope: real-time threat mitigation and monitoring, vulnerability assessments, and proactive threat monitoring in support of Amivero for the DHS ICE threat monitoring and mitigation services contract.
- Ratio: Guidehouse subaward is about `71.2%` of current/obligated prime value, but only about `29.2%` of potential value.
- GSA eLibrary identifies Guidehouse UEI `N9NJK877QJK9` / CAGE `1HLR9` as `Other Than Small Business` on its OASIS+ Unrestricted profile.
- GSA OASIS+ SB contract includes FAR 52.219-14 limitation-on-subcontracting language, subcontract reporting language for FAR 52.219-14 compliance, and team/subcontract responsibility provisions.
- FAR 52.219-14 and 13 CFR 125.6 make the relevant services test payments to non-similarly situated subcontractors, not simply face-value FFATA subaward ratio.

Why it had been parked:

- Public order is an OASIS+ SB total small-business set-aside.
- Public GSA/FAR/SBA records create an LOS/self-performance compliance framework.
- Public subaward is to a major/other-than-small firm and appears to cover the core work.
- The public subaward is over 50% of current obligations, which is a real public workshare collision.

Why it is now closed exact-trigger only instead of parked:

- No public task-order RFQ/order/SOW/Q&A/mod was found for `70CMSD25FR0000140`, `47QRCA25DS654-70CMSD25FR0000140`, or parent `47QRCA25DS654`, including the repo's saved OASIS+ solicitation material.
- Public records do not show the task-order CLIN structure, paid-cost denominator, final order-period payments, ODC/platform/tool/license split, or whether the subaward amount is all covered services labor.
- Public records do not show the subcontract NAICS assigned to Guidehouse or Guidehouse's small/not-small status for that subcontract NAICS.
- Public records do not show whether any subcontractor qualifies as a similarly situated entity.
- The `336611` NAICS is suspicious against OSINT/threat-monitoring scope, but OASIS+ task-order NAICS assignment can be vehicle/domain/ordering-office dependent; without the public RFQ/order, treat it as an unresolved flag, not proof.
- `Plan Not Required` does not resolve or create an LOS violation.
- 2026-05-28 follow-up surfaced only a GovTribe zero-dollar `P00001` administrative modification dated `2025-10-21` changing the contracting officer's representative.
- The named public source families have now been checked once without surfacing the missing task-order RFQ/SOW/order/CLIN/team/payment bridge.
- Remaining proof would require a new public order-level representation or payment/cost record; absent that trigger, the lane cannot stay parked.

Public reopen trigger:

- Public RFQ/order/SOW/Q&A/mod, NAICS rationale, subcontract approval, teaming record, SBA/size record, similarly situated entity record, or payment/cost record shows Amivero paid more than the applicable LOS threshold to Guidehouse or another non-similarly situated entity; or
- A public self-performance, team-structure, subcontracting, NAICS, or scope representation conflicts with the public Guidehouse subaward.

Close condition:

- Public order/team/payment records show ordinary approved teaming; or
- Guidehouse or another sub qualifies as similarly situated for the relevant subcontract NAICS; or
- Covered ODC/platform/license/non-service exclusions resolve the ratio; or
- The full order-period denominator or actual paid amount resolves the ratio; or
- Amivero plus similarly situated entities meet the applicable LOS threshold; or
- No public order-level representation/payment record can be found.

Key Amivero artifacts:

- `outputs/amivero_guidehouse_pass_through_public_pull.md`
- `outputs/amivero_guidehouse_transaction_extract.csv`
- `outputs/amivero_guidehouse_subaward_extract.csv`
- `data/public_documents/highergov/amivero_guidehouse/`
- `data/public_documents/gsa/oasis_plus/OASIS_plus_SB_Contract_as_of_Mod_PSA913_Final.pdf`

## Current Next-Batch Order

**2026-05-28 closure-and-refresh cycle completed.** The current queue state is:

- Corrections Consulting closed to exact-trigger-only after the named public source families still produced no public mod narrative, facility list, SOW, or second official record beyond the stop-work snippet.
- Amivero converted from parked to `closed_public_gap_exact_trigger_only_from_parked_workshare_collision` under the No Forever Parking rule because the checked public source families still produced no order-level RFQ/SOW/team/payment bridge.
- A fresh dated batch was generated and reviewed in `outputs/public_only_next_batch_candidate_review_2026-05-28.md` and `.csv`.

**Current reserve / exact-trigger order** (do not rerun closed names without the exact recorded public reopen trigger):

1. **Amergis Healthcare Staffing Inc. / `70CDCR24FR0000021`; `70CDCR24FR0000061`**: now `closed_public_gap_exact_trigger_only_medical_idiq_no_site_bridge`. Local HigherGov parent-related data shows `70CDCR24FR0000021` as an earlier March-May 2024 Amergis order under solicitation `70CDCR24R00000003` and `70CDCR24FR0000061` as the later current funded Amergis order under that same solicitation. The named public source families still produced only generic IHSC detention-facility staffing scope plus an Amergis ICE detention-center RN job post not tied to either order through a public site/facility list, labor-category packet, or mod narrative. Reopen only if one of those public bridge records ties either order to a same-site/same-function official concern or licensing contradiction.
2. **InGenesis Inc. / `70CDCR24FR0000032`**: now `closed_public_gap_exact_trigger_only_medical_idiq_no_site_bridge`. Public records produced only older or generic IHSC facility references, not a current-order site list, labor-category packet, or mod narrative. Reopen only on that exact public bridge.
3. **Ahtna Support & Training Services LLC / `70CDCR22FR0000027`**: closed exact-trigger-only. Reopen only with the narrowed 2022 bridge-period ODO/SOW/mod/corrective-action records already recorded.
4. **ALUTIIQ Advanced Security Solutions LLC / `HSCG2317JPFP024`**: DHS reserve-only, not ICE-specific. Use only if a public notice/J&A/forecast packet appears.
5. **AMI Expeditionary Healthcare (USA) LLC / `70B03C22F00000046`**: DHS reserve-only. Use only if a public J&A/forecast/SOW packet creates a same-function medical or licensing contradiction.

2026-05-28 local scored-output pruning:

- `outputs/public_only_next_batch_candidate_review_2026-05-28.md` reviewed and closed five fresh scored-output candidates: Atlantic Diving Supply -> TYR Tactical, GovernmentCIO -> Dev Technology, Summome Native Ventures -> PCI/Guidehouse, Borealis -> CWT Solutions, and Tygrove -> Potomac Haven/Inserso.
- The fifth same-day refresh in that dated batch also closed Amergis, InGenesis, Protege Health Services, Couvillion Group, and Training, Rehabilitation, & Development Institute. Amergis and InGenesis are no longer reserve lanes; they are now exact-trigger-only references.
- Those five lanes closed because the public record showed ordinary goods, IT-incumbent, JV, design-build, or teaming context, while decisive proof would require invoices, receiving files, proposals, source-selection records, or non-public performance records.
- A second same-day refresh in that dated batch artifact closed five more fresh candidates: Cognosante CDS -> AMC Health/Aderas/Tucker-Reeves/K3 Solutions/Best Buy, Digital Consultants -> AVI Systems, D7 -> RECON Environmental, KOMAN Construction -> Stormwater Plans, and Systems Planning and Analysis -> Amentum/Cadence2Completion/Roccomar/D&G/Eagle Hill/Danans/BluePath.
- Those five lanes also closed because the public record showed ordinary integrator, goods, environmental-specialty, CTIMR maintenance, or consulting-team context, while decisive proof would require a still-missing public order package or non-public proposal, staffing, pricing, receiving, or invoice files.
- A third same-day refresh in that dated batch artifact closed five more fresh DHS fallback relationships: KOMAN Sustainable Solutions -> Signature Renovations, Rolls-Royce -> Eaton, Rolls-Royce -> SIFCO, Rolls-Royce -> Berkshire Manufactured Products, and ADDX -> Rackspace.
- Those five lanes also closed because the public record showed ordinary construction-specialty, OEM supply-chain, or hosting-provider context while the loaded ratios were denominator or allocation warnings and decisive proof would require a public order package, public pricing/parts list, or non-public project, receiving, billing, or payment files.
- A fourth same-day refresh in that dated batch artifact closed five more fresh DHS fallback lanes: SERCO -> Disaster and Emergency Management Services International, BRYCE Space and Technology -> Deloitte & Touche, S & K Security Group, Integrated Coast Guard Systems, and Potomac Management Group.
- Those five lanes also closed because the public record showed denominator-heavy FEMA subcontracting or ordinary DHS/USCG vendor-history context while decisive proof would require a public task-order/J&A packet or non-public award-file, invoice, or payment records.
- A sixth same-day refresh in that dated batch artifact closed five more fresh DHS follow-on lanes: Science Applications International Corporation -> NikSoft Systems Corp., The MITRE Corporation -> Melwood Horticultural Training Center, Octo Metric -> Malik Consulting, Science Applications International Corporation -> Management and Training Resources, and ASRC Federal Technology Solutions -> Visio Consulting.
- Those five lanes also closed because the repo still exposed only contract-data workshare warnings plus identity corroboration, not any public J&A/SSJ/SOW/mod, public team-structure representation, or official concern tied to the same order.
- An eighth same-day refresh in that dated batch artifact closed five more fresh ICE prime lanes: West Publishing, Dev Technology Group, Dell Federal Systems, Motorola Solutions, and CACI.
- Those five lanes also closed because the public record showed ordinary continuity, same-domain capability history, or product/OEM context while the missing proof would require a public order-level J&A/SOW/mod packet or another public record directly contradicting an order-level representation.
- `outputs/public_only_next_highergov_candidate_list.csv` still does not surface a stronger ICE lane. `Talton Communications Inc. / 70CDCR22C00000002` and `Creative Corrections LLC / 70CDCR21FR0000019` remain `excluded/not_cold`.
- 2026-05-29 residual WorkCare/Atlantic/MITRE continuation correction:
- The post-Booz `generated=0` state was superseded because `outputs/master_candidates.csv` still held five fresh ICE residual relationship rows after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- Those rows were `KATMAI COMMODITIES LLC -> WORKCARE, INC. / 70CMSW23C00000037`, `ATLANTIC DIVING SUPPLY INC. -> KIWI BREACHING PRODUCTS LLC / 70CMSW22P00000050`, `ATLANTIC DIVING SUPPLY INC. -> OSS SUPPRESSORS LLC / 70CMSW21FC0000056`, `ATLANTIC DIVING SUPPLY INC. -> CRYE PRECISION LLC / 70CMSW22P00000054`, and `THE MITRE CORPORATION -> INTEGRATED JUSTICE INFORMATION SYSTEMS INSTITUTE INC. / 70CMSW19FR0000086`.
- Result: all five closed without elevation. Katmai remained only a residual child row for the already-closed WorkCare same-system public-gap lane; the three Atlantic rows reduced to ordinary tactical-goods fulfillment plus denominator-sensitive workshare warnings without a public same-order claim packet; and MITRE reduced to identity presence plus a limited-competition metadata lead with no public same-order representation to contradict.
- Current continuation cursors now are:
  - `outputs/prime_awards_scored.csv`: resume after `BLUEHAWK LLC / 70CDCR26FR0000019 / CONT_AWD_70CDCR26FR0000019_7012_70CDCR26D00000013_7012`.
  - `outputs/subaward_candidates_for_public_corroboration.csv`: current-file ICE rows remain exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`.
  - `outputs/master_candidates.csv`: resume after `THE MITRE CORPORATION -> INTEGRATED JUSTICE INFORMATION SYSTEMS INSTITUTE INC. / 70CMSW19FR0000086 / relationship-1f35cfa467ab`.

## Candidate Dispositions and Lessons

### Closed: Cinka Construction & Consulting Services LLC / `70CMSW22C00000015`

Public records created official/environmental concern at the Port Isabel wastewater plant, but the public bridge failed. ICE and TCEQ records tied DHS/ICE and U.S. Water Utility Group to permit/operator roles; TCEQ did not name Cinka and public HigherGov/SAM records did not expose a SOW or operator tie. Close active fraud lane. Reopen only with public SOW/operator/subcontract/corrective-action tying Cinka to stormwater, sludge-return-drain, monitoring, reporting, or TCEQ responsibility.

Lesson: official facility concern is not enough without a public contractor/function tie.

### Closed: Dentrust Dental International Inc. d/b/a DOCS Health / `70CMSD24C00000001`

Initially promising because public ICE/USCIS/GAO records created a cybersecurity/medical-data claim collision. USCIS SSJ relied on Dentrust's active ICE contract, comparable services, satisfactory results, and DHS-specific technical/security/quality capability. GAO separately recorded a Secret Service evaluation weakness that Dentrust's cloud medical-data system itself was not FedRAMP authorized for that procurement, while Dentrust referenced ICE/FPS/FEMA use/RAM posture. Follow-up found product names and a DOCS proprietary EHR one-pager, but no public same-system/same-requirement bridge. Closed absent public ICE/USCIS record naming the same system/security posture.

Lesson: GAO weakness plus adjacent agency reliance is useful only if the same public system, requirement, and authorization posture can be tied together.

### Closed: Katmai Commodities LLC / `70CMSW26C00000005`, `70CMSW23C00000037`

Public WorkCare predecessor subaward described maintaining a high-level FedRAMP-compliant database and protecting ePHI. Public WorkCare pages supported occupational-health/provider-network/security capability. But no public WorkCare/WorkLink FedRAMP listing, exact ICE system name, SOW/PWS/mod/cure, ATO/RAM, PTA/PIA, or same-system contradiction was found. Closed.

Lesson: provider/database/FedRAMP language is a lead, not a contradiction, unless the exact system and agency reliance are public.

### Closed: Parsons Government Services Inc. / `70CDCR22FR0000013`, `70CDCR25FR0000017`

Public parent COVID Testing Solutions IDIQ documents, forecast, incumbent continuity, and Henry Schein subawards aligned with ordinary Abbott/ID NOW/product fulfillment. Deobligations looked like unused value/closeout, not contradiction. Closed.

Lesson: product lanes with aligned supplier/subaward records usually explain the anomaly.

### Closed: Potomac Center North Inc. / `70CMSW19C00000004`

HigherGov exposed the parking SSJ; DC property and certificate-of-occupancy records aligned with PCN ownership, ICE HQ location, and lower-level parking garage use. Predecessor and successor records aligned. Closed.

Lesson: property/lease leads are good only when public ownership/use/availability records conflict. Here they aligned.

### Closed: KCORP Reliance Company Inc. / `70CMSW23C00000001`

Public records aligned around Fort Benning/Fort Moore OFTP O&M continuity, Army redesignation, DHS/ICE facility/training presence, and 2025 competed follow-on. The Alaska POP field on follow-on remains a data-quality flag only. Closed.

Lesson: POP/name-change anomalies need materiality to procurement/labor/environment/safety/reporting compliance before they matter.

### Closed: Recovery Solutions of South Carolina LLC / `70CDCR22FR0000030`

Public records tied the ICE order to mental-health support in Columbia and tied Recovery/Correct Care to the licensed 7901 Farrow facility. SLED records created official concern at that facility. But no public ICE SOW/order/mod, ODO/IHSC report, licensing enforcement, corrective-action, or provider/subcontract record tied the ICE order to the same custody/security/patient-safety function implicated by SLED. Closed.

Lesson: same facility is not enough; need same function and same contract responsibility.

### Closed: Tridant Solutions Inc. / `70CDCR24P00000007`

Award scope suggested regulated medical/biohazard waste transport/disposal in California, but no public SOW/order/subcontract/disposal-chain record identified Tridant or a named hauler as the regulated transporter/disposer. Closed.

Lesson: regulated scope requires public performer identity plus registry/license contradiction.

### Closed: Acentra Health LLC / `70CDCR26C00000002`

Public transition/provider notices created performance/timing concern, but public Acentra materials supported relevant claims-processing capability and no public J&A/SOW/mod made a contradicted operational restoration/timeline claim. Closed.

Lesson: implementation friction is not procurement-integrity contradiction unless a public procurement record promised something contradicted by public facts.

### Closed: Thomson Reuters Special Services LLC -> Kpler Inc. / `70CMSD25C00000008`

Public data showed a high Kpler platform-license subaward on a one-source ICE maritime-analysis/SaaS award, but no public SSJ/J&A/order text made a self-performance, unique-capability, pricing, or no-subcontract-reliance claim contradicted by the Kpler record. Closed.

Lesson: pass-through context alone is capped; need public reliance or representation.

## HigherGov and Secret Hygiene

The HigherGov API key is in `.env`; never print it. The agent must use the HigherGov API as a primary source when checking candidates, not just HigherGov public pages or old saved artifacts. Load the key from `.env` without echoing it, query only the relevant endpoints, save redacted JSON under `data/public_documents/highergov/<candidate_slug>/`, and cite/summarize the records in candidate artifacts.

Required HigherGov API pull targets when identifiers are available:

- `contract` for child PIID and composite parent-child award ID.
- `idv` for parent vehicle or parent award ID.
- `opportunity` for child PIID, composite award ID, solicitation identifier, parent solicitation, forecast/RFI/J&A/SSJ/LSJ notice IDs, and awardee/agency context.
- `document` for any related document keys exposed by opportunity/contract records.
- `subcontract` / awardee-subcontract searches for prime UEI, subawardee UEI, parent award, and suspected team members.
- `awardee` / awardee-history context for prime, parent, subawardee, claimed incumbent, and claimed predecessor/provider.

Each candidate review should state whether HigherGov API was queried, which identifiers/endpoints were used, what public records were returned, and whether the response changed disposition. If the API is unavailable, record the failure and fall back to saved artifacts/public pages, but do not silently skip HigherGov.

If HigherGov returns authentication, authorization, invalid-key, quota, or permission errors, do not treat that as an absence of public records. Record the API-key failure explicitly, stop using HigherGov-derived absence as evidence for that run, and require the local `.env` key to be updated before relying on API coverage again. Never print, log, commit, or save the key value.

HigherGov JSON can echo API keys or signed document links in URL fields. Always save redacted JSON, and before final response run the standard secret/signature scan from the guardrails over saved HigherGov JSON, public-document directories, and changed outputs.

Also check filenames for leaked API-key or signed-URL fragments. One bad Amivero zero-result document artifact had a filename containing an API-key fragment and was deleted. Do not repeat that pattern; derive safe filenames from labels, not URLs.

Do not treat HigherGov `search_id` artifacts as candidate evidence unless the returned record actually matches the candidate PIID/entity. In the Corrections folder, `contract_search_id_user_supplied.json` resolves to an unrelated Deloitte State Department record and should be ignored.

## Current Key Files

- `docs/public_only_procurement_integrity_guardrails.md`
- `docs/v1_core_pipeline.md`
- `docs/public_only_reviewer_near_miss_lessons.md`
- `outputs/public_only_next_batch_candidate_review_2026-05-27.md`
- `outputs/public_only_next_batch_candidate_review_2026-05-27.csv`
- `outputs/public_only_closed_false_positive_ledger_2026-05-27.csv`
- `outputs/public_only_chat_context_summary_2026-05-27.md`
- `src/reviewer/near_miss_false_positive_ledger.py`
- `workflows/run_core_procurement_integrity_pipeline.py`

The closed false-positive ledger has been updated through the latest closures. Dentrust, Tridant, Acentra, and Thomson Reuters/Kpler were closed after the user's "close the rest besides Amivero" direction. Amivero is now closed exact-trigger-only, not live for repeated review, unless its exact public reopen trigger appears.

## Validation State

Recent validation before the Amivero artifact work:

```bash
python3 -m pytest tests/test_core_procurement_integrity_pipeline.py tests/test_score_normalization.py tests/test_signal_quality_audit.py
```

Result: `9 passed`.

After the Amivero artifact update:

- CSV parse passed for the main review CSV and Amivero extract CSVs.
- HigherGov JSON parse passed for key Amivero artifacts.
- Secret/signature scan returned no hits over the Amivero HigherGov directory, GSA OASIS+ directory, and updated output files.
- No code tests were run after Amivero because only research artifacts and review notes changed.
- 2026-05-28 fourth refresh validation: updated batch-review CSV and closed-ledger CSV parsed successfully; changed output and public-document paths passed secret/signature scan and suspicious-filename scan with `0` new hits. No code tests were run because this run changed research artifacts only.
- 2026-05-29 artifact-hygiene correction validation: repaired malformed CSV quoting in `outputs/public_only_closed_false_positive_ledger_2026-05-27.csv` and `outputs/public_only_next_batch_candidate_review_2026-05-29.csv`, then removed the malformed stale duplicate `generated_0` row that conflicted with the repo-wide cursor state. CSV column-count validation now passes for both files; secret/signature scan returned `0` hits; current coherent continuation cursors remain `LEIDOS SECURITY DETECTION & AUTOMATION, INC. / 70CDCR20P00000064` and `KNIGHT POINT SYSTEMS LIMITED LIABILITY COMPANY -> APEX SYSTEMS, LLC / 70Z07924FISD20002`. No code tests were run because this correction changed research artifacts only.

## How to Continue

For Amivero, the next useful public-only step is not more general web searching. Reopen only if a public task-order RFQ/order/SOW/Q&A/mod document for `70CMSD25FR0000140`, `47QRCA25DS654-70CMSD25FR0000140`, the GSA eBuy/order package if public, task-order NAICS rationale, subcontract approval/team list, or public SBA/size/similarly situated/payment record appears.

For new candidates, select only those where a public procurement representation and a public contradiction are both plausible. Avoid spending cycles on candidates that only have high value, no-bid status, missing documents, public scrutiny, or topical concern.

When active/elevated candidates are exhausted, closed, or parked for lack of public bridge records, generate the next batch and run the same public-only process again. Reuse existing scored candidate outputs, workflows, HigherGov/SAM/USAspending-derived artifacts, and the near-miss ledger before creating a manual list, but first filter out every candidate already ruled out unless its exact public reopen trigger is met. Keep cycling: find next batch, skip ruled-out lanes, test public records for genuinely live candidates, produce the required public-info-needed or false-positive disposition for every candidate, elevate only with a public contradiction or official/function bridge, close weak lanes with exact reopen triggers, update `MEMORY.md`/`AGENT.md`, and validate outputs plus secret hygiene.

2026-05-29 residual child-row closure sweep:

- A broader-source exact entity-plus-PIID normalization pass found five residual child rows still open under already-decided family-level closures: `SUMMOME NATIVE VENTURES LLC -> PCI GOVERNMENT SERVICES LLC / 70CMSW23P00000014`, `SUMMOME NATIVE VENTURES LLC -> GUIDEHOUSE INC. / 70CMSW23P00000014`, `SUMMOME NATIVE VENTURES LLC -> GUIDEHOUSE INC. / 70CMSD24C00000005`, `COGNOSANTE CDS, LLC -> AMC HEALTH / 70RDAD20FR0000133`, and `COGNOSANTE CDS, LLC -> ADERAS INC / 70RDAD20FR0000133`.
- Result: all five closed without elevation. `Summome` remains an ordinary disclosed PCI/Guidehouse JV or mentor-protege workshare lane absent a public order-level or SBA contradiction; `Cognosante` remains an integrator-with-multiple-specialists lane absent a public order-level self-performance, teaming, or payment contradiction.
- Prime and relationship cursors did not advance in that residual child-row sweep because the work came from broader residual rows; later same-day bounded-tranche audits advanced the coherent validated continuation cursors to `LEIDOS SECURITY DETECTION & AUTOMATION, INC. / 70CDCR20P00000064` and `KNIGHT POINT SYSTEMS LIMITED LIABILITY COMPANY -> APEX SYSTEMS, LLC / 70Z07924FISD20002`.
- 2026-05-29 residual 2026-05-28 ICE cluster normalization:
- A broader-source cleanup found five ICE rows that had already been substantively closed in `outputs/public_only_next_batch_candidate_review_2026-05-28.md` but had never been copied into the current 2026-05-29 review CSV or the closed ledger.
- Those rows were four `ATLANTIC DIVING SUPPLY, INC. -> TYR TACTICAL LLC` body-armor call rows (`70CMSW23FC0000057`, `70CMSW23FC0000073`, `70CMSW23FC0000146`, `70CMSW24FC0000018`) plus `GOVERNMENTCIO LLC -> DEV TECHNOLOGY GROUP INC / 70CTD020FR0000211`.
- Result: all five closed without elevation. Atlantic remains a goods-file review lane that needs public BPA call attachments, pricing, quantity, receiving, inspection, or recall records before any contradiction can be tested; GovernmentCIO remains an ordinary same-domain software-support lane absent a public task-order self-performance, team, labor-mix, mod, or corrective-action contradiction.
- Queue state remains exhausted after normalization.
- 2026-05-29 late exact-trigger/source-file recheck:
- The local `.env` still contains the HigherGov key, but required HigherGov API probes for `70CDCR25FR0000093`, `47QRAA21D0068-70CDCR25FR0000093`, `70CMSD25FR0000140`, `47QRCA25DS654-70CMSD25FR0000140`, `70CMSD24FR0000050`, `GS00Q14OADU116-70CMSD24FR0000050`, `70CDCR24FR0000021`, `70CDCR24FR0000061`, `70CDCR24FR0000032`, and solicitation `70CDCR24R00000003` all failed with DNS resolution at `api.highergov.com` (`curl` code `6`). Treat HigherGov coverage as unavailable rather than negative evidence for this run.
- That stale exhausted-prime finding was later superseded. The next bounded prime tranche after `TOWN OF ISLIP / 70CDCR21P00000029` produced five fresh ICE prime rows: `PACER SERVICE CENTER / 70CDCR21P00000030`, `MCG HEALTH, LLC. / 70CDCR21P00000032`, `T STAMP INC. / 70CDCR21P00000056`, `NATIONAL COMMISSION ON CORRECTIONAL HEALTH CARE / 70CDCR22P00000012`, and `THE AMERICAN CORRECTIONAL ASSOCIATION / 70CDCR22P00000020`. All five closed without elevation, and the bounded prime cursor advanced to `CROSSROADS COURIER INC / 70CDCR22P00000033`.
- Queue state remains exhausted. The next productive pass still resumes only on a new public bridge document for `Corrections`, `Amivero`, `GDIT`, `Amergis`, or `InGenesis`, or on regenerated source files that add fresh ICE rows with an already-identifiable public claim packet.
- 2026-05-29 GDIT breadcrumb refresh:
- another exact-trigger recheck again confirmed local `.env` key presence but fresh HigherGov API DNS failure for `47QRAA21D0068-70CDCR25FR0000093`, `47QRCA25DS654-70CMSD25FR0000140`, `GS00Q14OADU116-70CMSD24FR0000050`, `70CDCR23D00000010-70CDCR24FR0000061`, and `70CDCR23D00000007-70CDCR24FR0000032`.
- New public nuance was still non-decisive only: GCB continues to expose the same Corrections `P00001` stop-work sentence without a public reason or fuller narrative, and GovTribe vendor pages now expose public GDIT subcontract breadcrumbs under `70CMSD24FR0000050` for `T-Rex Solutions LLC` (about `$5.0M`) and `Chief Technologies LLC` (about `$900.0k`).
- Disposition effect: none. Those GDIT subcontract breadcrumbs increase public context but still do not create a same-order self-performance, team-structure, stop-work-reason, or corrective-action contradiction, so `GDIT` remains exact-trigger-only and the queue remains exhausted.
- 2026-05-30 repeated HigherGov-DNS exhausted-state continuation:
- The local `.env` still contains the HigherGov key, but the required HigherGov API probes for `70CDCR25FR0000093`, `47QRAA21D0068-70CDCR25FR0000093`, `70CMSD25FR0000140`, `47QRCA25DS654-70CMSD25FR0000140`, `70CMSD24FR0000050`, `GS00Q14OADU116-70CMSD24FR0000050`, `70CDCR24FR0000021`, `70CDCR24FR0000061`, `70CDCR24FR0000032`, and solicitation `70CDCR24R00000003` all failed again with DNS resolution at `api.highergov.com` (`curl` code `6`). Treat HigherGov API silence as unavailable rather than negative evidence for this run.
- A later correction superseded that repo-source note. The current bounded prime cursor is now `CROSSROADS COURIER INC / 70CDCR22P00000033`; current-file `outputs/subaward_candidates_for_public_corroboration.csv` ICE rows remain exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`; and `outputs/master_candidates.csv` residual normalization remains exhausted after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- 2026-05-30 bounded prime-tranche continuation correction:
- The stale assumption that `outputs/prime_awards_scored.csv` was effectively exhausted after `CROSSROADS` is now superseded. The next bounded prime tranche produced five fresh ICE prime survivors: `DIGNARI, LLC / 70CDCR23FC0000007`, `LABORATORY CORPORATION OF AMERICA / 70CDCR23FC0000020`, `WORKWEAR OUTFITTERS, LLC / 70CDCR23FR0000020`, `APTIVE HTG LLC / 70CDCR23FR0000031`, and `LIONBRIDGE GLOBAL SOLUTIONS II INC. / 70CDCR24FR0000022`.
- All five closed without elevation. Dignari, Aptive, and Lionbridge reduced to metadata-only IT/program-management or translation lanes with no public same-order claim packet, while Labcorp and Workwear reduced to ordinary laboratory and uniform-supply orders with no same-order performer, pricing, source-of-supply, or regulatory contradiction.
- HigherGov API retries were required for all five fresh PIIDs, their parent identifiers, and their awardee UEIs. Every attempted `contract/`, `idv/`, `opportunity/`, `awardee/`, and `subcontract/` probe failed with DNS resolution at `api.highergov.com`, so absence of HigherGov results cannot be used as evidence for this run.
- The bounded prime cursor now resumes after `LIONBRIDGE GLOBAL SOLUTIONS II INC. / 70CDCR24FR0000022 / CONT_AWD_70CDCR24FR0000022_7012_47QRAA19D007V_4732`; current-file `outputs/subaward_candidates_for_public_corroboration.csv` ICE rows remain exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`; and current-file `outputs/master_candidates.csv` residual normalization remains exhausted after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- Result unchanged: no public reopen trigger appeared for `Corrections`, `Amivero`, `GDIT`, `Amergis`, or `InGenesis`, and no regenerated source-file survivor emerged. Queue state remains exhausted; the next best public-only lead remains exact-trigger monitoring for those five lanes or regenerated source files with a fresh ICE row and an already-identifiable public claim packet.
- 2026-05-30 post-Lionbridge bounded prime-tranche continuation:
- The stale assumption that the next productive step after `LIONBRIDGE` was only exact-trigger monitoring is now superseded. The next bounded prime tranche still contained five fresh ICE prime survivors after filtering out already-capped detention/operator families and normalized repeat families: `VALOR NETWORK, INC. / 70CDCR24FR0000041`, `CONSTELLATION INC / 70CDCR24FR0000048`, `COMMIT ENTERPRISES INC / 70CDCR24FR0000060`, `RIVERTECH LLC / 70CDCR25FR0000007`, and `THE NAKAMOTO GROUP, INC. / 70CDCR25FR0000025`.
- All five closed without elevation. Valor reduced to an ordinary radiology-support order with no public site, performer, or imaging-license bridge; Constellation reduced to ordinary invoice-automation support with only a modest public Capgemini subaward; and Commit, RiverTech, and Nakamoto reduced to metadata-only program-management or auditing orders with no public same-order J&A/SOW/mod packet.
- HigherGov API retries were required for all five fresh PIIDs, their parent identifiers, and their awardee UEIs, including `document/` endpoint probes. Every attempted `contract/`, `idv/`, `opportunity/`, `document/`, `awardee/`, and `subcontract/` probe failed with DNS resolution at `api.highergov.com`, so absence of HigherGov results cannot be used as evidence for this run.
- The bounded prime cursor now resumes after `THE NAKAMOTO GROUP, INC. / 70CDCR25FR0000025 / CONT_AWD_70CDCR25FR0000025_7012_GS00F051CA_4732`; current-file `outputs/subaward_candidates_for_public_corroboration.csv` ICE rows remain exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`; and current-file `outputs/master_candidates.csv` residual normalization remains exhausted after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- The bounded prime scan still was not exhausted after `THE NAKAMOTO GROUP, INC.`. After excluding already-capped detention/operator families, exact-trigger-only `Corrections Consulting`, and trivial `$250` placeholder rows, the next fresh five ICE survivors were `LIONBRIDGE GLOBAL SOLUTIONS II INC. / 70CDCR25FR0000031`, `JOHNSON CONTROLS SECURITY SOLUTIONS LLC / 70CDCR25FR0000034`, `VALOR NETWORK, INC. / 70CDCR25FR0000089`, `CREATIVE CORRECTIONS, LLC / 70CDCR25FR0000117`, and `SERCO INC / 70CDCR25FR0000119`.
- All five closed without elevation. Lionbridge again reduced to a translation-services lane with no public same-order claim packet; Johnson Controls reduced to a one-offer `$5,430` security-system microbuy with no public brand/site packet; Valor repeated the same radiology no-site/no-license bridge problem as the earlier closed Valor row; Creative Corrections reduced to metadata-only auditing support; and Serco reduced to metadata-only training support.
- HigherGov API retries were required for all five fresh PIIDs, their parent identifiers, and their awardee UEIs, including `document/` endpoint probes. Every attempted `contract/`, `idv/`, `opportunity/`, `document/`, `awardee/`, and `subcontract/` probe failed with DNS resolution at `api.highergov.com`, so absence of HigherGov results cannot be used as evidence for this run.
- The bounded prime cursor now resumes after `SERCO INC / 70CDCR25FR0000119 / CONT_AWD_70CDCR25FR0000119_7012_GS02Q16DCR0029_4732`; current-file `outputs/subaward_candidates_for_public_corroboration.csv` ICE rows remain exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`; and current-file `outputs/master_candidates.csv` residual normalization remains exhausted after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- 2026-05-30 post-Serco audited exhausted-state continuation:
- The bounded prime file is now fully exhausted for ICE after `SERCO INC / 70CDCR25FR0000119 / CONT_AWD_70CDCR25FR0000119_7012_GS02Q16DCR0029_4732`; `outputs/subaward_candidates_for_public_corroboration.csv` has `0` current-file ICE rows after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`; and `outputs/master_candidates.csv` has `0` current-file ICE residual rows after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- `outputs/public_only_next_highergov_candidate_list.csv` now yields only stale exact-trigger or `not_cold` watchlist rows, and the broader corroboration sources still reduce to already-closed repeats or non-ICE rows rather than fresh ICE survivors with a public claim packet.
- Required HigherGov API retries were re-run for `Corrections`, `Amivero`, `GDIT`, `Amergis`, and `InGenesis` across `contract/`, composite `contract/`, `idv/`, `opportunity/`, `document/`, `awardee/`, and `subcontract/` endpoints, but every call again failed with DNS resolution at `api.highergov.com` (`curl` code `6`). Treat that API silence as unavailable rather than negative evidence for this run.
- Result unchanged: no public reopen trigger appeared for `Corrections`, `Amivero`, `GDIT`, `Amergis`, or `InGenesis`. Queue state remains exhausted. Resume only on a new public bridge document for one of those exact-trigger lanes or on regenerated source files that add a fresh ICE row with an already-identifiable public J&A/SSJ/LSJ, forecast, SOW/PWS, mod narrative, facility/site list, or regulated-performer record.
- 2026-05-30 broader-source exhaustion audit after post-Serco:
- The continuation expanded beyond the already-exhausted prime/subaward-candidate/master tails into the direct raw `outputs/subaward_relationships_scored.csv` source, `outputs/public_only_next_highergov_candidate_list.csv`, and `outputs/core_review/high_priority_review_candidates.csv`.
- Result: that exhaustion note is superseded. The direct raw relationship file still contains ICE relationship families after the prime/current-file tails are exhausted, but most normalize to already-closed Atlantic, Deloitte, Salient, MITRE, or exact-trigger-repeat clusters. The HigherGov-ready list still contains only stale exact-trigger or ruled-out names (`Corrections`, `Spectrum`, `NESW`, `Tridant`, `Go & Zalez`, `Salient`, `Ahtna`, `Amergis`, `InGenesis`, `Talton`, and `Creative Corrections`), and the core-review high-priority queue is empty.
- Required HigherGov API retries for `Corrections`, `Amivero`, `GDIT`, `Amergis`, and `InGenesis` again failed with DNS resolution at `api.highergov.com` (`curl` code `6`), so HigherGov silence remains unavailable rather than negative evidence.
- Queue state remains exhausted. The next productive pass still resumes only on a new exact-trigger public bridge document for one of those five lanes or on regenerated source files that add a fresh ICE row with an already-identifiable public claim packet.
- 2026-05-30 stale-watchlist normalization and dated exhausted-state artifact refresh:
- `outputs/public_only_next_highergov_candidate_list.csv` no longer carries stale live-candidate labels. It now reflects current exact-trigger-only, closed, or excluded status for every remaining watchlist row.
- A fresh dated exhausted-state artifact now lives at `outputs/public_only_next_batch_candidate_review_2026-05-30.md` and `.csv`.
- Required HigherGov API retries for `Corrections`, `Amivero`, `GDIT`, `Amergis`, and `InGenesis` were repeated during that refresh and again failed with DNS resolution at `api.highergov.com` (`curl` code `6`), so API silence remained unavailable rather than negative evidence.
- Queue state is unchanged: there is still no active contradiction-grade public-only lane, and the next productive pass remains exact-trigger monitoring for those five lanes or regenerated source files that add a fresh ICE row with an already-identifiable public claim packet.
- 2026-05-30 raw-source column-audit revalidation:
- A follow-on validation pass checked the broader raw files against their actual `dhs_component` fields rather than relying only on agency-text heuristics.
- Result: that raw-column exhaustion claim is also superseded for `outputs/subaward_relationships_scored.csv`. A direct raw-relationship pass on 2026-05-30 reviewed and closed five fresh ICE relationship families there: `VARIQ / 70CTD021FR0000002`, `SEV1TECH / 70CDCR20FR0000046`, `HARMONIA / 70CTD021FR0000226`, `PBCI-PKS JV / 70CMSW25C00000020`, and `CACI NSS / 70CMSD20FR0000219`. `outputs/subaward_candidates_for_public_corroboration.csv` and `outputs/master_candidates.csv` still remain exhausted at their recorded ICE cursors; `outputs/public_only_next_highergov_candidate_list.csv` still contains only stale ruled-out watchlist names; and `outputs/core_review/high_priority_review_candidates.csv` remains empty.
- Required HigherGov retries for `Corrections`, `Amivero`, `GDIT`, `Amergis`, and `InGenesis` again failed with DNS resolution at `api.highergov.com` (`curl` code `6`), so HigherGov silence remains unavailable rather than negative evidence.
- Queue state remains exhausted. Resume only on a new exact-trigger public bridge document for one of those five lanes or on regenerated source files that add a fresh ICE row with an already-identifiable public claim packet.
- 2026-05-30 post-Serco prime-tranche correction:
- The stale exhausted-prime note after `SERCO INC / 70CDCR25FR0000119` is superseded. The next bounded prime tranche still contained fresh ICE rows.
- After excluding already-capped detention/operator families, already-closed or `not_cold` repeats, and sub-`$50k` microbuy-like `ENPROVERA CORP / 70CDCR26FR0000013`, the next fresh five ICE prime survivors were `FRAUD INC / 70CDCR26FR0000014`, `AI SOLUTIONS 87 LLC / 70CDCR26FR0000015`, `GRAVITAS PROFESSIONAL SERVICES, LLC / 70CDCR26FR0000016`, `GSS - GOVERNMENT SUPPORT SERVICES LLC / 70CDCR26FR0000018`, and `BLUEHAWK LLC / 70CDCR26FR0000019`.
- All five closed without elevation. Public records reduced them to one-offer or thin-footprint `561611 / R799` detention-compliance support orders with no public J&A/SSJ/LSJ, order-level SOW/PWS, mod narrative, teaming/subaward packet, pricing packet, facility/site list, or regulated-capability contradiction.
- Required HigherGov API retries were attempted for all five fresh PIIDs, their parent identifiers, and their awardee UEIs, including `document/` endpoint probes. Every attempted `contract/`, `idv/`, `opportunity/`, `document/`, `awardee/`, and `subcontract/` probe again failed with DNS resolution at `api.highergov.com`, so HigherGov silence remained unavailable rather than negative evidence.
- The bounded prime cursor now resumes after `BLUEHAWK LLC / 70CDCR26FR0000019 / CONT_AWD_70CDCR26FR0000019_7012_70CDCR26D00000013_7012`; current-file `outputs/subaward_candidates_for_public_corroboration.csv` ICE rows remain exhausted after `DELOITTE CONSULTING LLP -> 4IMPRINT INC / 70CMSD25FR0000022`; and current-file `outputs/master_candidates.csv` residual normalization remains exhausted after `VISTRA COMMUNICATIONS, LLC -> TENICA AND ASSOCIATES LLC / 70CMSW20C00000004 / relationship-1eb029610dea`.
- Queue state is not fully exhausted. The next productive pass should resume the bounded prime tranche at the next fresh survivor after `BLUEHAWK`, currently `NATIONAL PROTECTIVE SERVICES, LLC / 70CDCR26FR0000022`, while still monitoring the exact-trigger lanes `Corrections`, `Amivero`, `GDIT`, `Amergis`, and `InGenesis`.
- 2026-05-30 raw-relationship continuation after `PBCI-PKS JV LLC -> ATLANTIC PACIFIC STANDARD LLC`:
- The earlier same-day `generated_0` / exhausted-state conclusion was again superseded. The direct raw `outputs/subaward_relationships_scored.csv` file still contained fresh ICE relationship families once the review filtered on `prime_award_awarding_sub_agency_name == U.S. IMMIGRATION AND CUSTOMS ENFORCEMENT` and normalized out already-closed sibling rows.
- Five fresh ICE relationship families then closed without elevation: `PERSPECTA ENTERPRISE SOLUTIONS LLC -> SIMPLE TECHNOLOGY SOLUTIONS INC. / 70CTD021FR0000204`, `ACCENTURE FEDERAL SERVICES LLC -> CLEARFOCUS TECHNOLOGIES LLC / PHOENIX DATA SECURITY INC. / 70CTD021FR0000232`, `ACCENTURE FEDERAL SERVICES LLC -> TANGENT TECHNOLOGIES LLC / HSCETC16F00019`, `THE MITRE CORPORATION -> DELL FEDERAL SYSTEMS L.P / 70CMSD24FR0000114; 70CMSD22FR0000193`, and `CHENEGA MISSION OPERATIONS, LLC -> SUNBELT RENTALS, INC / 70CMSW24C00000001`.
- Result: no Ardent-style contradiction emerged. `PERSPECTA` and both `ACCENTURE` orders reduced to ordinary disclosed IT/cyber support teaming without a public same-order self-performance, pricing, or same-system security claim packet; `MITRE -> DELL` reduced to ordinary visible product/support roles under MITRE-led ICE support orders; and `CHENEGA -> SUNBELT` reduced to a benign `$100k` high-security fence-rental support line under an `8(a)` facilities O&M order.
- Required HigherGov API retries were attempted for all five fresh PIIDs, parent identifiers where present, prime UEIs, and available subawardee UEIs, including `document/` endpoint probes. Every attempted `contract/`, `idv/`, `opportunity/`, `document/`, `awardee/`, and `subcontract/` probe again failed with DNS resolution at `api.highergov.com`, so HigherGov silence remained unavailable rather than negative evidence.
- Current queue state: still no active contradiction-grade lane, but the raw relationship tranche is not exhausted. The next bounded raw relationship cursor now resumes after `CHENEGA MISSION OPERATIONS, LLC -> SUNBELT RENTALS, INC / 70CMSW24C00000001`; exact-trigger monitoring for `Corrections`, `Amivero`, `GDIT`, `Amergis`, and `InGenesis` remains secondary until that relationship tranche is exhausted again.
