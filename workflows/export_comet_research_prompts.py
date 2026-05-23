#!/usr/bin/env python3
"""Export Comet-ready research prompts for procurement-integrity candidates.

This workflow does not call any external API. It reads the fluid-pipeline
final_candidates.csv (and the case-packet JSONs where available) and writes
self-contained research prompts that a human can run inside Comet. Each
prompt asks Comet to return structured, cited JSON evidence which the
ingestion workflow then merges back into the conviction review.

Default focus: any candidate whose final_queue belongs to the unresolved /
elevated review tiers. Use --names to override with a comma-separated list
of prime names.

Outputs:
  outputs/fluid_review/comet_research_prompts.md
  outputs/fluid_review/comet_research_tasks.csv
  outputs/fluid_review/comet_evidence_template.jsonl
  outputs/fluid_review/comet_evidence_template.csv
  outputs/fluid_review/comet_task_pack_for_user.md
  outputs/fluid_review/comet_empty_filled_file.jsonl
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DISCLAIMER = (
    "These are public-source procurement-integrity review priorities. They are "
    "not fraud findings or conclusions of wrongdoing."
)

DEFAULT_INPUT = PROJECT_ROOT / "outputs" / "fluid_review" / "final_candidates.csv"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "outputs" / "fluid_review"
DEFAULT_CASE_PACKETS_DIR = PROJECT_ROOT / "outputs" / "fluid_review" / "case_packets"

DEFAULT_QUEUES = {
    "confirmed_public_record_gap",
    "agency_file_needed_not_publicly_confirmable",
    "public_gap_followup_needed",
    "elevated_public_concern_review",
    "high_public_record_concern_review",
    "public_record_contradiction_review_needed",
}

CLAIM_TYPES = [
    "award_linkage",
    "sam_registration",
    "capability_fit",
    "operating_footprint",
    "negative_search",
    "benign_explanation",
    "public_contradiction",
    "network_pattern",
]

SOURCE_QUALITIES = [
    "official",
    "high_quality_secondary",
    "company_source",
    "low_quality_secondary",
    "uncited",
]

TIERS = [
    "low_public_concern",
    "moderate_public_gap",
    "elevated_public_concern",
    "high_public_record_concern",
    "public_record_contradiction_review_needed",
]


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=DEFAULT_INPUT,
                   help="Path to final_candidates.csv")
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR,
                   help="Directory to write Comet prompts and templates")
    p.add_argument("--case-packets-dir", type=Path, default=DEFAULT_CASE_PACKETS_DIR,
                   help="Directory containing per-candidate case packets")
    p.add_argument("--names", type=str, default="",
                   help="Comma-separated list of prime names to override the default queue filter")
    p.add_argument("--queues", type=str, default="",
                   help="Comma-separated list of final_queue values to include (overrides defaults)")
    p.add_argument("--max-candidates", type=int, default=25,
                   help="Maximum number of candidates to include in the prompt set")
    return p.parse_args(argv)


def load_final_candidates(path: Path) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    with path.open() as f:
        for row in csv.DictReader(f):
            rows.append(row)
    return rows


def load_case_packet(case_dir: Path, candidate_id: str) -> Dict[str, Any]:
    p = case_dir / f"{candidate_id}.json"
    if not p.exists():
        return {}
    try:
        with p.open() as f:
            return json.load(f)
    except Exception:
        return {}


def pick_candidates(
    rows: List[Dict[str, str]],
    *,
    names_filter: List[str],
    queues_filter: set[str],
    max_candidates: int,
) -> List[Dict[str, str]]:
    selected: List[Dict[str, str]] = []
    seen: set[str] = set()
    name_match = {n.strip().lower() for n in names_filter if n.strip()}
    for row in rows:
        cid = row.get("candidate_id", "")
        if not cid or cid in seen:
            continue
        prime = (row.get("prime_name") or "").strip()
        queue = (row.get("final_queue") or "").strip()
        if name_match:
            if not any(n in prime.lower() for n in name_match):
                continue
        else:
            if queue not in queues_filter:
                continue
        selected.append(row)
        seen.add(cid)
        if len(selected) >= max_candidates:
            break
    return selected


def render_prompt(row: Dict[str, str], packet: Dict[str, Any]) -> str:
    cand = (packet.get("candidate") or {}) if packet else {}
    prime_name = row.get("prime_name", "")
    piid = row.get("matched_prime_piid", "")
    subagency = row.get("awarding_sub_agency", "")
    amount = row.get("amount_at_issue", "")
    naics = cand.get("naics_code", "")
    psc = cand.get("psc_code", "")
    extent = cand.get("extent_competed", "")
    offers = cand.get("number_of_offers_received", "")
    action_date = cand.get("action_date", "")
    address = " ".join(
        s for s in [
            cand.get("recipient_address_line_1", ""),
            cand.get("recipient_address_line_2", ""),
            cand.get("recipient_city_name", ""),
            cand.get("recipient_state_code", ""),
            cand.get("recipient_zip_4_code", ""),
        ] if s
    ).strip()
    uei = cand.get("prime_uei", "")
    candidate_id = row.get("candidate_id", "")

    schema = {
        "candidate_id": candidate_id,
        "prime_name": prime_name,
        "piid": piid,
        "evidence_items": [
            {
                "claim_type": "award_linkage|sam_registration|capability_fit|operating_footprint|negative_search|benign_explanation|public_contradiction|network_pattern",
                "source_title": "string",
                "source_url": "string (REQUIRED if cited; leave empty only if uncited)",
                "source_quality": "official|high_quality_secondary|company_source|low_quality_secondary|uncited",
                "finding": "string (one-sentence factual statement)",
                "supports_benign_explanation": "boolean",
                "raises_public_concern": "boolean",
                "is_public_contradiction": "boolean",
                "confidence": "low|medium|high",
            }
        ],
        "negative_searches_completed": [
            {
                "query": "string",
                "result": "no_relevant_hits|relevant_hit_found|not_checked",
                "notes": "string",
            }
        ],
        "bottom_line": "string (2-4 sentences)",
        "recommended_tier": "|".join(TIERS),
    }

    lines: List[str] = []
    lines.append(f"### Comet research task — {prime_name}")
    lines.append("")
    lines.append(f"_Candidate ID:_ `{candidate_id}`  ")
    lines.append(f"_Disclaimer:_ {DISCLAIMER}")
    lines.append("")
    lines.append("**Award identity**")
    lines.append(f"- Prime name: {prime_name}")
    if uei:
        lines.append(f"- UEI: {uei}")
    lines.append(f"- PIID: {piid}")
    lines.append(f"- Subagency: {subagency}")
    lines.append(f"- Amount at issue: ${amount}")
    if action_date:
        lines.append(f"- Action date: {action_date}")
    if naics or psc:
        lines.append(f"- NAICS/PSC: {naics} / {psc}")
    if extent:
        lines.append(f"- Extent competed: {extent} (offers received: {offers})")
    if address:
        lines.append(f"- Recipient address: {address}")
    lines.append("")
    lines.append("**You are a procurement-integrity research analyst. This is a public-source review only. Do not assert fraud, criminal conduct, or wrongdoing. Use phrases like 'public-source procurement-integrity review,' 'public evidence concern,' 'agency-file-needed,' and 'public-record gap.'**")
    lines.append("")
    lines.append("**Search goals — for each, return a cited evidence_item:**")
    lines.append(f"1. Confirm the award on USAspending: PIID `{piid}`, recipient `{prime_name}`, agency `{subagency}`, amount near ${amount}. Pull the official USAspending award page URL.")
    lines.append("2. Confirm SAM.gov entity registration for the vendor: active/inactive status, NAICS list, business types (8(a), Tribal, ANC, JV, SDVOSB, HUBZone, WOSB), registration date. Cite SAM.gov entity URL.")
    lines.append("3. Capability fit: visit the company website (if any), capability statement, listed services. Does the awarded scope match? Cite company URL and any specific page.")
    lines.append("4. Operating footprint: LinkedIn page, employee count signal, job postings, physical address signals (is the listed address a residence, CMRA/mailbox-chain, office building, or operational facility?). Cite each source.")
    lines.append("5. Benign-explanation testing: search for an 8(a) sole-source justification, ANC/Tribal pathway, SDVOSB/HUBZone set-aside, AbilityOne, utility, emergency procurement notice, incumbent/bridge contract, or other lawful FAR 6.302 / 19.8 authority that explains this award. Cite the official notice or rule URL.")
    lines.append("6. Network pattern: search USAspending and SAM for other DHS awards to the same UEI / entity / address. Cite the USAspending recipient page.")
    lines.append("")
    lines.append("**Negative searches — for each, return a negative_searches_completed entry:**")
    lines.append(f"- `\"{prime_name}\" site:oversight.gov`")
    lines.append(f"- `\"{prime_name}\" site:gao.gov protest`")
    lines.append(f"- `\"{prime_name}\" site:courtlistener.com`")
    lines.append(f"- `\"{prime_name}\" site:justice.gov`")
    lines.append(f"- `\"{prime_name}\" site:oig.dhs.gov`")
    lines.append(f"- `\"{prime_name}\" suspension OR debarment OR exclusion`")
    lines.append(f"- `\"{piid}\" protest`")
    lines.append(f"- `\"{piid}\" justification approval`")
    lines.append("")
    lines.append("**Required output schema (return one JSON object exactly matching this shape, no prose outside the JSON):**")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(schema, indent=2))
    lines.append("```")
    lines.append("")
    lines.append("**Rules:**")
    lines.append("- Every `evidence_item` SHOULD include a real, copy-pasteable `source_url`. If you cannot cite a URL, set `source_quality` to `uncited` and `confidence` to `low`. Uncited claims will not raise public concern.")
    lines.append("- Set `is_public_contradiction` only when a credible public source directly contradicts a fact in the award record (e.g., SAM lists a different NAICS, the company website is inactive, the address is a CMRA).")
    lines.append("- Do not produce conclusions of fraud, criminal conduct, or wrongdoing. Use procurement-integrity language only.")
    lines.append("- If the public record clearly supports a benign explanation, say so in `bottom_line` and recommend `low_public_concern` or `moderate_public_gap`.")
    lines.append("")
    return "\n".join(lines)


def make_template_row(row: Dict[str, str]) -> Dict[str, Any]:
    return {
        "candidate_id": row.get("candidate_id", ""),
        "prime_name": row.get("prime_name", ""),
        "piid": row.get("matched_prime_piid", ""),
        "evidence_items": [
            {
                "claim_type": "award_linkage",
                "source_title": "",
                "source_url": "",
                "source_quality": "official",
                "finding": "",
                "supports_benign_explanation": False,
                "raises_public_concern": False,
                "is_public_contradiction": False,
                "confidence": "medium",
            }
        ],
        "negative_searches_completed": [
            {"query": "", "result": "not_checked", "notes": ""}
        ],
        "bottom_line": "",
        "recommended_tier": "moderate_public_gap",
    }


def make_empty_filled_row(row: Dict[str, str]) -> Dict[str, Any]:
    return {
        "candidate_id": row.get("candidate_id", ""),
        "prime_name": row.get("prime_name", ""),
        "piid": row.get("matched_prime_piid", ""),
        "evidence_items": [],
        "negative_searches_completed": [],
        "bottom_line": "not_yet_filled",
        "recommended_tier": "not_yet_scored",
    }


def make_required_schema(row: Dict[str, str]) -> Dict[str, Any]:
    return {
        "candidate_id": row.get("candidate_id", ""),
        "prime_name": row.get("prime_name", ""),
        "piid": row.get("matched_prime_piid", ""),
        "evidence_items": [
            {
                "claim_type": "award_linkage|sam_registration|capability_fit|operating_footprint|negative_search|benign_explanation|public_contradiction|network_pattern",
                "source_title": "string",
                "source_url": "string; required for every factual claim",
                "source_quality": "official|high_quality_secondary|company_source|low_quality_secondary|uncited",
                "finding": "string; one factual sentence",
                "supports_benign_explanation": "boolean",
                "raises_public_concern": "boolean",
                "is_public_contradiction": "boolean",
                "confidence": "low|medium|high",
            }
        ],
        "negative_searches_completed": [
            {
                "query": "string",
                "result": "no_relevant_hits|relevant_hit_found|not_checked",
                "notes": "string",
            }
        ],
        "bottom_line": "string; 2-4 sentences in public-source procurement-integrity language",
        "recommended_tier": "|".join(TIERS),
    }


def render_task_pack_prompt(row: Dict[str, str], packet: Dict[str, Any]) -> str:
    cand = (packet.get("candidate") or {}) if packet else {}
    prime_name = row.get("prime_name", "")
    piid = row.get("matched_prime_piid", "")
    subagency = row.get("awarding_sub_agency", "")
    amount = row.get("amount_at_issue", "")
    final_queue = row.get("final_queue", "")
    candidate_id = row.get("candidate_id", "")
    naics = cand.get("naics_code", "")
    psc = cand.get("psc_code", "")
    extent = cand.get("extent_competed", "")
    offers = cand.get("number_of_offers_received", "")
    action_date = cand.get("action_date", "")
    uei = cand.get("prime_uei", "")
    address = " ".join(
        s for s in [
            cand.get("recipient_address_line_1", ""),
            cand.get("recipient_address_line_2", ""),
            cand.get("recipient_city_name", ""),
            cand.get("recipient_state_code", ""),
            cand.get("recipient_zip_4_code", ""),
        ] if s
    ).strip()

    lines: List[str] = []
    lines.append("You are completing a public-source procurement-integrity evidence review.")
    lines.append("Return only one valid JSON object. Do not wrap it in markdown fences.")
    lines.append("Every factual claim in evidence_items must have a source_url. If you cannot cite a URL, set source_quality to uncited, confidence to low, and do not use that item to raise public concern.")
    lines.append("Use only public-source procurement-integrity language. Do not make legal conclusions.")
    lines.append("")
    lines.append("Candidate:")
    lines.append(f"- candidate_id: {candidate_id}")
    lines.append(f"- prime_name: {prime_name}")
    if uei:
        lines.append(f"- UEI: {uei}")
    lines.append(f"- PIID: {piid}")
    lines.append(f"- awarding_sub_agency: {subagency}")
    lines.append(f"- amount_at_issue: {amount}")
    lines.append(f"- final_queue: {final_queue}")
    if action_date:
        lines.append(f"- action_date: {action_date}")
    if naics or psc:
        lines.append(f"- NAICS/PSC: {naics} / {psc}")
    if extent:
        lines.append(f"- extent_competed: {extent}; offers_received: {offers}")
    if address:
        lines.append(f"- recipient_address: {address}")
    lines.append("")
    lines.append("Research tasks:")
    lines.append(f"1. Confirm the award on USAspending for PIID {piid}, recipient {prime_name}, agency {subagency}, and amount near {amount}. Include the official USAspending award URL.")
    lines.append("2. Confirm SAM.gov entity registration: status, NAICS list, business types, registration timing, and any 8(a), Tribal, ANC, JV, SDVOSB, HUBZone, or WOSB indicator. Include the SAM.gov URL.")
    lines.append("3. Test capability fit using public company pages, capability statements, award descriptions, or past-performance references. Cite every source.")
    lines.append("4. Test operating footprint using public address records, company website, LinkedIn, jobs pages, and other cited public pages. Classify the address signal only if a cited source supports it.")
    lines.append("5. Search for a benign procurement pathway: 8(a) sole-source, Tribal/ANC authority, SDVOSB/HUBZone/WOSB set-aside, AbilityOne, utility, emergency procurement, bridge/incumbent context, or FAR 6.302 / FAR 19.8 support. Cite the rule, notice, or official source.")
    lines.append("6. Search USAspending and SAM for other DHS awards to the same UEI, entity, or address. Cite recipient/search result pages.")
    lines.append("")
    lines.append("Negative searches to complete and report:")
    lines.append(f"- \"{prime_name}\" site:oversight.gov")
    lines.append(f"- \"{prime_name}\" site:gao.gov protest")
    lines.append(f"- \"{prime_name}\" site:courtlistener.com")
    lines.append(f"- \"{prime_name}\" site:justice.gov")
    lines.append(f"- \"{prime_name}\" site:oig.dhs.gov")
    lines.append(f"- \"{prime_name}\" suspension OR debarment OR exclusion")
    lines.append(f"- \"{piid}\" protest")
    lines.append(f"- \"{piid}\" justification approval")
    lines.append("")
    lines.append("Use this exact JSON shape:")
    lines.append(json.dumps(make_required_schema(row), indent=2))
    return "\n".join(lines)


def write_outputs(
    output_dir: Path,
    selected: List[Dict[str, str]],
    case_packets_dir: Path,
) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    files: List[Path] = []

    # 1) Markdown prompts
    md_path = output_dir / "comet_research_prompts.md"
    parts: List[str] = []
    parts.append("# Comet research prompts — public-source procurement-integrity review")
    parts.append("")
    parts.append(f"_{DISCLAIMER}_")
    parts.append("")
    parts.append(
        "Run each task below inside Comet (or another browser agent). Each task is "
        "self-contained — paste the entire section into Comet. Comet should return "
        "one JSON object per candidate matching the schema printed at the bottom of "
        "each section. Append each returned JSON object as one line to "
        "`outputs/fluid_review/comet_evidence_filled.jsonl`, then run "
        "`workflows/ingest_comet_evidence.py`."
    )
    parts.append("")
    parts.append(f"**Number of tasks in this batch:** {len(selected)}")
    parts.append("")
    parts.append("---")
    parts.append("")
    for row in selected:
        packet = load_case_packet(case_packets_dir, row.get("candidate_id", ""))
        parts.append(render_prompt(row, packet))
        parts.append("---")
        parts.append("")
    md_path.write_text("\n".join(parts))
    files.append(md_path)

    # 2) Tasks CSV
    tasks_csv = output_dir / "comet_research_tasks.csv"
    with tasks_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "candidate_id", "prime_name", "piid", "subagency",
            "amount_at_issue", "prior_final_queue", "prior_final_fluid_score",
            "status", "assigned_to", "notes",
        ])
        for row in selected:
            w.writerow([
                row.get("candidate_id", ""),
                row.get("prime_name", ""),
                row.get("matched_prime_piid", ""),
                row.get("awarding_sub_agency", ""),
                row.get("amount_at_issue", ""),
                row.get("final_queue", ""),
                row.get("final_fluid_score", ""),
                "pending",
                "",
                "",
            ])
    files.append(tasks_csv)

    # 3) Evidence template JSONL (one stub per candidate)
    tmpl_jsonl = output_dir / "comet_evidence_template.jsonl"
    with tmpl_jsonl.open("w") as f:
        for row in selected:
            f.write(json.dumps(make_template_row(row)) + "\n")
    files.append(tmpl_jsonl)

    # 4) Evidence template CSV (flattened — one row per evidence_item)
    tmpl_csv = output_dir / "comet_evidence_template.csv"
    with tmpl_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "candidate_id", "prime_name", "piid",
            "claim_type", "source_title", "source_url", "source_quality",
            "finding", "supports_benign_explanation", "raises_public_concern",
            "is_public_contradiction", "confidence",
            "negative_search_query", "negative_search_result", "negative_search_notes",
            "bottom_line", "recommended_tier",
        ])
        for row in selected:
            w.writerow([
                row.get("candidate_id", ""),
                row.get("prime_name", ""),
                row.get("matched_prime_piid", ""),
                "award_linkage", "", "", "official", "",
                False, False, False, "medium",
                "", "not_checked", "",
                "", "moderate_public_gap",
            ])
    files.append(tmpl_csv)

    # 5) Codex-friendly user task pack with copy/paste prompts and schema.
    task_pack = output_dir / "comet_task_pack_for_user.md"
    pack: List[str] = []
    pack.append("# Codex-friendly Comet task pack")
    pack.append("")
    pack.append("Use one section per candidate. Paste the prompt into Comet, then append the returned JSON object as one line to `outputs/fluid_review/comet_evidence_filled.jsonl`.")
    pack.append("")
    pack.append("Reminder: return only valid JSON, no markdown fences. Every factual claim needs `source_url`; uncited claims must use `source_quality: \"uncited\"` and `confidence: \"low\"`.")
    pack.append("")
    for row in selected:
        packet = load_case_packet(case_packets_dir, row.get("candidate_id", ""))
        prime_name = row.get("prime_name", "")
        piid = row.get("matched_prime_piid", "")
        amount = row.get("amount_at_issue", "")
        final_queue = row.get("final_queue", "")
        pack.append(f"## {prime_name}")
        pack.append("")
        pack.append(f"- Candidate ID: `{row.get('candidate_id', '')}`")
        pack.append(f"- PIID: `{piid}`")
        pack.append(f"- Amount: `${amount}`")
        pack.append(f"- final_queue: `{final_queue}`")
        pack.append("")
        pack.append("### Copy-paste prompt for Comet")
        pack.append("")
        pack.append("```text")
        pack.append(render_task_pack_prompt(row, packet))
        pack.append("```")
        pack.append("")
        pack.append("### Required JSON schema")
        pack.append("")
        pack.append("```json")
        pack.append(json.dumps(make_required_schema(row), indent=2))
        pack.append("```")
        pack.append("")
    task_pack.write_text("\n".join(pack))
    files.append(task_pack)

    # 6) Blank filled-file scaffold. This is intentionally not scored evidence.
    empty_filled = output_dir / "comet_empty_filled_file.jsonl"
    with empty_filled.open("w") as f:
        for row in selected:
            f.write(json.dumps(make_empty_filled_row(row)) + "\n")
    files.append(empty_filled)

    return files


def main(argv: List[str] | None = None) -> int:
    args = parse_args(argv)

    if not args.input.exists():
        print(f"ERROR: input not found: {args.input}", file=sys.stderr)
        return 2

    rows = load_final_candidates(args.input)

    queues_filter = DEFAULT_QUEUES
    if args.queues.strip():
        queues_filter = {q.strip() for q in args.queues.split(",") if q.strip()}

    names_filter: List[str] = []
    if args.names.strip():
        names_filter = [n.strip() for n in args.names.split(",") if n.strip()]

    selected = pick_candidates(
        rows,
        names_filter=names_filter,
        queues_filter=queues_filter,
        max_candidates=args.max_candidates,
    )

    if not selected:
        print("No candidates matched the filter; nothing to export.", file=sys.stderr)
        return 1

    files = write_outputs(args.output_dir, selected, args.case_packets_dir)

    def _rel(p: Path) -> str:
        try:
            return str(p.relative_to(PROJECT_ROOT))
        except ValueError:
            return str(p)

    print(f"Selected {len(selected)} candidate(s) for Comet research.")
    for row in selected:
        print(f"  - {row.get('prime_name','')} | {row.get('matched_prime_piid','')} | queue={row.get('final_queue','')}")
    print()
    print("Files written:")
    for p in files:
        print(f"  {_rel(p)}")
    print()
    print(f"Comet prompts: {_rel(args.output_dir / 'comet_research_prompts.md')}")
    print(f"Evidence template: {_rel(args.output_dir / 'comet_evidence_template.jsonl')}")
    print(f"User task pack: {_rel(args.output_dir / 'comet_task_pack_for_user.md')}")
    print(f"Blank filled-file scaffold: {_rel(args.output_dir / 'comet_empty_filled_file.jsonl')}")
    print()
    print("Next: run each task in Comet, append each returned JSON object as one line")
    print("to outputs/fluid_review/comet_evidence_filled.jsonl, then:")
    print("  python3 workflows/ingest_comet_evidence.py \\")
    print("    --input outputs/fluid_review/comet_evidence_filled.jsonl")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
