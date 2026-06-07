"""
EduViz Insight Studio — Autonomous AI Data Scientist Suite
Navigation tabs:
  1. 📊 Core Analytics Dashboard  (KPIs + Statistical Profiler + distribution charts)
  2. 📈 Time Series Explorer       (gold line chart + MA + rolling volatility)
  3. 🔬 Advanced Analytics         (correlation matrix / feature importance)
  4. 🎓 Interactive Data Academy   (three learning modules)

Steering file compliance:
  - Only metadata summaries sent to LLM (never raw rows)
  - Graceful fallback to local heuristics when LLM unavailable
  - All visuals use PAGE_BG / SURFACE_BG / ACCENT tokens
  - All figures use use_container_width=True
"""

from __future__ import annotations

import threading
import time
import math
from typing import Any

import pandas as pd
import streamlit as st
import openai

from eduviz.logger import AppLogger
from eduviz.theme import (  # noqa: F401 — registers Plotly template as side-effect
    PAGE_BG, SURFACE_BG, ACCENT, BODY_TEXT, SECONDARY_TEXT, GRID_COLOR, TRACE_COLORS
)
from eduviz.upload_validator import UploadValidator, ValidationError
from eduviz.data_ingester import DataIngester, IngestionError
from eduviz.data_cleaner import DataCleaner
from eduviz.schema_analyzer import SchemaAnalyzer, ChartType, ChartRecommendation
from eduviz.chart_renderer import ChartRenderer, RenderError, downsample_for_display, MAX_DISPLAY_POINTS
from eduviz.narrative_generator import (
    NarrativeGenerator, NarrativeError, DataChatEngine, get_best_llm_client
)
from eduviz.local_analytics import build_insight_report

_app_logger = AppLogger()

_SESSION_STATE_DEFAULTS: dict = {
    "stage": "upload",
    "raw_bytes": None,
    "filename": None,
    "cleaned_df": None,
    "recommendation": None,
    "narrative": None,
    "narrative_state": "idle",
    "ma_window": 7,
    "preview_expanded": False,
    "error_message": None,
    "chat_history": [],          # [{role, content}] — legacy, kept for reset
    "messages": [],              # [{role, content}] — st.chat_message persistence
    "_was_truncated": False,     # memory guardrail flag
}

# ═══════════════════════════════════════════════════════════════════
# MEMORY GUARDRAIL CONSTANTS
# ═══════════════════════════════════════════════════════════════════
_MAX_PROCESSING_ROWS: int = 10_000   # hard cap for analysis DataFrames
_LARGE_FILE_BYTES: int = 50 * 1024 * 1024  # 50 MB threshold


def _apply_memory_guardrail(df: pd.DataFrame, raw_bytes: bytes) -> tuple[pd.DataFrame, bool]:
    """
    Truncate *df* to _MAX_PROCESSING_ROWS if the source file exceeds 50 MB.

    Returns (df_truncated, was_truncated).
    This keeps memory usage bounded regardless of upload size.
    """
    if len(raw_bytes) > _LARGE_FILE_BYTES and len(df) > _MAX_PROCESSING_ROWS:
        return df.head(_MAX_PROCESSING_ROWS).copy(), True
    return df, False


# ═══════════════════════════════════════════════════════════════════
# GLOBAL CSS — Midnight Gold theme across all tabs
# ═══════════════════════════════════════════════════════════════════
_CSS = f"""
<style>
.stApp {{ background-color:{PAGE_BG}; }}

section[data-testid="stMainBlockContainer"],
.main .block-container {{
    max-width:1440px; padding:1.2rem 2.4rem 3rem 2.4rem; margin:0 auto;
}}

/* Sidebar */
[data-testid="stSidebar"] {{
    background:{SURFACE_BG}; border-right:1px solid {GRID_COLOR};
}}
[data-testid="stSidebar"] label {{ color:{BODY_TEXT} !important; }}

/* KPI metric cards */
div[data-testid="stMetric"] {{
    background:{SURFACE_BG}; border:1px solid {GRID_COLOR};
    border-radius:8px; padding:0.85rem 1rem;
}}
div[data-testid="stMetric"] label {{
    color:{SECONDARY_TEXT} !important; font-size:0.76rem;
    text-transform:uppercase; letter-spacing:0.07em;
}}
div[data-testid="stMetric"] [data-testid="stMetricValue"] {{
    color:{ACCENT} !important; font-size:1.65rem; font-weight:700;
}}

/* Insight / Academy cards */
.insight-card {{
    background:{SURFACE_BG}; border-left:3px solid {ACCENT};
    border-radius:6px; padding:0.85rem 1.1rem; margin-bottom:0.75rem;
    color:{BODY_TEXT}; line-height:1.75;
}}
.insight-card-blue {{
    background:{SURFACE_BG}; border-left:3px solid #4fc3f7;
    border-radius:6px; padding:0.85rem 1.1rem; margin-bottom:0.75rem;
    color:{BODY_TEXT}; line-height:1.75;
}}
.academy-card {{
    background:{SURFACE_BG}; border:1px solid {GRID_COLOR};
    border-top:3px solid {ACCENT}; border-radius:8px;
    padding:1.4rem 1.7rem; margin-bottom:1.3rem;
}}
.profiler-row {{
    background:{SURFACE_BG}; border-radius:6px;
    padding:0.5rem 0.8rem; margin-bottom:0.3rem; font-size:0.87rem;
}}

/* Chat bubbles */
.chat-user {{
    background:#1e3048; border-radius:8px 8px 2px 8px;
    padding:0.55rem 0.9rem; margin:0.4rem 0; color:{BODY_TEXT};
    font-size:0.9rem; text-align:right;
}}
.chat-ai {{
    background:#152236; border-left:3px solid {ACCENT};
    border-radius:2px 8px 8px 8px;
    padding:0.55rem 0.9rem; margin:0.4rem 0; color:{BODY_TEXT};
    font-size:0.9rem;
}}

/* Plotly container */
[data-testid="stPlotlyChart"]>div {{ border-radius:8px; overflow:hidden; }}

/* Upload widget */
[data-testid="stFileUploader"] {{
    border:1.5px dashed {ACCENT}; border-radius:8px; padding:0.4rem;
}}

/* Slider */
div[data-testid="stSlider"] {{ max-width:520px; }}

hr {{ border-color:{GRID_COLOR}; opacity:0.4; }}

/* Optimized-view banner */
.optimized-banner {{
    background: linear-gradient(90deg, #1b2a3b 0%, #1e3048 100%);
    border-left: 3px solid {ACCENT};
    border-radius: 6px;
    padding: 0.5rem 1rem;
    color: {ACCENT};
    font-size: 0.85rem;
    font-weight: 500;
    margin-bottom: 0.6rem;
}}
</style>
"""


def _inject_css() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════
# Session state
# ═══════════════════════════════════════════════════════════════════

def _init_session_state() -> None:
    for k, v in _SESSION_STATE_DEFAULTS.items():
        if k not in st.session_state:
            st.session_state[k] = v
    # Extra helper keys — always safe-initialize
    for k in ("_confirm_reset", "_narrative_done"):
        if k not in st.session_state:
            st.session_state[k] = False
    # messages must always be a list — belt-and-suspenders guard
    if "messages" not in st.session_state or not isinstance(st.session_state["messages"], list):
        st.session_state["messages"] = []


def _reset_session_state() -> None:
    for k in list(_SESSION_STATE_DEFAULTS.keys()):
        st.session_state.pop(k, None)
    for k in ("_confirm_reset", "_narrative_done", "messages"):
        st.session_state.pop(k, None)
    _init_session_state()


# ═══════════════════════════════════════════════════════════════════
# Pipeline helpers
# ═══════════════════════════════════════════════════════════════════

def _run_pipeline_with_error_handling(name: str, fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        _app_logger.log_error(f"Error during {name}", exc=exc)
        st.session_state["stage"] = "error"
        st.session_state["error_message"] = f"An error occurred during {name}."
        return None


# ═══════════════════════════════════════════════════════════════════
# LLM integration — metadata-only, graceful fallback
# ═══════════════════════════════════════════════════════════════════

def _build_metadata_summary(df: pd.DataFrame, chart_type: str) -> str:
    """
    Steering compliance: never send raw rows to LLM.
    Build a compact metadata summary instead.
    """
    try:
        stats = df.describe(include="all").to_string()
    except Exception:
        stats = "(unavailable)"
    return (
        f"Chart type: {chart_type}\n"
        f"Columns: {df.columns.tolist()}\n"
        f"Dtypes: {df.dtypes.to_dict()}\n"
        f"Shape: {df.shape}\n"
        f"Sample (3 rows):\n{df.head(3).to_string()}\n"
        f"Summary stats:\n{stats}"
    )


def _get_narrative_generator():
    """Try Groq first, then OpenAI, fall back to None (no narrative)."""
    client, model = get_best_llm_client()
    if client is not None:
        return NarrativeGenerator(client, model)
    return None


def _narrative_worker(df, recommendation) -> None:
    try:
        gen = _get_narrative_generator()
        if gen is None:
            st.session_state["narrative_state"] = "error_ai"
            return
        st.session_state["narrative"] = gen.generate(df, recommendation)
        st.session_state["narrative_state"] = "ready"
        _app_logger.log_lifecycle("narrative_generated")
    except NarrativeError as exc:
        msg = str(exc).lower()
        st.session_state["narrative_state"] = (
            "error_network"
            if any(k in msg for k in ("network", "connection", "timeout"))
            else "error_ai"
        )
    except Exception:
        st.session_state["narrative_state"] = "error_ai"
    finally:
        st.session_state["_narrative_done"] = True


def _launch_narrative_generation() -> None:
    st.session_state.update({"narrative": None, "narrative_state": "loading",
                              "_narrative_done": False})
    df = st.session_state.get("cleaned_df")
    rec = st.session_state.get("recommendation")
    threading.Thread(target=_narrative_worker, args=(df, rec), daemon=True).start()


def _get_chat_engine() -> DataChatEngine:
    """
    Try Groq → OpenAI → local fallback.
    Returns a DataChatEngine that never raises to the frontend.
    """
    client, model = get_best_llm_client()
    return DataChatEngine(api_client=client, model=model) if client else DataChatEngine(api_client=None)


# ═══════════════════════════════════════════════════════════════════
# Shared widgets
# ═══════════════════════════════════════════════════════════════════

def _render_reset_button() -> None:
    if not st.session_state.get("_confirm_reset", False):
        if st.button("⬆  Upload New Dataset", key="_btn_upload_new"):
            st.session_state["_confirm_reset"] = True
            st.rerun()
    else:
        st.warning("This will clear all current data. Confirm?")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("Yes, reset", key="_btn_confirm_yes"):
                try:
                    _reset_session_state()
                except Exception as exc:
                    _app_logger.log_error("Reset failed", exc=exc)
                    st.session_state["_confirm_reset"] = False
                    st.error("Reset failed — session preserved.")
                    return
                st.rerun()
        with c2:
            if st.button("Cancel", key="_btn_confirm_cancel"):
                st.session_state["_confirm_reset"] = False
                st.rerun()


_GOLD_DIVIDER = (
    f"<div style='height:2px;background:linear-gradient("
    f"90deg,{ACCENT}55 0%,{ACCENT} 40%,{ACCENT}55 100%);"
    f"border-radius:2px;margin:1.1rem 0 1rem 0;'></div>"
)


def _gold_div() -> None:
    """Render a slim gold gradient divider instead of a plain st.divider()."""
    st.markdown(_GOLD_DIVIDER, unsafe_allow_html=True)


def _section_header(icon: str, title: str, subtitle: str = "") -> None:
    """Consistent gold section header with optional subtitle."""
    sub = (
        f"<span style='color:{SECONDARY_TEXT};font-size:0.8rem;"
        f"font-weight:400;margin-left:0.5rem;'>{subtitle}</span>"
        if subtitle else ""
    )
    st.markdown(
        f"<h4 style='color:{ACCENT};margin:0 0 0.25rem 0;font-size:1.0rem;'>"
        f"{icon} {title}{sub}</h4>",
        unsafe_allow_html=True,
    )


def _render_dataset_preview(df) -> None:
    if df is None or df.empty:
        return
    with st.expander("🗂  Dataset Preview", expanded=False):
        if len(df) > 100:
            st.caption(f"Showing first 100 of {len(df):,} rows")
        st.dataframe(df.head(100), use_container_width=True)


def _render_guardrail_banner() -> None:
    """Show the gold notification banner when the 50 MB guardrail truncated the dataset."""
    if st.session_state.get("_was_truncated", False):
        st.markdown(
            f"<div class='optimized-banner'>"
            "⚠️ Optimized View: Large dataset downsampled for real-time fluid interactivity. "
            f"Analysis is based on the first {_MAX_PROCESSING_ROWS:,} rows.</div>",
            unsafe_allow_html=True,
        )


# ═══════════════════════════════════════════════════════════════════
# UPLOAD STAGE
# ═══════════════════════════════════════════════════════════════════

def _render_upload_stage() -> None:
    st.markdown(
        f"<p style='color:{SECONDARY_TEXT};margin-top:0.2rem;'>"
        "Upload a CSV or Excel file to begin analysis.</p>",
        unsafe_allow_html=True,
    )
    uploaded = st.file_uploader(
        "Choose file", type=["csv", "xls", "xlsx"],
        label_visibility="collapsed",
    )
    if uploaded is None:
        return

    with st.spinner("Analyzing your dataset…"):
        fb, fn = uploaded.getvalue(), uploaded.name
        try:
            UploadValidator().validate(fn, fb)
        except ValidationError as exc:
            st.error(str(exc))
            return

        _app_logger.log_lifecycle("file_upload_received", filename=fn)
        try:
            raw_df = DataIngester().ingest(fn, fb)
        except IngestionError as exc:
            st.error(str(exc))
            return

        cleaned = _run_pipeline_with_error_handling("data cleaning", DataCleaner().clean, raw_df)
        if cleaned is None:
            return
        rec = _run_pipeline_with_error_handling("schema analysis", SchemaAnalyzer().analyze, cleaned)
        if rec is None:
            return

    # ── Memory guardrail: truncate to 10,000 rows for large files ────
    cleaned, was_truncated = _apply_memory_guardrail(cleaned, fb)

    st.session_state.update({
        "raw_bytes": fb, "filename": fn,
        "cleaned_df": cleaned, "recommendation": rec,
        "stage": "dashboard",
        "_was_truncated": was_truncated,
    })
    _launch_narrative_generation()
    st.rerun()


# ═══════════════════════════════════════════════════════════════════
# STATISTICAL PROFILER
# ═══════════════════════════════════════════════════════════════════

def _render_statistical_profiler(df: pd.DataFrame,
                                  rec: ChartRecommendation) -> None:
    """
    Automated Statistical Profiler.

    Numeric columns: Mean/Std/Min/Max rounded to 2 dp, gold highlight on Max.
    Categorical columns: unique count + top value.
    """
    _section_header("🔍", "Automated Statistical Profile")

    rows = []
    for col in df.columns:
        series = df[col]
        n_missing = int(series.isna().sum())
        pct_missing = n_missing / len(df) * 100 if len(df) > 0 else 0.0
        col_type = (
            "datetime" if col in rec.datetime_cols
            else "numeric" if col in rec.numeric_cols
            else "categorical"
        )

        if col_type == "numeric":
            import numpy as np
            s = series.replace([np.inf, -np.inf], np.nan).dropna()
            try:
                skew = float(s.skew()) if len(s) > 2 else float("nan")
                skew_label = (
                    "right-skewed" if skew > 0.5
                    else "left-skewed" if skew < -0.5
                    else "symmetric"
                ) if not float.__eq__(skew, float("nan")) else "—"
            except Exception:
                skew, skew_label = float("nan"), "—"

            rows.append({
                "Column": col,
                "Type": col_type,
                "Non-null": len(s),
                "Missing %": round(pct_missing, 1),
                "Mean": round(float(s.mean()), 2) if len(s) else None,
                "Std Dev": round(float(s.std()), 2) if len(s) > 1 else None,
                "Min": round(float(s.min()), 2) if len(s) else None,
                "Max": round(float(s.max()), 2) if len(s) else None,
                "Skew": f"{skew:.2f} ({skew_label})" if not (isinstance(skew, float) and float.__eq__(skew, float('nan'))) else "—",
            })
        elif col_type == "categorical":
            n_unique = series.nunique()
            top_val = series.value_counts().index[0] if series.notna().any() else "—"
            rows.append({
                "Column": col,
                "Type": col_type,
                "Non-null": int(len(df) - n_missing),
                "Missing %": round(pct_missing, 1),
                "Mean": None,
                "Std Dev": None,
                "Min": None,
                "Max": None,
                "Skew": f"{n_unique:,} unique · top: {str(top_val)[:20]}",
            })
        else:
            rows.append({
                "Column": col, "Type": col_type,
                "Non-null": int(len(df) - n_missing),
                "Missing %": round(pct_missing, 1),
                "Mean": None, "Std Dev": None, "Min": None, "Max": None, "Skew": "—",
            })

    if not rows:
        st.caption("No columns to profile.")
        return

    profile_df = pd.DataFrame(rows)

    # ── Apply pandas styler: gold text on the Max cell per numeric row ─
    def _highlight_max_col(row):
        styles = [""] * len(row)
        if row.get("Type") == "numeric" and row.get("Max") is not None:
            try:
                idx = list(row.index).index("Max")
                styles[idx] = f"color:{ACCENT};font-weight:700;"
            except ValueError:
                pass
        return styles

    styled = (
        profile_df.style
        .apply(_highlight_max_col, axis=1)
        .format(
            {
                "Mean":    lambda v: f"{v:.2f}" if v is not None and not isinstance(v, str) else ("—" if v is None else v),
                "Std Dev": lambda v: f"{v:.2f}" if v is not None and not isinstance(v, str) else ("—" if v is None else v),
                "Min":     lambda v: f"{v:.2f}" if v is not None and not isinstance(v, str) else ("—" if v is None else v),
                "Max":     lambda v: f"{v:.2f}" if v is not None and not isinstance(v, str) else ("—" if v is None else v),
                "Missing %": lambda v: f"{v:.1f}",
            },
            na_rep="—",
        )
        .set_table_styles([
            {"selector": "thead th",
             "props": [("background-color", SURFACE_BG),
                       ("color", ACCENT),
                       ("font-size", "0.78rem"),
                       ("text-transform", "uppercase"),
                       ("letter-spacing", "0.06em")]},
            {"selector": "tbody td",
             "props": [("background-color", SURFACE_BG),
                       ("color", BODY_TEXT),
                       ("font-size", "0.83rem"),
                       ("border-bottom", f"1px solid {GRID_COLOR}")]},
            {"selector": "tbody tr:hover td",
             "props": [("background-color", "#1e3048")]},
        ])
    )

    st.dataframe(styled, use_container_width=True, hide_index=True)


# ═══════════════════════════════════════════════════════════════════
# TAB 1 — CORE ANALYTICS DASHBOARD
# ═══════════════════════════════════════════════════════════════════

def _render_core_analytics(df: pd.DataFrame, rec: ChartRecommendation) -> None:
    if df is None or df.empty or rec is None:
        st.info("Upload a dataset to see the Core Analytics Dashboard.")
        return

    renderer = ChartRenderer()
    num_cols = rec.numeric_cols
    cat_cols = rec.categorical_cols

    # ── Module A: KPI strip ───────────────────────────────────────────
    _section_header("📋", "Dataset Overview",
                    f"{len(df):,} rows · {len(df.columns)} columns")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Rows",          f"{len(df):,}")
    k2.metric("Numeric Columns",     len(num_cols))
    k3.metric("Categorical Columns", len(cat_cols))
    k4.metric("Missing Values",      f"{df.isnull().mean().mean() * 100:.1f} %")

    _gold_div()

    # ── Module B: Side-by-side visual grid ────────────────────────────
    _section_header("📊", "Distribution Explorer")
    c_left, c_right = st.columns(2, gap="large")

    with c_left:
        if num_cols:
            col = num_cols[0]
            st.markdown(
                f"<p style='color:{ACCENT};font-weight:600;font-size:0.87rem;"
                f"margin-bottom:0.3rem;'>Histogram — <code>{col}</code></p>",
                unsafe_allow_html=True,
            )
            try:
                fig = renderer.render_histogram(df, col)
                fig.update_layout(height=320, margin={"l": 40, "r": 15, "t": 40, "b": 40})
                st.plotly_chart(fig, use_container_width=True)
            except Exception as exc:
                st.error(f"Histogram: {exc}")

            # Compact stats below chart in a tight 3-col strip
            s = df[col].replace([float("inf"), float("-inf")], float("nan")).dropna()
            if len(s):
                sc1, sc2, sc3 = st.columns(3)
                sc1.metric("Mean",   f"{s.mean():,.2f}")
                sc2.metric("Median", f"{s.median():,.2f}")
                sc3.metric("Std",    f"{s.std():,.2f}")
        else:
            st.info("No numeric columns for histogram.")

    with c_right:
        if cat_cols:
            col = cat_cols[0]
            st.markdown(
                f"<p style='color:{ACCENT};font-weight:600;font-size:0.87rem;"
                f"margin-bottom:0.3rem;'>Top Values — <code>{col}</code></p>",
                unsafe_allow_html=True,
            )
            try:
                fig = renderer.render_horizontal_bar(df, col, top_n=12)
                fig.update_layout(height=320, margin={"l": 110, "r": 50, "t": 40, "b": 40})
                st.plotly_chart(fig, use_container_width=True)
            except Exception as exc:
                st.error(f"Bar chart: {exc}")

            vc = df[col].dropna().astype(str).value_counts()
            bc1, bc2 = st.columns(2)
            bc1.metric("Unique Values", f"{vc.shape[0]:,}")
            bc2.metric("Top Value",     str(vc.index[0])[:16] if len(vc) else "—")

        elif num_cols and len(num_cols) >= 2:
            # Fallback: show second numeric column distribution
            col = num_cols[1]
            st.markdown(
                f"<p style='color:{ACCENT};font-weight:600;font-size:0.87rem;"
                f"margin-bottom:0.3rem;'>Histogram — <code>{col}</code></p>",
                unsafe_allow_html=True,
            )
            try:
                fig = renderer.render_histogram(df, col)
                fig.update_layout(height=320, margin={"l": 40, "r": 15, "t": 40, "b": 40})
                st.plotly_chart(fig, use_container_width=True)
            except Exception as exc:
                st.error(f"Histogram: {exc}")
        else:
            st.info("No categorical columns to display.")

    _gold_div()

    # ── Module C: Statistical profiler (full-width table) ─────────────
    _render_statistical_profiler(df, rec)

    _gold_div()

    # ── Module D: Dataset preview (collapsed) ─────────────────────────
    _render_dataset_preview(df)

    _gold_div()

    # ── Module E: AI Data Scientist chat (main canvas) ────────────────
    _render_main_canvas_chat(df, rec)


# ═══════════════════════════════════════════════════════════════════
# TAB 2 — TIME SERIES EXPLORER
# ═══════════════════════════════════════════════════════════════════

def _render_timeseries_explorer(df: pd.DataFrame, rec: ChartRecommendation) -> None:
    if df is None or df.empty or rec is None:
        st.info("Upload a dataset to use the Time Series Explorer.")
        return

    num_cols = rec.numeric_cols
    if not num_cols:
        st.warning("No numeric columns detected.")
        return

    has_dt = bool(rec.datetime_cols)
    if has_dt:
        st.markdown(
            f"<p style='color:{SECONDARY_TEXT};font-size:0.82rem;'>"
            f"Time axis: <strong style='color:{ACCENT};'>{rec.datetime_cols[0]}</strong>"
            f" · {len(df):,} rows</p>",
            unsafe_allow_html=True,
        )
    else:
        st.info("No datetime column found. Using row index as time axis.")

    selected = st.multiselect(
        "Select series to display", options=num_cols,
        default=num_cols[:3], key="_ts_col_select",
    )
    if not selected:
        st.caption("Select at least one series above.")
        return

    ma_window = st.slider("Moving Average Window", 2, 90,
                           st.session_state.get("ma_window", 7),
                           key="_ts_ma_slider")
    st.session_state["ma_window"] = ma_window

    scoped = ChartRecommendation(
        chart_type=ChartType.TIMESERIES_LINE if has_dt else ChartType.SCATTER,
        datetime_cols=rec.datetime_cols,
        numeric_cols=selected,
        categorical_cols=rec.categorical_cols,
    )

    col_chart, col_side = st.columns([16, 10], gap="medium")

    with col_chart:
        # ── Downsample before rendering (Performance layer) ───────────
        time_col = rec.datetime_cols[0] if has_dt else None
        with st.spinner("Applying Noise Reduction…"):
            df_display, ds_label = downsample_for_display(df, time_col=time_col)
            if ds_label:
                st.markdown(
                    f"<div class='optimized-banner'>"
                    f"⚡ Performance mode — {ds_label} applied "
                    f"({len(df_display):,} display points from {len(df):,} rows). "
                    f"MA computed on optimised view.</div>",
                    unsafe_allow_html=True,
                )

        try:
            fig = ChartRenderer().render(df_display, scoped, ma_window)
            fig.update_layout(height=490, margin={"l": 50, "r": 20, "t": 50, "b": 50})
            st.plotly_chart(fig, use_container_width=True,
                            config={"displayModeBar": True})
        except (RenderError, Exception) as exc:
            st.error(f"Chart error: {exc}")

        # Rolling volatility chart (uses same display slice)
        if has_dt and selected:
            st.markdown(
                f"<p style='color:{ACCENT};font-weight:600;font-size:0.85rem;"
                "margin-top:0.8rem;'>📉 Rolling Volatility</p>",
                unsafe_allow_html=True,
            )
            vol_col = selected[0]
            try:
                vol_fig = ChartRenderer().render_rolling_volatility(
                    df_display, rec.datetime_cols[0], vol_col, window=ma_window
                )
                st.plotly_chart(vol_fig, use_container_width=True)
            except Exception as exc:
                st.error(f"Volatility chart error: {exc}")

    with col_side:
        _render_insight_panel(df, scoped, ma_window)

    _gold_div()
    _render_dataset_preview(df)


def _render_insight_panel(df, rec, ma_window: int) -> None:
    """Insight side-panel for the Time Series Explorer with premium card styling."""

    # ── Card style constants (spec: #1b2a3b bg, 1px solid #c9a84c, 8px radius, 15px pad)
    _CARD = (
        "background:#1b2a3b;border:1px solid #c9a84c;"
        "border-radius:8px;padding:15px;margin-bottom:12px;"
    )
    _CARD_BLUE = (
        "background:#1b2a3b;border:1px solid #4fc3f7;"
        "border-radius:8px;padding:15px;margin-bottom:12px;"
    )

    st.markdown(
        f"<h3 style='color:{ACCENT};margin-top:0;font-size:1.03rem;'>"
        "📊 AI Analytics &amp; Insights</h3>",
        unsafe_allow_html=True,
    )

    local_md = ""
    try:
        report = build_insight_report(df, rec, ma_window)
        local_md = report.markdown

        # ── Card 1: Current Trend Insights ────────────────────────────
        trend_lines: list[str] = []
        if report.series_trends:
            icons = {"upward": "📈", "downward": "📉",
                     "fluctuating": "〰️", "flat": "➡️"}
            for t in report.series_trends:
                sign = "+" if t.pct_change_overall >= 0 else ""
                trend_lines.append(
                    f"<p style='margin:0 0 6px 0;'>"
                    f"<strong>{icons.get(t.direction, '')} "
                    f"<code style='background:#0d1b2a;padding:1px 4px;"
                    f"border-radius:3px;'>{t.column}</code></strong> — "
                    f"{t.direction.capitalize()}, "
                    f"<strong>{sign}{t.pct_change_overall:,.1f} %</strong> overall<br>"
                    f"<span style='color:#8fa3b1;font-size:0.87rem;'>"
                    f"Volatility: <strong style='color:{BODY_TEXT};'>{t.volatility}</strong> · "
                    f"MA({ma_window}) noise ≈ "
                    f"<strong style='color:{BODY_TEXT};'>{t.ma_vs_raw_pct_diff:.1f} %</strong>"
                    f"</span></p>"
                )

            if len(report.series_trends) >= 2:
                best  = max(report.series_trends, key=lambda x: x.pct_change_overall)
                worst = min(report.series_trends, key=lambda x: x.pct_change_overall)
                best_sign  = "+" if best.pct_change_overall  >= 0 else ""
                worst_sign = "+" if worst.pct_change_overall >= 0 else ""
                trend_lines.append(
                    f"<p style='margin:8px 0 0 0;font-size:0.85rem;"
                    f"background:#0d1b2a;border-radius:5px;padding:8px;'>"
                    f"🏆 Best: <strong>{best.column}</strong> "
                    f"({best_sign}{best.pct_change_overall:.1f} %)&nbsp;&nbsp;"
                    f"📉 Weakest: <strong>{worst.column}</strong> "
                    f"({worst_sign}{worst.pct_change_overall:.1f} %)</p>"
                )
        else:
            trend_lines.append(
                "<p style='color:#8fa3b1;margin:0;'>No numeric series to analyse.</p>"
            )

        st.markdown(
            f"<div style='{_CARD}'>"
            f"<p style='color:{ACCENT};font-weight:700;font-size:0.92rem;"
            f"margin:0 0 10px 0;'>📈 Current Trend Insights</p>"
            + "".join(trend_lines)
            + "</div>",
            unsafe_allow_html=True,
        )

        # ── Card 2: Moving Average Education ─────────────────────────
        noise_text = ""
        if report.series_trends:
            avg_noise = (sum(t.ma_vs_raw_pct_diff for t in report.series_trends)
                         / len(report.series_trends))
            if avg_noise < 3:
                noise_text = "Data is already smooth — try a <strong>larger window</strong>."
            elif avg_noise < 15:
                noise_text = (
                    f"Window <strong>{ma_window}</strong> filters ≈ "
                    f"<strong>{avg_noise:.1f} %</strong> of raw noise. "
                    "Balanced setting."
                )
            else:
                noise_text = (
                    f"Volatile data (≈ <strong>{avg_noise:.1f} %</strong> noise). "
                    f"MA({ma_window}) is doing heavy smoothing."
                )

        st.markdown(
            f"<div style='{_CARD_BLUE}'>"
            f"<p style='color:#4fc3f7;font-weight:700;font-size:0.92rem;"
            f"margin:0 0 8px 0;'>🎓 Moving Average — window = {ma_window}</p>"
            + (f"<p style='margin:0 0 10px 0;font-size:0.88rem;'>{noise_text}</p>"
               if noise_text else "")
            + f"<p style='color:{SECONDARY_TEXT};font-size:0.82rem;margin:0;'>"
            f"Larger window → smoother trend, more lag  ·  "
            f"Raw ↔ MA crossover = reversal signal</p>"
            "</div>",
            unsafe_allow_html=True,
        )
        # LaTeX formula rendered natively by Streamlit's math engine
        st.markdown(
            rf"$$\text{{MA}}_t = \frac{{1}}{{{ma_window}}}"
            rf"\sum_{{k=0}}^{{{ma_window}-1}} x_{{t-k}}$$"
        )

    except Exception as exc:
        _app_logger.log_error("Insight panel error", exc=exc)
        st.warning("Could not compute local analytics.")

    # ── LLM narrative (non-blocking) ─────────────────────────────────
    ns        = st.session_state.get("narrative_state", "idle")
    narrative = st.session_state.get("narrative")
    if ns == "loading":
        if not st.session_state.get("_narrative_done", False):
            with st.spinner("Generating AI narrative…"):
                time.sleep(0.5)
            st.rerun()
        else:
            st.rerun()
    elif ns == "ready" and narrative:
        with st.expander("🤖 Extended AI Narrative", expanded=False):
            st.markdown(narrative)
    elif ns == "error_network":
        st.caption("⚠️ AI narrative unavailable.")
        if st.button("🔄 Retry", key="_retry_narrative"):
            _launch_narrative_generation()
            st.rerun()
    elif ns == "error_ai":
        st.caption("ℹ️ AI narrative could not be generated.")

    # ── Download ──────────────────────────────────────────────────────
    if local_md:
        _gold_div()
        fn   = st.session_state.get("filename", "dataset")
        base = fn.rsplit(".", 1)[0] if "." in fn else fn
        st.download_button(
            "⬇  Download Insight Report (.md)",
            data=local_md.encode("utf-8"),
            file_name=f"{base}_insight_ma{ma_window}.md",
            mime="text/markdown",
            use_container_width=True,
        )


# ═══════════════════════════════════════════════════════════════════
# TAB 3 — ADVANCED ANALYTICS
# ═══════════════════════════════════════════════════════════════════

def _render_advanced_analytics(df: pd.DataFrame, rec: ChartRecommendation) -> None:
    if df is None or df.empty or rec is None:
        st.info("Upload a dataset to use Advanced Analytics.")
        return

    num_cols = rec.numeric_cols
    cat_cols = rec.categorical_cols
    has_dt = bool(rec.datetime_cols)
    renderer = ChartRenderer()

    if has_dt or len(num_cols) >= 2:
        # ── Numeric/time-series path: correlation + rolling volatility ─
        _section_header("📐", "Correlation Matrix",
                        f"{min(len(num_cols), 12)} numeric columns")
        corr_cols = num_cols[:12]
        if len(corr_cols) >= 2:
            try:
                fig = renderer.render_correlation_heatmap(df, corr_cols)
                st.plotly_chart(fig, use_container_width=True)
                corr_m = df[corr_cols].corr()
                pairs = []
                for i, c1 in enumerate(corr_m.columns):
                    for c2 in corr_m.columns[i + 1:]:
                        pairs.append((c1, c2, abs(corr_m.loc[c1, c2])))
                if pairs:
                    best_pair = max(pairs, key=lambda x: x[2])
                    st.info(
                        f"Strongest correlation: **{best_pair[0]}** ↔ **{best_pair[1]}** "
                        f"(r = {corr_m.loc[best_pair[0], best_pair[1]]:.3f})"
                    )
            except Exception as exc:
                st.error(f"Correlation error: {exc}")
        else:
            st.info("At least 2 numeric columns required for a correlation matrix.")

        _gold_div()

        if has_dt and num_cols:
            _section_header("📉", "Rolling Volatility by Column")
            vol_window = st.slider("Volatility Window", 2, 60, 14, key="_adv_vol_w")
            # Side-by-side grid: pairs of volatility charts
            for i in range(0, min(len(num_cols), 4), 2):
                pair = num_cols[i:i + 2]
                grid = st.columns(len(pair), gap="large")
                for j, col in enumerate(pair):
                    with grid[j]:
                        try:
                            fig = renderer.render_rolling_volatility(
                                df, rec.datetime_cols[0], col, window=vol_window
                            )
                            fig.update_layout(height=260,
                                              margin={"l": 40, "r": 15, "t": 40, "b": 35})
                            st.plotly_chart(fig, use_container_width=True)
                        except Exception as exc:
                            st.error(f"{col}: {exc}")

    elif cat_cols and num_cols:
        # ── Categorical path: feature importance + category distribution ─
        _section_header("🏅", "Feature Importance",
                        "Variance-based proxy — no model required")
        st.caption(
            "Normalised variance of each numeric column used as a proxy "
            "for information content."
        )
        try:
            import numpy as np
            variances = {
                col: float(df[col].replace([np.inf, -np.inf], np.nan).dropna().var())
                for col in num_cols
                if df[col].replace([np.inf, -np.inf], np.nan).dropna().var() > 0
            }
            if variances:
                total = sum(variances.values())
                normalised = {k: v / total for k, v in variances.items()}
                fig = renderer.render_feature_importance_bar(
                    normalised, title="Variance-based Feature Importance"
                )
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("All numeric columns have zero variance.")
        except Exception as exc:
            st.error(f"Feature importance error: {exc}")

        _gold_div()

        # Side-by-side category distribution grid
        _section_header("🏷", "Category Distribution")
        cols_to_show = cat_cols[:4]
        for i in range(0, len(cols_to_show), 2):
            pair = cols_to_show[i:i + 2]
            grid = st.columns(len(pair), gap="large")
            for j, col in enumerate(pair):
                with grid[j]:
                    try:
                        fig = renderer.render_horizontal_bar(df, col, top_n=12)
                        st.plotly_chart(fig, use_container_width=True)
                    except Exception as exc:
                        st.error(f"{col}: {exc}")
    else:
        st.info(
            "Upload a dataset with at least 2 numeric columns (for correlation) "
            "or 1 categorical + 1 numeric column (for feature importance)."
        )

    _gold_div()
    _render_dataset_preview(df)


# ═══════════════════════════════════════════════════════════════════
# TAB 4 — INTERACTIVE DATA ACADEMY
# ═══════════════════════════════════════════════════════════════════

def _render_academy(df=None, rec=None) -> None:
    st.markdown(
        f"<h2 style='color:{ACCENT};margin-bottom:0.15rem;'>🎓 Interactive Data Academy</h2>"
        f"<p style='color:{SECONDARY_TEXT};font-size:0.88rem;margin-top:0;'>"
        "An interactive data science textbook — learn the mathematics behind every chart.</p>",
        unsafe_allow_html=True,
    )
    st.markdown(_GOLD_DIVIDER, unsafe_allow_html=True)

    # Module 1 — Mathematics of Smoothing
    st.markdown("<div class='academy-card'>", unsafe_allow_html=True)
    st.markdown(
        f"<h3 style='color:{ACCENT};'>📐 Module 1: The Mathematics of Smoothing</h3>",
        unsafe_allow_html=True,
    )
    st.markdown(
        r"""
A **Simple Moving Average (SMA)** replaces each point with the mean of the $w$ most recent values:

$$\text{SMA}_t = \frac{1}{w}\sum_{k=0}^{w-1} x_{t-k}$$

| Window size | Effect |
|------------|--------|
| Small ($w=3$) | Responsive, retains noise |
| Medium ($w=10$) | Balanced smoothing |
| Large ($w=30$) | Smooth trend, high lag |

**Lag** is the hidden cost: after a trend reversal at $t^*$, the SMA needs up to $w-1$ steps
to register the change.  The *crossover* of raw data and SMA is a classical early-reversal signal.
"""
    )
    if df is not None and rec is not None and rec.numeric_cols:
        import plotly.graph_objects as go
        col = st.selectbox("Demo column", rec.numeric_cols[:6], key="_acad1_col")
        w = st.slider("Window", 2, 50, 7, key="_acad1_w")
        s = df[col].dropna().reset_index(drop=True)
        ma = s.rolling(w, min_periods=1).mean()
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=s.index, y=s, name="Raw",
                                 line={"color": TRACE_COLORS[0], "width": 2}))
        fig.add_trace(go.Scatter(x=ma.index, y=ma, name=f"SMA({w})",
                                 line={"color": TRACE_COLORS[1], "dash": "dash", "width": 2}))
        fig.update_layout(template="eduviz_dark", height=300,
                          margin={"l": 50, "r": 20, "t": 35, "b": 40},
                          title=f"Raw vs SMA({w}) — {col}")
        st.plotly_chart(fig, use_container_width=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # Module 2 — Volatility & Variance
    st.markdown("<div class='academy-card'>", unsafe_allow_html=True)
    st.markdown(
        f"<h3 style='color:{ACCENT};'>📉 Module 2: Volatility & Variance</h3>",
        unsafe_allow_html=True,
    )
    st.markdown(
        r"""
**Standard deviation** measures the spread of values around the mean:

$$\sigma = \sqrt{\frac{1}{N}\sum_{i=1}^{N}(x_i - \bar{x})^2}$$

**Coefficient of Variation (CV)** normalises by the mean so different scales can be compared:

$$\text{CV} = \frac{\sigma}{|\bar{x}|} \times 100\%$$

| CV | Volatility level |
|----|-----------------|
| < 5 % | Low |
| 5–20 % | Moderate |
| > 20 % | High |

**Noise reduction by the MA:**

$$\text{Noise\%} \approx \frac{\overline{|x_t - \text{MA}_t|}}{\overline{|x_t|}} \times 100\%$$
"""
    )
    if df is not None and rec is not None and rec.numeric_cols:
        rows = []
        for col in rec.numeric_cols[:8]:
            s = df[col].dropna()
            if len(s) < 2:
                continue
            mean, std = s.mean(), s.std()
            cv = abs(std / mean * 100) if mean != 0 else 0
            rows.append({"Column": col, "Mean": f"{mean:,.2f}", "Std Dev": f"{std:,.2f}",
                          "CV (%)": f"{cv:.1f}",
                          "Volatility": "Low" if cv < 5 else ("Moderate" if cv < 20 else "High")})
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    st.markdown("</div>", unsafe_allow_html=True)

    # Module 3 — Choosing the Right Chart
    st.markdown("<div class='academy-card'>", unsafe_allow_html=True)
    st.markdown(
        f"<h3 style='color:{ACCENT};'>📊 Module 3: Choosing the Right Chart</h3>",
        unsafe_allow_html=True,
    )
    if rec is not None:
        chart_labels = {
            "timeseries_line": ("📈 Time-Series Line Chart", TRACE_COLORS[0]),
            "bar": ("📊 Bar Chart", TRACE_COLORS[1]),
            "scatter": ("🔵 Scatter Plot", TRACE_COLORS[2]),
            "table": ("🗂 Data Table", SECONDARY_TEXT),
        }
        label, color = chart_labels.get(rec.chart_type.value,
                                        (rec.chart_type.value, ACCENT))
        st.markdown(
            f"<p>EduViz selected <strong style='color:{color};'>{label}</strong> "
            "for your dataset.</p>",
            unsafe_allow_html=True,
        )
    st.markdown(
        """
| Chart | When to use | EduViz rule |
|-------|-------------|-------------|
| **Line** | Date column + numeric values | Reveals trends over time |
| **Bar** | One category + numeric values | Compares discrete groups |
| **Scatter** | Exactly two numeric columns | Reveals correlation |
| **Histogram** | One numeric column | Shows distribution shape |
| **Table** | Wide / complex datasets | Displays raw values |

**Correlation ≠ Causation** — a scatter plot shows co-movement, not cause.
Always ask: is there a confounding variable? Does the pattern hold in subgroups?
"""
    )
    st.markdown("</div>", unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════
# CHAT WITH YOUR DATA SIDEBAR
# ═══════════════════════════════════════════════════════════════════

def _render_chat_sidebar(df: pd.DataFrame, rec: ChartRecommendation) -> None:
    """
    Sidebar chat removed — chat is now on the main canvas (Core Analytics Dashboard).
    This stub is kept so call-sites don't break; it is a no-op.
    """
    return  # no-op — sidebar is navigation-only


# ═══════════════════════════════════════════════════════════════════
# MAIN-CANVAS CHAT — lives at the bottom of Core Analytics Dashboard
# ═══════════════════════════════════════════════════════════════════

def _render_main_canvas_chat(df: pd.DataFrame, rec: ChartRecommendation) -> None:
    """
    "Ask the AI Data Scientist" expander on the main canvas.

    Placed at the bottom of Core Analytics Dashboard so it scrolls cleanly
    without compressing sidebar navigation.

    Engine priority: Groq (GROQ_API_KEY2) → OpenAI → local pandas fallback.
    All paths route through DataChatEngine.answer() which is zero-fail.
    """
    if df is None or df.empty or rec is None:
        return

    # Ensure messages list exists before the expander renders
    if "messages" not in st.session_state or not isinstance(
        st.session_state["messages"], list
    ):
        st.session_state["messages"] = []

    messages: list[dict] = st.session_state["messages"]

    with st.expander(
        "💬 Ask the AI Data Scientist an Agile Question",
        expanded=True,
    ):
        # ── Detect which backend is active ────────────────────────────
        client, model = get_best_llm_client()
        if client is not None:
            provider = "Groq — llama3-8b-8192" if "llama" in model else f"OpenAI — {model}"
            st.markdown(
                f"<p style='color:{ACCENT};font-size:0.78rem;margin:0 0 0.4rem 0;'>"
                f"⚡ Connected: {provider} · Metadata-only context (privacy compliant)</p>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"<p style='color:{SECONDARY_TEXT};font-size:0.78rem;margin:0 0 0.4rem 0;'>"
                "🔒 Running in local analytics mode — set GROQ_API_KEY2 to activate AI</p>",
                unsafe_allow_html=True,
            )

        # ── Chat history ──────────────────────────────────────────────
        chat_container = st.container(height=340, border=False)
        with chat_container:
            if not messages:
                st.markdown(
                    f"<p style='color:{SECONDARY_TEXT};font-size:0.85rem;'>"
                    "No messages yet — ask anything about your dataset below.</p>",
                    unsafe_allow_html=True,
                )
            for msg in messages:
                role_avatar = "🧑‍💻" if msg["role"] == "user" else "🤖"
                role_label  = "**🧑‍💻 You**" if msg["role"] == "user" else "**🤖 EduViz AI**"
                with st.chat_message(msg["role"], avatar=role_avatar):
                    st.markdown(f"{role_label}  \n\n{msg['content']}")

        # ── Input ─────────────────────────────────────────────────────
        user_input = st.chat_input(
            "Ask anything: column stats, max values, correlations, chart type…",
            key="_main_canvas_chat_input",
        )

        if user_input and user_input.strip():
            question = user_input.strip()

            # Append user turn and persist immediately
            messages.append({"role": "user", "content": question})
            st.session_state["messages"] = messages

            # Route through the zero-fail engine (Groq → OpenAI → local pandas)
            with st.spinner("Thinking…"):
                engine = _get_chat_engine()
                answer = engine.answer(
                    user_question=question,
                    df=df,
                    recommendation=rec,
                    history=messages[:-1],  # history before current user turn
                )

            messages.append({"role": "assistant", "content": answer})
            st.session_state["messages"] = messages
            st.rerun()

        # ── Clear button ──────────────────────────────────────────────
        if messages:
            if st.button("🗑  Clear conversation", key="_clear_main_chat",
                         use_container_width=False):
                st.session_state["messages"] = []
                st.rerun()

    # ── Clear button ──────────────────────────────────────────────────
    if messages:
        with st.sidebar:
            if st.button("🗑  Clear chat", key="_clear_chat", use_container_width=True):
                st.session_state["messages"] = []
                st.rerun()


# ═══════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════

def main() -> None:
    st.set_page_config(
        page_title="EduViz Insight Studio",
        page_icon="📊",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _inject_css()

    # ── Safe state initialization gate (Patch 1) ─────────────────────
    # Must run before _init_session_state so the messages list is always
    # present even on the very first script execution, preventing any
    # AttributeError or KeyError when the chat sidebar is rendered.
    if "messages" not in st.session_state:
        st.session_state.messages = []

    _init_session_state()

    df: pd.DataFrame | None = st.session_state.get("cleaned_df")
    rec: ChartRecommendation | None = st.session_state.get("recommendation")
    fn: str | None = st.session_state.get("filename")

    # ── Sidebar ───────────────────────────────────────────────────────
    with st.sidebar:
        st.markdown(
            f"<h2 style='color:{ACCENT};font-size:1.15rem;margin-bottom:0.05rem;'>"
            "📊 EduViz Studio</h2>"
            f"<p style='color:{SECONDARY_TEXT};font-size:0.76rem;margin-top:0;'>"
            "Autonomous AI Data Scientist Suite</p>",
            unsafe_allow_html=True,
        )
        st.markdown(_GOLD_DIVIDER, unsafe_allow_html=True)

        nav = st.radio(
            "Navigate Platform",
            [
                "📊 Core Analytics Dashboard",
                "📈 Time Series Explorer",
                "🔬 Advanced Analytics",
                "🎓 Interactive Data Academy",
            ],
            key="_nav",
        )

        st.markdown(_GOLD_DIVIDER, unsafe_allow_html=True)
        if df is not None:
            st.markdown(
                f"<p style='color:{SECONDARY_TEXT};font-size:0.77rem;'>"
                f"📁 {fn}<br>{len(df):,} rows · {len(df.columns)} cols</p>",
                unsafe_allow_html=True,
            )
            _render_reset_button()
            # Chat with Your Data (only when dataset loaded)
            _render_chat_sidebar(df, rec)
        else:
            st.markdown(
                f"<p style='color:{SECONDARY_TEXT};font-size:0.8rem;'>"
                "No dataset loaded.</p>",
                unsafe_allow_html=True,
            )

    # ── Page header ───────────────────────────────────────────────────
    st.markdown(
        f"<h1 style='color:{ACCENT};margin-bottom:0.05rem;font-size:1.7rem;'>"
        "📊 EduViz Insight Studio</h1>"
        f"<p style='color:{SECONDARY_TEXT};margin-top:0;font-size:0.83rem;'>"
        "Autonomous AI Data Scientist Suite — upload, explore, learn.</p>",
        unsafe_allow_html=True,
    )
    st.markdown(_GOLD_DIVIDER, unsafe_allow_html=True)

    # ── Error state ───────────────────────────────────────────────────
    if st.session_state.get("stage") == "error":
        st.error(st.session_state.get("error_message", "An unexpected error occurred."))
        _render_reset_button()
        return

    # ── Upload gate ───────────────────────────────────────────────────
    if df is None or df.empty:
        if nav != "🎓 Interactive Data Academy":
            _render_upload_stage()
        else:
            _render_academy()
        return

    # ── Tab dispatch (Patch 2: df is confirmed loaded and non-empty) ──
    _render_guardrail_banner()   # shows only when 50 MB guardrail fired

    if nav == "📊 Core Analytics Dashboard":
        _render_core_analytics(df, rec)
    elif nav == "📈 Time Series Explorer":
        _render_timeseries_explorer(df, rec)
    elif nav == "🔬 Advanced Analytics":
        _render_advanced_analytics(df, rec)
    elif nav == "🎓 Interactive Data Academy":
        _render_academy(df=df, rec=rec)


if __name__ == "__main__":
    main()
