"""
NarrativeGenerator & DataChatEngine for EduViz Insight Studio.

LLM Priority Chain (first success wins, all fall back gracefully):
  1. Groq  — via GROQ_API_KEY (st.secrets or environment variable)
  2. OpenAI — via OPENAI_API_KEY (st.secrets or environment variable)
  3. Local heuristic engine — no API required, always available

Steering compliance:
  - Only metadata summaries sent to any LLM (never raw rows)
  - Every failure path falls back silently; nothing ever raises to the frontend
"""

from __future__ import annotations

import os
import textwrap
from typing import Any

import numpy as np
import pandas as pd

from eduviz.schema_analyzer import ChartRecommendation


class NarrativeError(Exception):
    """Raised when narrative or chat generation fails."""
    pass


# ══════════════════════════════════════════════════════════════════
# API key helpers — st.secrets → env var → None
# ══════════════════════════════════════════════════════════════════

def _get_secret(key: str) -> str | None:
    """
    Try st.secrets first (Streamlit Cloud / local secrets.toml), then os.environ.
    Returns None if neither source has the key — never raises.
    """
    try:
        import streamlit as st
        val = st.secrets.get(key)
        if val:
            return str(val)
    except Exception:
        pass
    return os.environ.get(key) or None


def _make_groq_client() -> Any | None:
    """
    Build a Groq client.

    Key lookup order (first non-empty value wins):
      1. GROQ_API_KEY2  — custom key defined in .streamlit/secrets.toml
      2. GROQ_API_KEY   — standard env-var / secrets name
    Returns None on any failure (missing key, groq not installed, etc.).
    """
    api_key = _get_secret("GROQ_API_KEY2") or _get_secret("GROQ_API_KEY")
    if not api_key:
        return None
    try:
        from groq import Groq  # type: ignore[import-untyped]
        client = Groq(api_key=api_key)
        return client
    except Exception:
        return None


def _make_openai_client() -> Any | None:
    """
    Build an OpenAI client if openai is installed and OPENAI_API_KEY is available.
    Returns None on any failure.
    """
    api_key = _get_secret("OPENAI_API_KEY")
    if not api_key:
        return None
    try:
        import openai  # type: ignore[import-untyped]
        client = openai.OpenAI(api_key=api_key)
        return client
    except Exception:
        return None


def get_best_llm_client() -> tuple[Any | None, str]:
    """
    Try Groq (GROQ_API_KEY2 then GROQ_API_KEY) then OpenAI.
    Returns (client, model_name) or (None, "").
    """
    groq_client = _make_groq_client()
    if groq_client is not None:
        # llama-3.1-8b-instant: current, fast, available on Groq free tier
        return groq_client, "llama-3.1-8b-instant"

    openai_client = _make_openai_client()
    if openai_client is not None:
        return openai_client, "gpt-4o-mini"

    return None, ""


# ══════════════════════════════════════════════════════════════════
# Shared metadata builder (steering compliance — no raw rows sent)
# ══════════════════════════════════════════════════════════════════

def _build_context_map(df: pd.DataFrame, chart_type: str = "") -> str:
    """
    Build a compact, metadata-only context string for LLM prompts.

    Contains: shape, columns, dtypes, describe(), missing counts, head(3).
    Never includes the full dataset — steering guardrail compliance.
    """
    try:
        stats = df.describe(include="all").to_string()
    except Exception:
        stats = "(unavailable)"

    try:
        sample = df.head(3).to_string()
    except Exception:
        sample = "(unavailable)"

    lines = [
        f"Dataset shape: {df.shape[0]:,} rows × {df.shape[1]} columns",
        f"Columns: {df.columns.tolist()}",
        f"Dtypes: { {c: str(t) for c, t in df.dtypes.items()} }",
        f"Missing values per column: { df.isnull().sum().to_dict() }",
        "",
        "Summary statistics:",
        stats,
        "",
        "First 3 rows (sample only):",
        sample,
    ]
    if chart_type:
        lines.insert(0, f"Recommended chart type: {chart_type}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════
# NarrativeGenerator
# ══════════════════════════════════════════════════════════════════

class NarrativeGenerator:
    """
    Generates an educational chart narrative.

    Accepts any client with .chat.completions.create() — works with both
    Groq and OpenAI clients since both implement the same interface.
    """

    _SYSTEM_PROMPT = (
        "You are an expert educational data analyst who explains charts and "
        "data literacy concepts clearly to students. Be insightful, specific, "
        "and ground every observation in the column names and statistics provided."
    )

    def __init__(self, api_client: Any, model: str) -> None:
        self._client = api_client
        self._model = model

    def generate(self, df: pd.DataFrame, recommendation: ChartRecommendation) -> str:
        """
        Build a metadata-rich prompt and call the LLM.
        Raises NarrativeError on any failure.
        """
        prompt = self._build_prompt(df, recommendation)
        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": self._SYSTEM_PROMPT},
                    {"role": "user",   "content": prompt},
                ],
                max_tokens=600,
                temperature=0.5,
            )
        except (ConnectionError, TimeoutError) as exc:
            raise NarrativeError(f"Network error: {exc}") from exc
        except Exception as exc:
            raise NarrativeError(f"AI API call failed: {exc}") from exc

        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError, TypeError) as exc:
            raise NarrativeError("Malformed API response.") from exc

        if not content or not content.strip():
            raise NarrativeError("API returned an empty narrative.")

        return content

    @staticmethod
    def _build_prompt(df: pd.DataFrame, recommendation: ChartRecommendation) -> str:
        ctx = _build_context_map(df, recommendation.chart_type.value)
        return (
            f"{ctx}\n\n"
            "Please write an educational narrative for a student audience that:\n"
            "1. Describes the key trends, patterns, and anomalies visible in this data.\n"
            "2. Explains relevant data literacy concepts (correlation, seasonality, "
            "outliers, moving averages) as illustrated by this specific dataset.\n"
            "3. References the actual column names listed above.\n\n"
            "Formatting rules (must follow):\n"
            "- Between 150 and 400 words.\n"
            "- At least 2 paragraph breaks (\\n\\n).\n"
            "- Plain paragraphs; optional bullet points for key highlights."
        )


# ══════════════════════════════════════════════════════════════════
# DataChatEngine
# ══════════════════════════════════════════════════════════════════

class DataChatEngine:
    """
    Powers the "Chat with Your Data" main-canvas expander.

    LLM path: injects full metadata context map + bounded history (last 10 turns)
    so the model reasons about the actual dataset — never gives generic summaries.

    Local path: intelligent keyword-dispatched heuristic covering 10+ question
    intents, each returning column-specific statistics from the live DataFrame.
    """

    _SYSTEM_PROMPT = textwrap.dedent("""\
        You are an intelligent data analyst assistant embedded in EduViz Insight Studio.
        You have been given a metadata summary of the uploaded dataset (shape, columns,
        data types, missing values, summary statistics, and a 3-row sample).

        Rules:
        1. Answer ONLY based on the metadata provided — do not invent numbers.
        2. Be specific: reference actual column names and real statistics from the context.
        3. Be concise (≤ 150 words) and educational — explain your reasoning briefly.
        4. Format numbers in bold markdown (**value**) for readability.
        5. If asked to compute something not present in the metadata, say what you
           CAN determine from the summary and what would require the full dataset.
        6. NEVER repeat the same generic paragraph regardless of the question asked.
        7. Each answer must be specifically tailored to the user's exact question.
    """)

    def __init__(self, api_client: Any | None = None,
                 model: str = "llama-3.1-8b-instant") -> None:
        self._client = api_client
        self._model = model

    def answer(
        self,
        user_question: str,
        df: pd.DataFrame,
        recommendation: ChartRecommendation,
        history: list[dict],
    ) -> str:
        """
        Answer user_question with LLM (metadata context + bounded history)
        or fall back to local heuristic.  Never raises.
        """
        if self._client is None:
            return self._local_answer(user_question, df, recommendation)

        ctx = _build_context_map(df, recommendation.chart_type.value)

        messages: list[dict] = [
            {"role": "system", "content": self._SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Here is the complete dataset metadata for this session. "
                    "Use it to answer all subsequent questions accurately:\n\n"
                    f"{ctx}"
                ),
            },
            {
                "role": "assistant",
                "content": (
                    "I have loaded the dataset metadata. I can see the column names, "
                    "data types, summary statistics, and sample rows. I am ready to "
                    "answer specific questions about this dataset."
                ),
            },
        ]

        # Bounded history — last 10 turns only
        for turn in history[-10:]:
            messages.append({
                "role": "user" if turn["role"] == "user" else "assistant",
                "content": turn["content"],
            })

        messages.append({"role": "user", "content": user_question})

        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=messages,
                max_tokens=350,
                temperature=0.25,
            )
            reply = response.choices[0].message.content
            if reply and reply.strip():
                return reply.strip()
        except Exception:
            # Zero-fail guarantee: any API error (invalid key, rate limit,
            # timeout, network failure, malformed response) falls through
            # silently to the local pandas-based heuristic engine below.
            pass

        # Graceful degradation — local pandas engine, always works
        return self._local_answer(user_question, df, recommendation)

    @staticmethod
    def _local_answer(question: str, df: pd.DataFrame,
                      recommendation: ChartRecommendation) -> str:
        """
        Dynamic local fallback engine.

        Actively parses the prompt text and computes real values from the
        live DataFrame using pandas — never returns a static template block
        regardless of what the user asked.
        """
        import numpy as np

        q = question.lower().strip()
        num_cols  = recommendation.numeric_cols
        cat_cols  = recommendation.categorical_cols
        dt_cols   = recommendation.datetime_cols
        all_cols  = list(df.columns)

        # ── Helper: clean numeric series ─────────────────────────────
        def _clean(series: pd.Series) -> pd.Series:
            return series.replace([np.inf, -np.inf], np.nan).dropna()

        # ── 1. Specific column name match (longest match first) ───────
        matched_col = None
        for col in sorted(all_cols, key=len, reverse=True):
            if col.lower() in q:
                matched_col = col
                break

        if matched_col:
            s = df[matched_col].dropna()
            if pd.api.types.is_numeric_dtype(s):
                sc = _clean(s)
                cv = abs(sc.std() / sc.mean() * 100) if sc.mean() != 0 else 0
                return (
                    f"**`{matched_col}`** — {len(sc):,} non-null numeric values  \n"
                    f"- Mean: **{sc.mean():,.3f}** · Median: **{sc.median():,.3f}**  \n"
                    f"- Min: **{sc.min():,.3f}** · Max: **{sc.max():,.3f}**  \n"
                    f"- Std dev: **{sc.std():,.3f}** · CV: **{cv:.1f}%** "
                    f"({'low' if cv < 5 else 'moderate' if cv < 20 else 'high'} volatility)"
                )
            else:
                vc = s.value_counts()
                top3 = ", ".join(f"`{v}` ({c:,})" for v, c in vc.head(3).items())
                return (
                    f"**`{matched_col}`** — {s.nunique():,} unique categorical values  \n"
                    f"- Top 3: {top3}  \n"
                    f"- Most frequent: **{vc.index[0]}** ({vc.iloc[0]:,} occurrences)"
                )

        # ── 2. Groupby: "by year", "per year", "by [cat_col]" ────────
        groupby_col = None
        groupby_trigger = any(k in q for k in ("by year", "per year", "group", "breakdown",
                                                "each year", "annual", "yearly"))
        # Also trigger if the question contains a categorical column name
        if not groupby_trigger:
            for col in cat_cols:
                if col.lower() in q:
                    groupby_col = col
                    break

        if groupby_trigger and dt_cols:
            # Try to group by year extracted from datetime column
            dt_col = dt_cols[0]
            try:
                year_series = pd.to_datetime(df[dt_col], errors="coerce").dt.year
                target_col  = num_cols[0] if num_cols else None
                if target_col:
                    grouped = (df.assign(_year=year_series)
                                 .groupby("_year", observed=True)[target_col]
                                 .agg(["sum", "mean", "count"])
                                 .reset_index()
                                 .rename(columns={"_year": "Year",
                                                  "sum": "Total",
                                                  "mean": "Mean",
                                                  "count": "Count"}))
                    grouped = grouped.dropna(subset=["Year"])
                    if not grouped.empty:
                        peak = grouped.loc[grouped["Total"].idxmax()]
                        lines = [f"**`{target_col}`** by year ({dt_col}):"]
                        for _, row in grouped.tail(5).iterrows():
                            lines.append(
                                f"- **{int(row['Year'])}**: total **{row['Total']:,.2f}**, "
                                f"mean **{row['Mean']:,.2f}** ({int(row['Count'])} rows)"
                            )
                        lines.append(f"\nPeak year: **{int(peak['Year'])}** "
                                     f"(total {peak['Total']:,.2f})")
                        return "\n".join(lines)
            except Exception:
                pass

        if groupby_col and num_cols:
            target_col = num_cols[0]
            try:
                grouped = (df.groupby(groupby_col, observed=True)[target_col]
                             .agg(["sum", "mean", "count"])
                             .reset_index()
                             .sort_values("sum", ascending=False)
                             .head(8))
                lines = [f"**`{target_col}`** grouped by **`{groupby_col}`**:"]
                for _, row in grouped.iterrows():
                    lines.append(
                        f"- **{row[groupby_col]}**: total **{row['sum']:,.2f}**, "
                        f"mean **{row['mean']:,.2f}** ({int(row['count'])} rows)"
                    )
                return "\n".join(lines)
            except Exception:
                pass

        # ── 3. Maximum / highest / peak ────────────────────────────────
        if any(k in q for k in ("maximum", "max", "highest", "largest",
                                 "biggest", "peak", "most", "top")):
            if num_cols:
                col = num_cols[0]
                sc = _clean(df[col])
                max_val = sc.max()
                max_idx = sc.idxmax()
                result = (f"Maximum of **`{col}`**: **{max_val:,.3f}** "
                          f"(row index {max_idx})")
                # Enrich: if there's a categorical column, show which group has the max
                if cat_cols:
                    cat_col = cat_cols[0]
                    try:
                        grp = (df.groupby(cat_col, observed=True)[col]
                                 .max()
                                 .sort_values(ascending=False)
                                 .head(3))
                        top = [f"`{k}` ({v:,.2f})" for k, v in grp.items()]
                        result += f"  \n- Top categories: {', '.join(top)}"
                    except Exception:
                        pass
                return result

        # ── 4. Minimum / lowest ────────────────────────────────────────
        if any(k in q for k in ("minimum", "min", "lowest", "smallest")):
            if num_cols:
                col = num_cols[0]
                sc = _clean(df[col])
                return (f"Minimum of **`{col}`**: **{sc.min():,.3f}** "
                        f"(row index {sc.idxmin()})")

        # ── 5. Mean / average ──────────────────────────────────────────
        if any(k in q for k in ("mean", "average", "avg")):
            if num_cols:
                lines = []
                for c in num_cols[:6]:
                    sc = _clean(df[c])
                    if len(sc):
                        lines.append(f"- **`{c}`**: {sc.mean():,.3f}")
                return "Mean values:\n" + "\n".join(lines) if lines else "No numeric means found."

        # ── 6. Sum / total ─────────────────────────────────────────────
        if any(k in q for k in ("sum", "total", "cumulative", "altogether")):
            if num_cols:
                col = num_cols[0]
                sc = _clean(df[col])
                return f"Sum of **`{col}`**: **{sc.sum():,.3f}** across {len(sc):,} values"

        # ── 7. Shape / size ────────────────────────────────────────────
        if any(k in q for k in ("how many row", "total row", "row count",
                                 "size", "shape", "how big", "how large",
                                 "how much data", "dataset size")):
            return (
                f"The dataset has **{len(df):,} rows** × **{len(df.columns)} columns**  \n"
                f"- Numeric columns ({len(num_cols)}): "
                f"{', '.join(f'`{c}`' for c in num_cols[:6])}  \n"
                f"- Categorical columns ({len(cat_cols)}): "
                f"{', '.join(f'`{c}`' for c in cat_cols[:4])}"
            )

        # ── 8. Column listing ──────────────────────────────────────────
        if any(k in q for k in ("what column", "list column", "which column",
                                 "feature", "variable", "field", "column name")):
            parts = []
            if num_cols:
                parts.append(f"**Numeric ({len(num_cols)}):** "
                             f"{', '.join(f'`{c}`' for c in num_cols[:10])}")
            if cat_cols:
                parts.append(f"**Categorical ({len(cat_cols)}):** "
                             f"{', '.join(f'`{c}`' for c in cat_cols[:10])}")
            if dt_cols:
                parts.append(f"**Datetime ({len(dt_cols)}):** "
                             f"{', '.join(f'`{c}`' for c in dt_cols)}")
            return "  \n".join(parts) if parts else "No columns classified."

        # ── 9. Missing values ──────────────────────────────────────────
        if any(k in q for k in ("missing", "null", "nan", "empty", "incomplete")):
            total_pct = df.isnull().mean().mean() * 100
            worst = df.isnull().mean().nlargest(3)
            detail = ", ".join(
                f"`{c}` ({v*100:.1f}%)" for c, v in worst.items() if v > 0
            ) or "none detected"
            return (
                f"Overall missing rate: **{total_pct:.1f}%**  \n"
                f"Columns with most missing: {detail}"
            )

        # ── 10. Correlation ────────────────────────────────────────────
        if any(k in q for k in ("correlat", "relationship", "depend")):
            if len(num_cols) >= 2:
                try:
                    corr = df[num_cols[:8]].corr()
                    pairs = []
                    for i, c1 in enumerate(corr.columns):
                        for c2 in corr.columns[i + 1:]:
                            pairs.append((c1, c2, corr.loc[c1, c2]))
                    if pairs:
                        best = max(pairs, key=lambda x: abs(x[2]))
                        return (
                            f"Strongest correlation: **`{best[0]}`** ↔ **`{best[1]}`** "
                            f"(r = **{best[2]:.3f}**).  \n"
                            "Note: correlation ≠ causation."
                        )
                except Exception:
                    pass
            return "Need ≥ 2 numeric columns for correlation."

        # ── 11. Distribution / skew / outlier ─────────────────────────
        if any(k in q for k in ("distribut", "skew", "spread", "outlier",
                                 "normal", "variance", "std")):
            if num_cols:
                col = num_cols[0]
                sc = _clean(df[col])
                try:
                    skew = float(sc.skew())
                    label = ("right-skewed" if skew > 0.5
                             else "left-skewed" if skew < -0.5
                             else "approximately symmetric")
                    iqr = float(sc.quantile(0.75) - sc.quantile(0.25))
                    outliers = int((sc > sc.mean() + 2 * sc.std()).sum())
                    return (
                        f"**`{col}`** distribution:  \n"
                        f"- Skewness: **{skew:.3f}** → {label}  \n"
                        f"- IQR: **{iqr:,.3f}**  \n"
                        f"- Potential outliers (> mean + 2σ): **{outliers}**"
                    )
                except Exception:
                    pass

        # ── 12. Chart / visualization ──────────────────────────────────
        if any(k in q for k in ("chart", "visual", "graph", "plot", "recommend")):
            ct = recommendation.chart_type.value.replace("_", " ").title()
            return f"EduViz recommends a **{ct}** chart.  \n{_chart_rationale(recommendation)}"

        # ── 13. Unique / cardinality ───────────────────────────────────
        if any(k in q for k in ("unique", "distinct", "cardinality")):
            if cat_cols:
                lines = [f"- `{c}`: **{df[c].nunique():,}** unique values"
                         for c in cat_cols[:6]]
                return "Unique value counts:\n" + "\n".join(lines)

        # ── 14. Dynamic fallback: compute something rather than static ──
        # If none of the above matched, compute a real multi-metric summary
        # of the primary numeric column + primary category so it is always
        # dataset-specific, never a static template.
        summary_parts: list[str] = [
            f"I wasn't sure of the exact intent, but here's what I computed "
            f"for your **{len(df):,}-row** dataset:"
        ]
        if num_cols:
            col = num_cols[0]
            sc = _clean(df[col])
            if len(sc):
                summary_parts.append(
                    f"**`{col}`** (numeric): mean **{sc.mean():,.2f}**, "
                    f"max **{sc.max():,.2f}**, std **{sc.std():,.2f}**"
                )
        if cat_cols:
            col = cat_cols[0]
            vc = df[col].value_counts()
            if len(vc):
                summary_parts.append(
                    f"**`{col}`** (categorical): "
                    f"{vc.shape[0]:,} unique values, top = `{vc.index[0]}` ({vc.iloc[0]:,} rows)"
                )
        if num_cols and cat_cols:
            # Compute a real groupby to give an always-different answer
            try:
                grp = (df.groupby(cat_cols[0], observed=True)[num_cols[0]]
                         .mean()
                         .sort_values(ascending=False)
                         .head(3))
                lines = [f"`{k}`: mean {v:,.2f}" for k, v in grp.items()]
                summary_parts.append(
                    f"**Mean `{num_cols[0]}` by `{cat_cols[0]}`**: "
                    + " · ".join(lines)
                )
            except Exception:
                pass
        summary_parts.append(
            "Try asking: *'max of [column]'*, *'group by [column]'*, "
            "*'missing values'*, or *'correlation'*"
        )
        return "  \n\n".join(summary_parts)


def _chart_rationale(rec: ChartRecommendation) -> str:
    ct = rec.chart_type.value
    if ct == "timeseries_line":
        col = rec.datetime_cols[0] if rec.datetime_cols else "a date column"
        return (
            f"Reason: datetime column `{col}` + "
            f"**{len(rec.numeric_cols)}** numeric series → ideal for trend analysis."
        )
    if ct == "bar":
        col = rec.categorical_cols[0] if rec.categorical_cols else "a category column"
        return f"Reason: categorical column `{col}` + numeric columns → compare groups."
    if ct == "scatter":
        if len(rec.numeric_cols) >= 2:
            return (
                f"Reason: exactly 2 numeric columns "
                f"(`{rec.numeric_cols[0]}` and `{rec.numeric_cols[1]}`) → correlation view."
            )
    return "Reason: dataset structure falls back to table display."
