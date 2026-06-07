"""
EduViz Insight Studio – design token constants and Plotly dark-mode template.

Importing this module registers the ``"eduviz_dark"`` Plotly template and sets
it as the global default so that every subsequently created Plotly figure
automatically inherits the dark-mode styling with high-contrast colours.
"""

import plotly.graph_objects as go
import plotly.io as pio

# ---------------------------------------------------------------------------
# Design token constants
# ---------------------------------------------------------------------------

PAGE_BG        = "#0d1b2a"   # deep navy  – page / paper background
SURFACE_BG     = "#1b2a3b"   # slate      – plot area / card background
ACCENT         = "#c9a84c"   # gold       – primary accent / first trace colour
BODY_TEXT      = "#e8edf2"   # light slate – primary text (high contrast on navy)
SECONDARY_TEXT = "#8fa3b1"   # muted slate – secondary / axis text
GRID_COLOR     = "#344d63"   # visible but subtle grid lines on SURFACE_BG
MIN_CHART_W    = 600         # pixels – minimum chart width
MIN_CHART_H    = 400         # pixels – minimum chart height

# ---------------------------------------------------------------------------
# High-visibility trace colour palette
# These colours all have strong contrast against PAGE_BG (#0d1b2a) and
# SURFACE_BG (#1b2a3b), so traces never disappear into the background.
# ---------------------------------------------------------------------------
TRACE_COLORS = [
    "#c9a84c",   # gold (accent) – primary series
    "#4fc3f7",   # sky blue      – secondary series
    "#81c784",   # soft green    – tertiary series
    "#f48fb1",   # rose pink     – quaternary series
    "#ffb74d",   # amber         – quinary series
    "#ce93d8",   # lavender      – senary series
    "#80cbc4",   # teal          – septenary series
    "#ef9a9a",   # salmon red    – octonary series
]

# ---------------------------------------------------------------------------
# Plotly template registration
# ---------------------------------------------------------------------------

pio.templates["eduviz_dark"] = go.layout.Template(
    layout=go.Layout(
        # Backgrounds
        paper_bgcolor=PAGE_BG,
        plot_bgcolor=SURFACE_BG,

        # All text: title, axis labels, tick labels, legend
        font={"color": BODY_TEXT, "family": "Inter, Arial, sans-serif"},

        # Trace colour cycle – ensures lines/bars are always visible
        colorway=TRACE_COLORS,

        # X-axis: visible gridlines, white tick labels, no bleed-through zero line
        xaxis={
            "gridcolor": GRID_COLOR,
            "gridwidth": 1,
            "linecolor": GRID_COLOR,
            "tickcolor": BODY_TEXT,
            "tickfont": {"color": BODY_TEXT},
            "title": {"font": {"color": BODY_TEXT}},
            "zerolinecolor": GRID_COLOR,
            "zerolinewidth": 1,
        },

        # Y-axis: same treatment
        yaxis={
            "gridcolor": GRID_COLOR,
            "gridwidth": 1,
            "linecolor": GRID_COLOR,
            "tickcolor": BODY_TEXT,
            "tickfont": {"color": BODY_TEXT},
            "title": {"font": {"color": BODY_TEXT}},
            "zerolinecolor": GRID_COLOR,
            "zerolinewidth": 1,
        },

        # Title: bright white so it stands out
        title={"font": {"color": "#ffffff", "size": 16}},

        # Legend: readable on the dark background
        legend={
            "bgcolor": "rgba(13,27,42,0.7)",   # semi-transparent PAGE_BG
            "bordercolor": GRID_COLOR,
            "borderwidth": 1,
            "font": {"color": BODY_TEXT},
        },
    )
)

# Make every new Plotly figure inherit this template automatically.
pio.templates.default = "eduviz_dark"
