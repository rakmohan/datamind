"""
DataMind — Streamlit portal.

Five tabs:
  Scan        trigger schema scans, watch progress, review diff
  Catalog     browse databases → schemas → tables → fields
  Definitions semantic search + bootstrap + accept LLM definitions
  Privacy     PII/PCI/PHI summary + HitL review queue
  Quality     quality scores with charts
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# ── Config ─────────────────────────────────────────────────────────────────────

API_BASE = os.getenv("DATAMIND_API_URL", "http://localhost:8010")
TIMEOUT  = 30.0

# ── HTTP helpers ───────────────────────────────────────────────────────────────

def _get(path: str, params: dict | None = None) -> Any:
    url = f"{API_BASE}{path}"
    try:
        r = httpx.get(url, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as exc:
        st.error(f"API error {exc.response.status_code}: {exc.response.text}")
        return None
    except httpx.RequestError as exc:
        st.error(f"Could not reach DataMind API at {API_BASE} — is it running? ({exc})")
        return None


def _post(path: str, params: dict | None = None, json_body: dict | None = None) -> Any:
    url = f"{API_BASE}{path}"
    try:
        r = httpx.post(url, params=params, json=json_body, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as exc:
        st.error(f"API error {exc.response.status_code}: {exc.response.text}")
        return None
    except httpx.RequestError as exc:
        st.error(f"Could not reach DataMind API at {API_BASE} ({exc})")
        return None


def _patch(path: str, json_body: dict, params: dict | None = None) -> Any:
    url = f"{API_BASE}{path}"
    try:
        r = httpx.patch(url, params=params, json=json_body, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except httpx.HTTPStatusError as exc:
        st.error(f"API error {exc.response.status_code}: {exc.response.text}")
        return None
    except httpx.RequestError as exc:
        st.error(f"Could not reach DataMind API at {API_BASE} ({exc})")
        return None


@st.cache_data(ttl=30)
def fetch_databases() -> list[dict]:
    return _get("/catalog") or []


# ── Privacy class colour map ───────────────────────────────────────────────────

_PC_COLOURS = {
    "PUBLIC":           "#4CAF50",
    "INTERNAL":         "#2196F3",
    "SENSITIVE":        "#FF9800",
    "HIGHLY_SENSITIVE": "#F44336",
    "UNKNOWN":          "#9E9E9E",
}

# ── Page setup ─────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="DataMind",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("🧠 DataMind")
st.caption("Agentic data intelligence — catalog, privacy, quality, and definitions.")

tabs = st.tabs(["🔍 Scan", "📚 Catalog", "📝 Definitions", "🔒 Privacy", "📊 Quality"])

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 1 — SCAN
# ═══════════════════════════════════════════════════════════════════════════════

with tabs[0]:
    st.header("Schema Scan")

    dbs = fetch_databases()
    connector_options = [db["connector_id"] for db in dbs]
    connector_options_display = {
        db["connector_id"]: f"{db['connector_id']} ({db['name']}, {db['db_type']})"
        for db in dbs
    }

    col1, col2, col3 = st.columns([2, 2, 1])
    with col1:
        if connector_options:
            connector_id = st.selectbox(
                "Connector",
                options=connector_options,
                format_func=lambda x: connector_options_display.get(x, x),
                key="scan_connector",
            )
        else:
            connector_id = st.text_input(
                "Connector ID",
                placeholder="e.g. my-bigquery-project or postgres",
                key="scan_connector_text",
            )
    with col2:
        scan_type = st.selectbox(
            "Scan scope",
            options=["full", "classify", "quality", "enrich"],
            key="scan_type",
        )
    with col3:
        st.write("")  # spacer
        st.write("")
        run_scan = st.button("▶ Run Scan", type="primary", use_container_width=True)

    if run_scan and connector_id:
        progress_area = st.empty()
        events_area   = st.container()

        progress_area.info("Starting scan…")
        events: list[dict] = []

        # Stream SSE from the scan endpoint
        try:
            with httpx.stream(
                "POST",
                f"{API_BASE}/scan/stream/{connector_id}",
                params={"scan_type": scan_type},
                timeout=300.0,
            ) as response:
                response.raise_for_status()
                for raw_line in response.iter_lines():
                    if not raw_line.startswith("data:"):
                        continue
                    payload_str = raw_line[len("data:"):].strip()
                    if not payload_str:
                        continue
                    try:
                        event = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue

                    events.append(event)
                    etype = event.get("type", "")

                    if etype == "start":
                        progress_area.info(f"Scanning {connector_id}…")
                    elif etype == "progress":
                        msg = event.get("message", "")
                        progress_area.info(f"Progress: {msg}")
                    elif etype == "review_flagged":
                        count = event.get("pending_review_count", 0)
                        st.session_state["hitl_pending"] = count > 0
                        progress_area.warning(
                            f"⚠️ {count} field(s) flagged for review — "
                            "scan is continuing. Resolve via **Privacy** tab → **HitL Review Queue**."
                        )
                    elif etype == "done":
                        count = event.get("pending_review_count", 0)
                        if count:
                            progress_area.success(
                                f"Scan complete — {count} review(s) pending in Privacy tab."
                            )
                        else:
                            progress_area.success("Scan complete!")
                    elif etype == "error":
                        progress_area.error(f"Error: {event.get('message')}")

        except httpx.HTTPStatusError as exc:
            progress_area.error(f"Scan failed: {exc.response.status_code}")
        except httpx.RequestError as exc:
            progress_area.error(f"Could not reach API: {exc}")

        if events:
            with st.expander("Raw SSE events", expanded=False):
                st.json(events)

    # ── Pending review reminder (persists across reruns) ───────────────────────
    if st.session_state.get("hitl_pending"):
        st.info("Reviews are pending — go to the **Privacy** tab to resolve them.")

    # ── Recent scan history ────────────────────────────────────────────────────
    st.divider()
    st.subheader("Catalog overview")
    dbs = fetch_databases()
    if dbs:
        df = pd.DataFrame(dbs)[["connector_id", "name", "db_type"]]
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No databases scanned yet. Run a scan above.")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2 — CATALOG
# ═══════════════════════════════════════════════════════════════════════════════

with tabs[1]:
    st.header("Data Catalog")

    dbs = fetch_databases()
    if not dbs:
        st.info("No databases found. Run a scan first.")
    else:
        col1, col2, col3 = st.columns(3)

        # Select database
        with col1:
            db_choice = st.selectbox(
                "Database",
                options=[d["connector_id"] for d in dbs],
                key="cat_db",
            )

        db_detail = _get(f"/catalog/{db_choice}") if db_choice else None
        schemas   = [s["name"] for s in (db_detail or {}).get("schemas", [])]

        # Select schema
        with col2:
            schema_choice = st.selectbox("Schema", options=schemas, key="cat_schema") if schemas else None

        # Select table
        tables: list[dict] = []
        if schema_choice:
            schema_detail = _get(f"/catalog/{db_choice}/{schema_choice}")
            tables = (schema_detail or {}).get("tables", [])

        with col3:
            table_choice = st.selectbox(
                "Table",
                options=[t["name"] for t in tables],
                key="cat_table",
            ) if tables else None

        # ── Table detail ───────────────────────────────────────────────────────
        if table_choice:
            table_data = _get(f"/catalog/{db_choice}/{schema_choice}/{table_choice}")
            if table_data:
                c1, c2, c3 = st.columns(3)
                c1.metric("Rows",          f"{table_data.get('row_count') or '—':,}" if table_data.get('row_count') else "—")
                c2.metric("Quality score", f"{table_data.get('quality_score', 0):.2f}" if table_data.get('quality_score') is not None else "—")
                c3.metric("Fields",        len(table_data.get("fields", [])))

                fields = table_data.get("fields", [])
                if fields:
                    df = pd.DataFrame(fields)
                    # Colour privacy_class column
                    styled = df[["name", "storage_type", "semantic_type", "privacy_class",
                                 "pii", "pci", "phi", "has_definition", "quality_score"]]

                    st.dataframe(styled, use_container_width=True, hide_index=True)

                    # ── Field drill-down ───────────────────────────────────────
                    selected_field = st.selectbox(
                        "Field detail",
                        options=[""] + [f["name"] for f in fields],
                        key="cat_field",
                    )
                    if selected_field:
                        field_data = _get(
                            f"/catalog/{db_choice}/{schema_choice}/{table_choice}/{selected_field}"
                        )
                        if field_data:
                            st.subheader(f"Field: `{selected_field}`")
                            left, right = st.columns(2)

                            with left:
                                st.markdown("**Classification**")
                                st.json({
                                    "semantic_type":   field_data.get("semantic_type"),
                                    "privacy_class":   field_data.get("privacy_class"),
                                    "ip_class":        field_data.get("ip_class"),
                                    "pii":             field_data.get("pii"),
                                    "pci":             field_data.get("pci"),
                                    "phi":             field_data.get("phi"),
                                    "confidence":      field_data.get("classification_confidence"),
                                })

                            with right:
                                st.markdown("**Definitions**")
                                st.markdown(
                                    f"**Tech:** {field_data.get('tech_definition') or '_none_'}"
                                )
                                st.markdown(
                                    f"**Business:** {field_data.get('business_definition') or '_none_'}"
                                )
                                st.caption(f"Source: {field_data.get('definition_source') or '—'}")

                            # ── Inline edit ────────────────────────────────────
                            with st.expander("Edit field", expanded=False):
                                new_def = st.text_area(
                                    "Business definition",
                                    value=field_data.get("business_definition") or "",
                                    key="cat_edit_def",
                                )
                                new_privacy = st.selectbox(
                                    "Privacy class override",
                                    options=["", "PUBLIC", "INTERNAL", "SENSITIVE", "HIGHLY_SENSITIVE"],
                                    index=0,
                                    key="cat_edit_privacy",
                                )
                                if st.button("Save changes", key="cat_save"):
                                    body: dict = {}
                                    if new_def:
                                        body["business_definition"] = new_def
                                    if new_privacy:
                                        body["privacy_class"] = new_privacy
                                    if body:
                                        result = _patch(
                                            f"/catalog/{db_choice}/{schema_choice}/{table_choice}/{selected_field}",
                                            json_body=body,
                                        )
                                        if result:
                                            st.success("Field updated.")
                                            st.cache_data.clear()
                                            st.rerun()

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 3 — DEFINITIONS
# ═══════════════════════════════════════════════════════════════════════════════

with tabs[2]:
    st.header("Business Definitions")

    tab3a, tab3b, tab3c = st.tabs(["Semantic Search", "Bootstrap", "Pending"])

    with tab3a:
        st.subheader("Semantic search")
        q = st.text_input("Search query", placeholder="customer email address…", key="def_q")
        sem_filter = st.text_input("Semantic type filter (optional)", key="def_sem")
        top_k = st.slider("Results", min_value=1, max_value=20, value=5, key="def_topk")

        if st.button("Search", key="def_search") and q:
            results = _get("/definitions/search", params={
                "q": q,
                **({"semantic_type": sem_filter} if sem_filter else {}),
                "top_k": top_k,
            })
            if results:
                df = pd.DataFrame(results)
                if not df.empty:
                    st.dataframe(
                        df[["field_name", "table_name", "schema_name", "database_name",
                            "semantic_type", "business_definition", "score"]],
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.info("No results found.")

    with tab3b:
        st.subheader("Bootstrap definitions")
        st.caption(
            "Generates LLM business definitions for all fields without one. "
            "Results are suggestions — review and accept them below."
        )
        dbs = fetch_databases()
        boot_connector = st.selectbox(
            "Connector",
            options=[d["connector_id"] for d in dbs],
            key="def_boot_connector",
        ) if dbs else st.text_input("Connector ID", key="def_boot_connector_text")

        col_seed, col_boot = st.columns(2)
        with col_seed:
            if st.button("1. Seed Qdrant from tech definitions", use_container_width=True):
                with st.spinner("Seeding…"):
                    result = _post(f"/definitions/seed/{boot_connector}")
                if result:
                    st.success(f"Seeded {result.get('seeded', 0)} definitions into Qdrant.")
        with col_boot:
            if st.button("2. Bootstrap LLM definitions", type="primary", use_container_width=True):
                with st.spinner("Generating definitions (this may take a while)…"):
                    result = _post(f"/definitions/bootstrap/{boot_connector}")
                if result:
                    st.success(
                        f"Generated {result.get('definitions_generated', 0)} definitions."
                    )
                    defs = result.get("definitions", [])
                    if defs:
                        df = pd.DataFrame(defs)
                        st.dataframe(
                            df[["field_name", "business_definition", "confidence", "rag_context_count"]],
                            use_container_width=True,
                            hide_index=True,
                        )

    with tab3c:
        st.subheader("Pending definitions (no business definition yet)")
        dbs = fetch_databases()
        pend_connector = st.selectbox(
            "Connector",
            options=[d["connector_id"] for d in dbs],
            key="def_pend_connector",
        ) if dbs else None

        if pend_connector:
            pending = _get(f"/definitions/pending/{pend_connector}")
            if pending:
                for item in pending:
                    with st.expander(f"{item['name']} ({item.get('storage_type', '')})", expanded=False):
                        st.caption(f"Table ID: {item.get('table_id')}")
                        st.markdown(f"**Tech definition:** {item.get('tech_definition') or '_none_'}")
                        new_def = st.text_area(
                            "Business definition",
                            key=f"pend_{item['id']}",
                        )
                        if st.button("Accept", key=f"pend_accept_{item['id']}") and new_def:
                            result = _patch(
                                f"/definitions/{item['id']}",
                                json_body={
                                    "business_definition": new_def,
                                    "definition_source": "user",
                                },
                                params={"connector_id": pend_connector},
                            )
                            if result:
                                st.success("Accepted and indexed in Qdrant.")
                                st.rerun()
            elif pending is not None:
                st.success("No pending definitions — all fields have business definitions.")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 4 — PRIVACY
# ═══════════════════════════════════════════════════════════════════════════════

with tabs[3]:
    st.header("Privacy & Sensitivity")

    # Banner when a scan is paused waiting for review
    pending_reviews = _get("/privacy/review") or []
    if pending_reviews:
        st.warning(
            f"⚠️ **{len(pending_reviews)} classification review(s) pending** — "
            "resolve them below to unblock the paused scan."
        )

    tab4a, tab4b = st.tabs(["Summary", "HitL Review Queue"])

    with tab4a:
        dbs = fetch_databases()
        priv_connector = st.selectbox(
            "Connector",
            options=[d["connector_id"] for d in dbs],
            key="priv_connector",
        ) if dbs else None

        priv_schema = st.text_input(
            "Schema (optional — leave blank for full database)",
            key="priv_schema",
        )

        if priv_connector:
            path = (
                f"/privacy/{priv_connector}/{priv_schema}"
                if priv_schema else
                f"/privacy/{priv_connector}"
            )
            summary = _get(path)
            if summary:
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Total fields",   summary.get("total_fields", 0))
                c2.metric("PII fields",     summary.get("pii_fields", 0))
                c3.metric("PCI fields",     summary.get("pci_fields", 0))
                c4.metric("PHI fields",     summary.get("phi_fields", 0))

                # Privacy class distribution chart
                counts = summary.get("privacy_class_counts", {})
                if counts:
                    df_counts = pd.DataFrame(
                        [{"Privacy class": k, "Count": v} for k, v in counts.items()]
                    ).sort_values("Count", ascending=False)

                    fig = px.bar(
                        df_counts,
                        x="Privacy class",
                        y="Count",
                        color="Privacy class",
                        color_discrete_map=_PC_COLOURS,
                        title="Fields by privacy class",
                    )
                    fig.update_layout(showlegend=False, height=300)
                    st.plotly_chart(fig, use_container_width=True)

                # Highly sensitive fields table
                hs = summary.get("highly_sensitive", [])
                if hs:
                    st.subheader("HIGHLY SENSITIVE fields")
                    df_hs = pd.DataFrame(hs)
                    st.dataframe(df_hs, use_container_width=True, hide_index=True)

    with tab4b:
        st.subheader("Pending classification reviews")
        items = _get("/privacy/review")
        if items:
            for item in items:
                with st.expander(
                    f"Field `{item['field_id']}` — {item.get('review_type', '')}",
                    expanded=False,
                ):
                    st.json(item.get("suggested_value", {}))
                    st.caption(f"Created: {item.get('created_at', '')}")

                    cols = st.columns(3)
                    with cols[0]:
                        if st.button("Approve", key=f"rev_approve_{item['id']}", type="primary"):
                            _patch(
                                f"/privacy/review/{item['id']}",
                                json_body={"status": "approved"},
                            )
                            st.success("Approved.")
                            st.rerun()
                    with cols[1]:
                        if st.button("Reject", key=f"rev_reject_{item['id']}"):
                            _patch(
                                f"/privacy/review/{item['id']}",
                                json_body={"status": "rejected"},
                            )
                            st.warning("Rejected — reverted to INTERNAL.")
                            st.rerun()
                    with cols[2]:
                        override_type = st.text_input(
                            "Override semantic type",
                            key=f"rev_override_type_{item['id']}",
                        )
                        if st.button("Override", key=f"rev_override_{item['id']}"):
                            _patch(
                                f"/privacy/review/{item['id']}",
                                json_body={
                                    "status": "overridden",
                                    "final_semantic_type": override_type or None,
                                },
                            )
                            st.info("Override applied.")
                            st.rerun()
        elif items is not None:
            st.success("No pending reviews.")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 5 — QUALITY
# ═══════════════════════════════════════════════════════════════════════════════

with tabs[4]:
    st.header("Data Quality")

    dbs = fetch_databases()
    qual_connector = st.selectbox(
        "Connector",
        options=[d["connector_id"] for d in dbs],
        key="qual_connector",
    ) if dbs else None

    qual_schema = st.text_input(
        "Schema (optional — leave blank for all schemas)",
        key="qual_schema",
    )

    if qual_connector:
        path = (
            f"/quality/{qual_connector}/{qual_schema}"
            if qual_schema else
            f"/quality/{qual_connector}"
        )
        scores = _get(path)
        if scores:
            df = pd.DataFrame(scores)

            # Summary metrics
            valid_scores = [s for s in df["quality_score"] if s is not None]
            c1, c2, c3 = st.columns(3)
            c1.metric("Tables",        len(df))
            c2.metric("Avg quality",   f"{sum(valid_scores)/len(valid_scores):.2f}" if valid_scores else "—")
            c3.metric("Below 0.8",     sum(1 for s in valid_scores if s < 0.8))

            # Distribution chart
            if valid_scores:
                fig = px.histogram(
                    df[df["quality_score"].notna()],
                    x="quality_score",
                    nbins=20,
                    title="Quality score distribution",
                    labels={"quality_score": "Quality score"},
                    color_discrete_sequence=["#2196F3"],
                )
                fig.add_vline(x=0.8, line_dash="dash", line_color="orange",
                              annotation_text="Alert threshold (0.8)")
                fig.update_layout(height=300)
                st.plotly_chart(fig, use_container_width=True)

            # Table
            st.subheader("All tables")
            display_cols = [c for c in ["schema", "table", "quality_score", "row_count", "last_scanned_at"] if c in df.columns]
            st.dataframe(
                df[display_cols].sort_values("quality_score"),
                use_container_width=True,
                hide_index=True,
            )

            # On-demand re-score
            st.divider()
            st.subheader("Re-score a table")
            table_names = [f"{r.get('schema','')}.{r['table']}" for _, r in df.iterrows()]
            selected_table = st.selectbox("Table", options=[""] + table_names, key="qual_rescore")
            if st.button("Refresh quality score", key="qual_refresh") and selected_table:
                parts = selected_table.split(".", 1)
                schema_part = parts[0] if len(parts) == 2 else qual_schema
                table_part  = parts[1] if len(parts) == 2 else parts[0]
                with st.spinner("Scoring…"):
                    result = _post(f"/quality/{qual_connector}/{schema_part}/{table_part}/refresh")
                if result:
                    st.success(
                        f"Quality score: **{result.get('overall', '—')}** "
                        f"(completeness {result.get('completeness', '—')}, "
                        f"uniqueness {result.get('uniqueness', '—')}, "
                        f"freshness {result.get('freshness', '—')})"
                    )
                    st.cache_data.clear()
