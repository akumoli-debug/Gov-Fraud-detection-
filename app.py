#!/usr/bin/env python3
"""Public Corroboration Review Dashboard.

Streamlit UI for reviewing public-source triage results produced by the
public corroboration workflow.  This is a public-source anomaly triage tool;
it does not determine fraud or wrongdoing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

# ── File paths ────────────────────────────────────────────────────────────────
# Support both the task-spec paths and the pipeline's actual output names.

OUTPUTS = Path("outputs")

_CANDIDATE_PATHS = [
    OUTPUTS / "candidate_public_scores.csv",
    OUTPUTS / "public_corroboration_enriched.csv",
    OUTPUTS / "public_corroboration_worklist.csv",
    OUTPUTS / "master_candidates.csv",
]
_EVIDENCE_DIR = OUTPUTS / "evidence"               # task-spec: *.json per candidate
_EVIDENCE_JSONL = OUTPUTS / "public_corroboration_evidence.jsonl"   # actual pipeline output
_DOSSIER_DIRS = [OUTPUTS / "dossiers", OUTPUTS / "public_corroboration_memos"]

# ── Source-status metadata ────────────────────────────────────────────────────

SOURCE_COLS = [
    "sam_status",
    "usaspending_status",
    "opencorporates_status",
    "courtlistener_status",
    "gao_status",
    "oversight_status",
    "website_status",
    "wayback_status",
    "address_check_status",
]
SOURCE_LABELS = {
    "sam_status": "SAM.gov",
    "usaspending_status": "USASpending",
    "opencorporates_status": "OpenCorporates",
    "courtlistener_status": "CourtListener",
    "gao_status": "GAO",
    "oversight_status": "Oversight.gov",
    "website_status": "Web search",
    "wayback_status": "Wayback Machine",
    "address_check_status": "Address check",
}

LIVE_STATUS = "checked"
OFFLINE_STATUSES = {"offline_search_url_generated", "checked_local_worklist"}
MISSING_KEY_STATUS = "not_checked_missing_api_key"

EVIDENCE_GRADE_LABELS = {
    "CONTRACT_DATA_ONLY_REQUIRES_PUBLIC_CORROBORATION": "Contract data only",
    "PUBLIC_PLACEHOLDER_PARTIALLY_FILLED_REQUIRES_REVIEW": "Partially corroborated",
    "PUBLIC_CORROBORATED_AND_INNOCENT_EXPLANATIONS_TESTED": "Fully corroborated",
}

# ── Data loading ──────────────────────────────────────────────────────────────


@st.cache_data(show_spinner="Loading candidates…")
def load_candidates() -> tuple[pd.DataFrame | None, str]:
    for path in _CANDIDATE_PATHS:
        if path.exists():
            df = pd.read_csv(path, dtype="string", keep_default_na=False)
            return df, str(path)
    return None, ""


@st.cache_data(show_spinner="Loading evidence records…")
def load_evidence() -> dict[str, list[dict]]:
    records: dict[str, list[dict]] = {}

    # Per-candidate JSON files (task-spec layout)
    if _EVIDENCE_DIR.exists():
        for jf in sorted(_EVIDENCE_DIR.glob("*.json")):
            try:
                payload = json.loads(jf.read_text(encoding="utf-8"))
                items = payload if isinstance(payload, list) else [payload]
                for item in items:
                    cid = item.get("candidate_id", jf.stem)
                    records.setdefault(cid, []).append(item)
            except (json.JSONDecodeError, OSError):
                pass
        if records:
            return records

    # Fallback: single JSONL from the pipeline
    if _EVIDENCE_JSONL.exists():
        for line in _EVIDENCE_JSONL.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                cid = item.get("candidate_id", "")
                records.setdefault(cid, []).append(item)
            except json.JSONDecodeError:
                pass

    return records


@st.cache_data(show_spinner="Loading dossiers…")
def load_dossiers() -> dict[str, str]:
    for dossier_dir in _DOSSIER_DIRS:
        if dossier_dir.exists():
            files = list(dossier_dir.glob("*.md"))
            if files:
                return {f.stem: f.read_text(encoding="utf-8") for f in sorted(files)}
    return {}


# ── Small helpers ─────────────────────────────────────────────────────────────


def _s(val: object) -> str:
    """Strip and return str; treat pandas NA / literal 'nan' as empty."""
    text = str(val or "").strip()
    return "" if text in {"nan", "<NA>", "NA", "None"} else text


def _get(df: pd.DataFrame, *cols: str, default: str = "") -> pd.Series:
    """Return the first column found in df, or a Series of defaults."""
    for col in cols:
        if col in df.columns:
            return df[col]
    return pd.Series([default] * len(df), index=df.index, dtype="string")


def _source_counts(row: pd.Series) -> tuple[int, int, int]:
    """(live_checked, offline, missing_key) across SOURCE_COLS."""
    live = offline = missing = 0
    for col in SOURCE_COLS:
        v = _s(row.get(col, ""))
        if not v:
            continue
        if v == LIVE_STATUS:
            live += 1
        elif v in OFFLINE_STATUSES:
            offline += 1
        elif v == MISSING_KEY_STATUS:
            missing += 1
    return live, offline, missing


def _completeness_tag(row: pd.Series) -> str:
    live, offline, missing = _source_counts(row)
    total = live + offline + missing
    if total == 0:
        return "Not run"
    if live == total:
        return "All live"
    if live > 0:
        return f"{live}/{total} live"
    if missing > 0 and offline == 0:
        return "Keys missing"
    return "Offline only"


def _tier_chip(tier: str) -> str:
    t = _s(tier)
    if "Tier 1" in t:
        return "🟢 Tier 1"
    if "Tier 2" in t:
        return "🟡 Tier 2"
    if "Tier 3" in t:
        return "⚪ Tier 3"
    return t or "—"


def _status_icon(status: str) -> str:
    s = _s(status).lower()
    if s == "checked":
        return "✅ checked"
    if s.startswith("http_error"):
        return f"⚠️ {s}"
    if s in ("network_error", "timeout"):
        return f"🔴 {s}"
    if s == MISSING_KEY_STATUS:
        return "🔑 key missing"
    if s == "offline_search_url_generated":
        return "🔗 offline URL"
    if s.startswith("checked_local"):
        return "📋 local calc"
    return f"— {s}" if s else "—"


def _confidence_chip(conf: str) -> str:
    c = _s(conf).lower()
    return {"high": "🔵 high", "medium": "🟡 medium", "low": "🟠 low"}.get(c, "⚪ none")


def _grade_label(raw: str) -> str:
    return EVIDENCE_GRADE_LABELS.get(_s(raw), _s(raw) or "—")


def _next_step_cat(row: pd.Series) -> str:
    req = _s(row.get("analyst_review_required", "")).lower()
    before = _s(row.get("tier_before", ""))
    after = _s(row.get("tier_after_suggested", ""))
    if req == "yes":
        return "Analyst review required"
    if after and before and after != before:
        return "Tier change suggested"
    return "No change"


# ── Build display dataframe ───────────────────────────────────────────────────


def build_display(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    # Support both "candidate_id" (legacy) and "entity_name" (new engine) as the row key.
    out["candidate_id"] = _get(df, "candidate_id", "entity_name")
    out["entity_name"] = _get(df, "entity_name").map(_s)
    # "uei" (new engine) or "entity_uei" (legacy)
    out["uei"] = _get(df, "uei", "entity_uei").map(_s)
    out["pipeline_score"] = pd.to_numeric(
        _get(df, "anomaly_score"), errors="coerce"
    )
    # "composite_grade" (new engine) or "evidence_grade_current" (legacy)
    out["composite_grade"] = pd.to_numeric(
        _get(df, "composite_grade", "evidence_grade_current"), errors="coerce"
    )
    out["evidence_grade"] = _get(df, "evidence_grade_current").map(_grade_label)
    # New engine columns: recommended_label and recommended_next_step
    out["recommended_label"] = _get(df, "recommended_label").map(_s)
    out["recommended_next_step"] = _get(df, "recommended_next_step").map(_s)
    out["tier_suggested"] = _get(
        df, "tier_after_suggested", "current_tier"
    ).map(_tier_chip)
    out["next_step"] = df.apply(_next_step_cat, axis=1)
    out["analyst_confidence"] = _get(df, "analyst_review_required").map(
        lambda v: "Required" if _s(v).lower() == "yes"
        else ("Not required" if _s(v).lower() == "no" else "—")
    )
    out["source_completeness"] = df.apply(_completeness_tag, axis=1)
    out["incomplete_sources"] = df.apply(
        lambda row: sum(
            1 for col in SOURCE_COLS
            if _s(row.get(col, "")) and _s(row.get(col, "")) != LIVE_STATUS
        ),
        axis=1,
    )
    return out


# ── Detail view ───────────────────────────────────────────────────────────────


def _render_detail(
    row: pd.Series,
    evidence: list[dict],
    dossier: str | None,
) -> None:
    entity = _s(row.get("entity_name", "")) or _s(row.get("candidate_id", ""))
    st.subheader(f"Detail — {entity}")

    tab_overview, tab_sources, tab_explanations, tab_dossier = st.tabs(
        ["Overview", "Source Evidence", "Explanations & Risks", "Dossier"]
    )

    # ── Overview tab ──────────────────────────────────────────────────────────
    with tab_overview:
        col_left, col_right = st.columns([3, 2])

        with col_left:
            st.markdown("**Why surfaced by contract-data pipeline**")
            st.write(_s(row.get("why_flagged_plain_english", "")) or "—")

            flag_groups = _s(row.get("flag_groups_hit", ""))
            if flag_groups:
                st.markdown("**Risk indicators (flag groups)**")
                for g in flag_groups.split(";"):
                    g = g.strip()
                    if g:
                        st.markdown(f"- {g}")

            st.markdown("**Evidence grade (current)**")
            st.write(_grade_label(_s(row.get("evidence_grade_current", ""))))

            before = _s(row.get("tier_before", "")) or _s(row.get("current_tier", ""))
            after = _s(row.get("tier_after_suggested", "")) or before
            st.markdown("**Review priority tier — before / suggested after**")
            st.write(f"{_tier_chip(before)}  →  {_tier_chip(after)}")

            rationale = _s(row.get("tier_change_rationale", ""))
            if rationale:
                st.markdown("**Tier rationale**")
                st.write(rationale)

            confirm = _s(row.get("public_records_confirm", ""))
            if confirm and "No independent" not in confirm:
                st.markdown("**Public records confirm**")
                st.success(confirm[:600])

            disconfirm = _s(row.get("public_records_do_not_confirm", ""))
            if disconfirm:
                st.markdown("**Public records do not confirm**")
                st.info(disconfirm[:600])

            unresolved = _s(row.get("unresolved_questions", ""))
            if unresolved:
                st.markdown("**Unresolved questions**")
                for q in unresolved.split(";"):
                    q = q.strip()
                    if q:
                        st.markdown(f"- {q}")

        with col_right:
            st.markdown("**Source status**")
            for col in SOURCE_COLS:
                label = SOURCE_LABELS.get(col, col)
                v = _s(row.get(col, ""))
                st.write(f"{label}: {_status_icon(v) if v else '— not run'}")

            if _s(row.get("analyst_review_required", "")).lower() == "yes":
                st.warning("Analyst review required before any tier change.")

    # ── Source evidence tab ───────────────────────────────────────────────────
    with tab_sources:
        if not evidence:
            st.info(
                "No evidence records found for this candidate. "
                "Evidence records are written to `outputs/evidence/` or "
                "`outputs/public_corroboration_evidence.jsonl`."
            )
        else:
            by_source: dict[str, list[dict]] = {}
            for ev in evidence:
                sn = ev.get("source_name", "Unknown")
                by_source.setdefault(sn, []).append(ev)

            for source_name, recs in by_source.items():
                n_matched = sum(1 for r in recs if r.get("matched"))
                hdr_icon = "✅" if n_matched else "—"
                with st.expander(
                    f"{hdr_icon} {source_name} — {len(recs)} record(s), {n_matched} matched",
                    expanded=(n_matched > 0),
                ):
                    for r in recs:
                        c1, c2, c3, c4 = st.columns([2, 2, 2, 2])
                        c1.caption(f"Status: {_status_icon(r.get('status', ''))}")
                        c2.caption(f"Match: {'✅ yes' if r.get('matched') else '❌ no'}")
                        c3.caption(f"Confidence: {_confidence_chip(r.get('confidence', ''))}")
                        c4.caption(str(r.get("evidence_type", "")))

                        title = str(r.get("title", "")).strip()
                        snippet = str(r.get("snippet", "")).strip()
                        url = str(r.get("url", "")).strip()
                        notes = str(r.get("notes", "")).strip()
                        query = str(r.get("query", "")).strip()

                        if title:
                            st.write(f"**{title}**")
                        if snippet:
                            st.write(snippet[:500])
                        if url:
                            st.write(f"[Open source ↗]({url})")
                        if notes:
                            st.caption(notes)
                        if query:
                            st.caption(f"Query: {query}")
                        st.divider()

    # ── Explanations tab ──────────────────────────────────────────────────────
    with tab_explanations:
        possible = _s(row.get("possible_innocent_explanations", ""))
        if possible:
            st.markdown("**Possible innocent explanations**")
            for ex in possible.split(";"):
                ex = ex.strip()
                if ex:
                    st.markdown(f"- {ex}")

        tested_raw = _s(row.get("innocent_explanations_tested", ""))
        if tested_raw.startswith("["):
            try:
                tested = json.loads(tested_raw)
                if tested:
                    st.markdown("**Innocent explanations — test status**")
                    for item in tested:
                        expl = item.get("explanation", "")
                        is_tested = bool(item.get("tested", False))
                        supporting = str(item.get("supporting_evidence", "")).strip()
                        contradicting = str(item.get("contradicting_evidence", "")).strip()
                        is_unresolved = bool(item.get("unresolved", False))

                        if is_unresolved:
                            badge = "❓ unresolved"
                        elif is_tested:
                            badge = "🔲 tested"
                        else:
                            badge = "⬜ not tested"

                        with st.expander(f"{badge}: {expl}", expanded=False):
                            if supporting:
                                st.write(f"Supporting: {supporting}")
                            if contradicting:
                                st.write(f"Contradicting: {contradicting}")
                            if not supporting and not contradicting:
                                st.caption("No supporting or contradicting evidence recorded.")
            except (json.JSONDecodeError, TypeError):
                if tested_raw:
                    st.write(tested_raw[:800])

        fp_risk = _s(row.get("false_positive_risk", ""))
        if fp_risk:
            st.markdown("**False-positive risk / what requires non-public agency data**")
            st.write(fp_risk)

        not_public = _s(row.get("recommended_public_checks", ""))
        if not_public:
            st.markdown("**Recommended public checks**")
            for check in not_public.split(";"):
                check = check.strip()
                if check:
                    st.markdown(f"- {check}")

    # ── Dossier tab ───────────────────────────────────────────────────────────
    with tab_dossier:
        if dossier:
            st.markdown(dossier)
        else:
            cid = _s(row.get("candidate_id", ""))
            st.info(
                f"No dossier found for `{cid}`.\n\n"
                "Dossiers are written to `outputs/public_corroboration_memos/` "
                "(or `outputs/dossiers/`) when the public corroboration workflow runs."
            )


# ── Main ──────────────────────────────────────────────────────────────────────


def main() -> None:
    st.set_page_config(
        page_title="Public Corroboration Review",
        page_icon="🔎",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.title("🔎 Public Corroboration Review Dashboard")
    st.caption(
        "Public-source triage only — this dashboard surfaces review priorities and "
        "evidence grades, not fraud determinations. Every candidate requires analyst "
        "corroboration with public records before any escalation or tier change."
    )

    raw_df, loaded_from = load_candidates()
    evidence_map = load_evidence()
    dossiers = load_dossiers()

    # ── No-data state ─────────────────────────────────────────────────────────
    if raw_df is None or raw_df.empty:
        st.warning("No candidate data found in `outputs/`.")
        st.markdown(
            """
**Expected input files** (at least one must exist):

| File | Description |
|------|-------------|
| `outputs/candidate_public_scores.csv` | Primary scored candidates file |
| `outputs/public_corroboration_enriched.csv` | Output of the public corroboration workflow |
| `outputs/public_corroboration_worklist.csv` | Worklist built from the pipeline |
| `outputs/master_candidates.csv` | Merged pipeline candidates |

---

**To generate these files**, run the full pipeline from the repository root:

```bash
# Step 1 — subaward and prime triage
python3 workflows/run_subaward_network_triage.py --raw-dir data/raw --output-dir outputs
python3 workflows/run_prime_award_triage.py       --raw-dir data/raw --output-dir outputs

# Step 2 — merge into the public corroboration worklist
python3 workflows/build_public_corroboration_worklist.py

# Step 3 — run public-source corroboration
python3 workflows/run_public_corroboration.py \\
  --worklist outputs/public_corroboration_worklist.csv \\
  --output-dir outputs \\
  --limit 50
```

For an **offline dry run** (generates source URLs without live API calls):

```bash
python3 workflows/run_public_corroboration.py \\
  --worklist outputs/public_corroboration_worklist.csv \\
  --output-dir outputs \\
  --limit 50 \\
  --offline
```

Configure optional API keys for live source checks:
`SAM_API_KEY`, `HIGHERGOV_API_KEY`, `OPENCORPORATES_API_KEY`, `GOOGLE_MAPS_API_KEY`,
`SERPAPI_API_KEY` or `GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_ID`, `COURTLISTENER_API_KEY`
"""
        )
        return

    display_df = build_display(raw_df)

    # ── Sidebar ───────────────────────────────────────────────────────────────
    with st.sidebar:
        st.markdown(f"**Loaded from:** `{loaded_from}`")
        st.markdown(f"{len(raw_df):,} candidates · {len(evidence_map):,} evidence bundles · {len(dossiers):,} dossiers")
        st.divider()

        search = st.text_input("🔍 Search entity name or UEI", "")

        all_grades = sorted(display_df["evidence_grade"].dropna().unique().tolist())
        sel_grades = st.multiselect("Evidence grade", all_grades)

        all_tiers = sorted(display_df["tier_suggested"].dropna().unique().tolist())
        sel_tiers = st.multiselect("Recommended label (tier)", all_tiers)

        all_steps = sorted(display_df["next_step"].dropna().unique().tolist())
        sel_steps = st.multiselect("Recommended next step", all_steps)

        all_comp = sorted(display_df["source_completeness"].dropna().unique().tolist())
        sel_comp = st.multiselect("Source completeness", all_comp)

        st.divider()
        sort_col = st.selectbox(
            "Sort table by",
            ["pipeline_score", "incomplete_sources", "entity_name"],
            index=0,
        )
        sort_asc = st.checkbox("Ascending", value=False)

    # ── Apply filters ─────────────────────────────────────────────────────────
    mask = pd.Series(True, index=display_df.index)

    if search:
        q = search.lower()
        mask &= (
            display_df["entity_name"].str.lower().str.contains(q, na=False)
            | display_df["uei"].str.lower().str.contains(q, na=False)
        )
    if sel_grades:
        mask &= display_df["evidence_grade"].isin(sel_grades)
    if sel_tiers:
        mask &= display_df["tier_suggested"].isin(sel_tiers)
    if sel_steps:
        mask &= display_df["next_step"].isin(sel_steps)
    if sel_comp:
        mask &= display_df["source_completeness"].isin(sel_comp)

    # Sort using the pre-filter indices so raw_df stays aligned
    sort_order = (
        display_df[mask]
        .sort_values(sort_col, ascending=sort_asc)
        .index
    )
    filtered_display = display_df.loc[sort_order].reset_index(drop=True)
    filtered_raw = raw_df.loc[sort_order].reset_index(drop=True)
    filtered_display.insert(0, "rank", range(1, len(filtered_display) + 1))

    # ── Metrics ───────────────────────────────────────────────────────────────
    n_total = len(filtered_display)
    n_tier_high = filtered_display["tier_suggested"].str.contains(
        "Tier 1|Tier 2", na=False, regex=True
    ).sum()
    n_analyst = (filtered_display["analyst_confidence"] == "Required").sum()
    n_all_live = (filtered_display["source_completeness"] == "All live").sum()

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Candidates shown", f"{n_total:,}")
    m2.metric("Tier 2+ suggested", f"{n_tier_high:,}")
    m3.metric("Analyst review required", f"{n_analyst:,}")
    m4.metric("All sources live-checked", f"{n_all_live:,}")

    st.divider()

    # ── Export ────────────────────────────────────────────────────────────────
    st.download_button(
        "⬇️ Export filtered candidates to CSV",
        data=filtered_raw.to_csv(index=False).encode("utf-8"),
        file_name="filtered_candidates.csv",
        mime="text/csv",
    )

    # ── Candidate table ───────────────────────────────────────────────────────
    TABLE_COLS = [
        "rank",
        "entity_name",
        "uei",
        "pipeline_score",
        "evidence_grade",
        "tier_suggested",
        "next_step",
        "analyst_confidence",
        "source_completeness",
        "incomplete_sources",
    ]

    event = st.dataframe(
        filtered_display[TABLE_COLS],
        use_container_width=True,
        hide_index=True,
        selection_mode="single-row",
        on_select="rerun",
        key="candidate_table",
        column_config={
            "rank": st.column_config.NumberColumn("Rank", width="small"),
            "entity_name": st.column_config.TextColumn("Entity name", width="large"),
            "uei": st.column_config.TextColumn("UEI", width="medium"),
            "pipeline_score": st.column_config.NumberColumn(
                "Pipeline score", format="%d", width="small"
            ),
            "evidence_grade": st.column_config.TextColumn("Evidence grade", width="medium"),
            "tier_suggested": st.column_config.TextColumn("Tier suggested", width="medium"),
            "next_step": st.column_config.TextColumn("Recommended next step", width="medium"),
            "analyst_confidence": st.column_config.TextColumn(
                "Analyst confidence", width="small"
            ),
            "source_completeness": st.column_config.TextColumn(
                "Source completeness", width="small"
            ),
            "incomplete_sources": st.column_config.NumberColumn(
                "Incomplete sources", width="small"
            ),
        },
    )

    # ── Detail view ───────────────────────────────────────────────────────────
    selected_rows: list[int] = (
        event.selection.rows
        if event and hasattr(event, "selection") and event.selection
        else []
    )
    if selected_rows:
        idx = selected_rows[0]
        raw_row = filtered_raw.iloc[idx]
        cid = _s(raw_row.get("candidate_id", ""))
        st.divider()
        _render_detail(
            raw_row,
            evidence=evidence_map.get(cid, []),
            dossier=dossiers.get(cid),
        )
    else:
        st.caption("↑ Select a row to view candidate detail, source evidence, and dossier.")


if __name__ == "__main__":
    main()
