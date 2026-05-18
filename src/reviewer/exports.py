"""Write reviewer outputs: queue CSV, summary MD, index JSON, run manifest, packets."""

from __future__ import annotations

import csv
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from .models import ReviewCandidate
from .packet_builder import build_packet
from .safety import check as safety_check

logger = logging.getLogger(__name__)

_QUEUE_COLUMNS = [
    "priority_rank",
    "candidate_id",
    "entity_name",
    "uei",
    "candidate_type",
    "review_bucket",
    "review_status",
    "priority_score",
    "anomaly_score",
    "current_tier",
    "tier_after_suggested",
    "external_corroboration_found",
    "strongest_corroboration_scope",
    "tier2_eligible_evidence_count",
    "exact_award_match_found",
    "relationship_match_found",
    "anomaly_context_match_found",
    "checked_source_count",
    "matched_source_count",
    "false_positive_risk",
    "benign_explanation_supported",
    "recommended_label",
    "recommended_next_step",
    "packet_path",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rc_to_queue_row(rc: ReviewCandidate, rank: int) -> dict[str, Any]:
    return {
        "priority_rank": rank,
        "candidate_id": rc.candidate_id,
        "entity_name": rc.entity_name,
        "uei": rc.uei,
        "candidate_type": rc.candidate_type,
        "review_bucket": rc.review_bucket,
        "review_status": rc.review_status,
        "priority_score": rc.priority_score,
        "anomaly_score": rc.anomaly_score,
        "current_tier": rc.current_tier,
        "tier_after_suggested": rc.tier_after_suggested,
        "external_corroboration_found": rc.external_corroboration_found,
        "strongest_corroboration_scope": rc.strongest_corroboration_scope,
        "tier2_eligible_evidence_count": rc.tier2_eligible_evidence_count,
        "exact_award_match_found": rc.exact_award_match_found,
        "relationship_match_found": rc.relationship_match_found,
        "anomaly_context_match_found": rc.anomaly_context_match_found,
        "checked_source_count": rc.checked_source_count,
        "matched_source_count": rc.matched_source_count,
        "false_positive_risk": rc.false_positive_risk,
        "benign_explanation_supported": rc.benign_explanation_supported,
        "recommended_label": rc.recommended_label,
        "recommended_next_step": rc.recommended_next_step,
        "packet_path": rc.packet_path,
    }


def write_reviewer_queue(candidates: list[ReviewCandidate], output_dir: str) -> str:
    path = os.path.join(output_dir, "reviewer_queue.csv")
    sorted_candidates = sorted(candidates, key=lambda c: c.priority_score, reverse=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_QUEUE_COLUMNS)
        writer.writeheader()
        for rank, rc in enumerate(sorted_candidates, start=1):
            writer.writerow(_rc_to_queue_row(rc, rank))
    logger.info("Wrote reviewer queue: %s (%d rows)", path, len(candidates))
    return path


def write_reviewer_packets(
    candidates: list[ReviewCandidate],
    output_dir: str,
    strict_safety: bool = False,
) -> dict[str, str]:
    """Write one Markdown packet per candidate. Returns {candidate_id: path}."""
    packets_dir = os.path.join(output_dir, "packets")
    os.makedirs(packets_dir, exist_ok=True)
    paths: dict[str, str] = {}
    for rc in candidates:
        safe_id = rc.candidate_id.replace("/", "_").replace(" ", "_")[:80]
        fname = f"{safe_id}.md"
        path = os.path.join(packets_dir, fname)
        try:
            content = build_packet(rc, strict_safety=strict_safety)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content)
            rc.packet_path = os.path.relpath(path, output_dir)
            paths[rc.candidate_id] = path
        except Exception as exc:
            logger.warning("Failed to write packet for %s: %s", rc.candidate_id, exc)
    logger.info("Wrote %d reviewer packets to %s", len(paths), packets_dir)
    return paths


def write_reviewer_summary(
    candidates: list[ReviewCandidate],
    output_dir: str,
    run_meta: dict[str, Any],
    strict_safety: bool = False,
) -> str:
    bucket_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    for rc in candidates:
        bucket_counts[rc.review_bucket] = bucket_counts.get(rc.review_bucket, 0) + 1
        status_counts[rc.review_status] = status_counts.get(rc.review_status, 0) + 1

    tier2_ready = bucket_counts.get("tier2_ready", 0)
    tier3_corr = bucket_counts.get("tier3_corroborated", 0)
    tier3_only = bucket_counts.get("tier3_contract_only", 0)
    low_pri = bucket_counts.get("low_priority", 0)
    total = len(candidates)

    lines = [
        "# Automatic Reviewer Summary",
        "",
        f"**Run timestamp:** {run_meta.get('run_at', _utc_now())}",
        f"**Input directory:** {run_meta.get('input_dir', '—')}",
        f"**Total candidates reviewed:** {total}",
        "",
        "## Bucket Distribution",
        "",
        f"| Bucket | Count |",
        f"|--------|-------|",
        f"| Tier-2 ready | {tier2_ready} |",
        f"| Tier-3 corroborated | {tier3_corr} |",
        f"| Tier-3 contract-only | {tier3_only} |",
        f"| Low priority | {low_pri} |",
        "",
        "## Review Status Distribution",
        "",
        f"| Status | Count |",
        f"|--------|-------|",
    ]
    for status, count in sorted(status_counts.items()):
        lines.append(f"| {status} | {count} |")

    lines += [
        "",
        "## Top 10 by Priority",
        "",
        "| Rank | Candidate ID | Entity | Bucket | Priority |",
        "|------|-------------|--------|--------|----------|",
    ]
    sorted_cands = sorted(candidates, key=lambda c: c.priority_score, reverse=True)
    for rank, rc in enumerate(sorted_cands[:10], start=1):
        lines.append(
            f"| {rank} | {rc.candidate_id} | {rc.entity_name[:40]} | {rc.review_bucket} | {rc.priority_score:.4f} |"
        )

    lines += [
        "",
        "---",
        "",
        "_This summary is a public-source risk indicator produced by an automated review layer. "
        "It does not establish or imply fault or liability on the part of any entity. "
        "All findings require independent analyst review before any action is taken._",
        "",
    ]

    text = "\n".join(lines)
    safety_check(text, strict=strict_safety, context="reviewer_summary")

    path = os.path.join(output_dir, "reviewer_summary.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    logger.info("Wrote reviewer summary: %s", path)
    return path


def write_reviewer_index(
    candidates: list[ReviewCandidate],
    output_dir: str,
    run_meta: dict[str, Any],
) -> str:
    index = {
        "run_at": run_meta.get("run_at", _utc_now()),
        "input_dir": run_meta.get("input_dir", ""),
        "total": len(candidates),
        "candidates": [
            {
                "candidate_id": rc.candidate_id,
                "entity_name": rc.entity_name,
                "review_bucket": rc.review_bucket,
                "review_status": rc.review_status,
                "priority_score": rc.priority_score,
                "packet_path": rc.packet_path,
            }
            for rc in sorted(candidates, key=lambda c: c.priority_score, reverse=True)
        ],
    }
    path = os.path.join(output_dir, "reviewer_index.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=2)
    logger.info("Wrote reviewer index: %s", path)
    return path


def write_run_manifest(
    output_dir: str,
    run_meta: dict[str, Any],
    paths: dict[str, str],
) -> str:
    manifest = {
        **run_meta,
        "outputs": paths,
        "written_at": _utc_now(),
    }
    path = os.path.join(output_dir, "run_manifest.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    logger.info("Wrote run manifest: %s", path)
    return path


def write_all(
    candidates: list[ReviewCandidate],
    output_dir: str,
    run_meta: dict[str, Any],
    strict_safety: bool = False,
) -> dict[str, str]:
    """Write all reviewer outputs. Returns dict of {artifact_name: path}."""
    os.makedirs(output_dir, exist_ok=True)

    # Packets must be written first so packet_path is populated before queue/index.
    write_reviewer_packets(candidates, output_dir, strict_safety=strict_safety)

    queue_path = write_reviewer_queue(candidates, output_dir)
    summary_path = write_reviewer_summary(candidates, output_dir, run_meta, strict_safety=strict_safety)
    index_path = write_reviewer_index(candidates, output_dir, run_meta)

    paths = {
        "reviewer_queue": queue_path,
        "reviewer_summary": summary_path,
        "reviewer_index": index_path,
    }
    manifest_path = write_run_manifest(output_dir, run_meta, paths)
    paths["run_manifest"] = manifest_path
    return paths
