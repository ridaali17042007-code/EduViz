# Design Document: EduViz Insight Studio

## Overview

EduViz Insight Studio is a single-page Python web application built on Streamlit that allows
students, educators, and researchers to upload tabular scientific or medical datasets and
immediately receive an interactive Plotly chart paired with an AI-generated educational narrative.
The application is entirely server-rendered — there is no separate frontend build step — and all
user state is managed through Streamlit's `st.session_state` mechanism.

The system is decomposed into five backend pipeline stages (Upload Validation → Data Ingestion →
Data Cleaning → Schema Analysis → Narrative Generation) and two frontend rendering layers (Chart
Renderer and Dashboard layout). Each stage is implemented as a self-contained Python module with
a clear interface, making individual components independently testable.

### Key Design Decisions

- **Streamlit as the full-stack framework.** Streamlit eliminates the need for a separate React or
  JavaScript frontend. All interactivity (sliders, buttons, expanders) is expressed in Python and
  server-rendered.
- **`st.session_state` for session persistence.** All pipeline outputs (raw bytes, Cleaned
  Dataset, schema recommendation, narrative, widget state) are stored in `st.session_state` so
  they survive Streamlit reruns (requirement 10.3).
- **Plotly Express + Graph Objects for charts.** Plotly is the only charting library referenced
  in the requirements (requirement 6.1). A single custom Plotly template encodes all dark-mode
  design tokens so that every chart automatically inherits the correct styling.
- **OpenAI-compatible API for narrative generation.** The Narrative Generator calls an AI
  language model over HTTP. The call is made asynchronously via `st.fragment` / background thread
  so the chart remains interactive while the narrative streams in (requirement 8.1).
- **Hypothesis as the property-based testing library.** Hypothesis is the de-facto standard PBT
  library for Python, with native Pandas integration via `hypothesis[pandas]`.

---

## Architecture

### Component Diagram

```mermaid
flowchart TD
    subgraph Browser
        UI[Streamlit UI\nDashboard]
    end

    subgraph Streamlit Server
        subgraph Pipeline
            UV[UploadValidator]
            DI[DataIngester]
            DC[DataCleaner]
            SA[SchemaAnalyzer]
            NG[NarrativeGenerator]
        end
        subgraph Rendering
            CR[ChartRenderer]
            SS[SessionStore\nst.session_state]
        end
        LOG[AppLogger]
    end

    subgraph External
        AI[AI Language Model API]
    end

    UI -->|file bytes| UV
    UV -->|validated bytes| DI
    DI -->|DataFrame| DC
    DC -->|Cleaned DataFrame| SA
    SA -->|ChartRecommendation| CR
    CR -->|fig object| UI
    DC -->|Cleaned DataFrame| NG
    SA -->|ChartRecommendation| NG
    NG -->|narrative text| UI
    SS <-->|read/write state| UI
    Pipeline --> LOG
    Rendering --> LOG
    NG -->|HTTP POST| AI
```

### Request / Response Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit UI
    participant UV as UploadValidator
    participant DI as DataIngester
    participant DC as DataCleaner
    participant SA as SchemaAnalyzer
    participant CR as ChartRenderer
    participant NG as NarrativeGenerator
    participant AI as AI API

    User->>UI: selects file
    UI->>UI: display loading indicator (< 500ms)
    UI->>UV: validate(file)
    alt invalid file
        UV-->>UI: ValidationError
        UI-->>User: error message
    else valid file
        UV-->>DI: raw bytes
        DI->>DC: DataFrame
        DC->>SA: Cleaned DataFrame
        SA-->>CR: ChartRecommendation
        CR-->>UI: Plotly figure (chart displayed)
        Note over UI,NG: chart is interactive immediately
        SA-->>NG: ChartRecommendation + Cleaned DataFrame
        NG->>AI: prompt (async)
        AI-->>NG: narrative text
        NG-->>UI: narrative text (sidebar updated)
    end
```

---

## Components and Interfaces

### 1. UploadValidator

Performs all pre-parsing validations before any file bytes are handed to the Data Ingester.

```python
class ValidationError(Exception):
    """Raised when a file fails upload validation."""
    pass

class UploadValidator:
    MAX_FILE_SIZE_BYTES: int = 50 * 1024 * 1024  # 50 MB
    ACCEPTED_EXTENSIONS: frozenset[str] = frozenset({".csv", ".xls", ".xlsx"})

    def validate(self, filename: str, file_bytes: bytes) -> None:
        """
        Validates the uploaded file.

        Raises ValidationError with a user-facing message if any check fails.
        Checks (in order): extension, size, emptiness.
        """
        ...
```

### 2. DataIngester

Parses validated file bytes into a Pandas DataFrame.

```python
class IngestionError(Exception):
    """Raised when a file cannot be parsed."""
    pass

class DataIngester:
    def ingest(self, filename: str, file_bytes: bytes) -> pd.DataFrame:
        """
        Parses a CSV or Excel file into a DataFrame.

        - CSV: uses pd.read_csv with UTF-8 / latin-1 fallback.
        - Excel (.xls / .xlsx): uses pd.read_excel, first worksheet only.

        Raises IngestionError with a descriptive message on parse failure.
        Returns a DataFrame with at least one row (empty-file check is in UploadValidator).
        """
        ...
```

### 3. DataCleaner

Normalizes a raw DataFrame into a Cleaned Dataset.

```python
class DataCleaner:
    DATE_COLUMN_PATTERNS: frozenset[str] = frozenset({
        "date", "datetime", "timestamp", "time",
        "week", "month", "year", "period"
    })

    def clean(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Returns a Cleaned Dataset.

        Transformations applied in order:
        1. Normalize column names (lowercase, whitespace → underscore, strip).
        2. Coerce numeric columns (non-convertible values become NaN).
        3. Parse date-named columns as datetime (retain original type on failure).
        4. Remove exact-duplicate rows.

        The operation is idempotent: clean(clean(df)) == clean(df) for all valid inputs.
        If df is empty, returns df unchanged.
        """
        ...
```

### 4. SchemaAnalyzer

Inspects the Cleaned Dataset and recommends a chart type.

```python
from dataclasses import dataclass
from enum import Enum

class ChartType(str, Enum):
    TIMESERIES_LINE = "timeseries_line"
    BAR = "bar"
    SCATTER = "scatter"
    TABLE = "table"

@dataclass(frozen=True)
class ChartRecommendation:
    chart_type: ChartType
    datetime_cols: list[str]
    numeric_cols: list[str]
    categorical_cols: list[str]

class SchemaAnalyzer:
    def analyze(self, df: pd.DataFrame) -> ChartRecommendation:
        """
        Classifies each column as datetime, numeric, or categorical.
        Applies priority-ordered chart-type rules (timeseries_line > bar > scatter > table).
        Returns a ChartRecommendation. Always returns one of the four defined ChartTypes.
        """
        ...
```

Column classification rules:
- **datetime**: dtype is already `datetime64`, or all non-null values parse via `pd.to_datetime`.
- **numeric**: dtype is numeric, or all non-null values convert via `pd.to_numeric`.
- **categorical**: all other columns.

### 5. ChartRenderer

Converts a Cleaned Dataset and a ChartRecommendation into a Plotly figure object.

```python
class RenderError(Exception):
    """Raised when a chart cannot be rendered."""
    pass

class ChartRenderer:
    def render(
        self,
        df: pd.DataFrame,
        recommendation: ChartRecommendation,
        ma_window: int = 7,
    ) -> go.Figure:
        """
        Dispatches to the appropriate render method based on chart_type.
        Applies the EduViz dark-mode Plotly template to the figure.
        Excludes all-null columns and logs a warning for each exclusion.
        If no renderable columns remain, raises RenderError.

        For timeseries_line: renders raw series + dashed MA overlay per numeric column.
        For bar: renders grouped bar chart.
        For scatter: renders scatter plot for the two numeric columns.
        For table: renders a Plotly Table trace.
        """
        ...

    def _compute_moving_average(
        self, series: pd.Series, window: int
    ) -> pd.Series:
        """
        Returns a rolling mean with min_periods=1.
        Returns an empty Series if the input has fewer than 2 points.
        Length equals length of input series.
        """
        ...
```

### 6. NarrativeGenerator

Calls the AI API and returns an educational narrative string.

```python
class NarrativeError(Exception):
    """Raised when narrative generation fails."""
    pass

class NarrativeGenerator:
    def __init__(self, api_client: Any, model: str) -> None: ...

    def generate(
        self,
        df: pd.DataFrame,
        recommendation: ChartRecommendation,
    ) -> str:
        """
        Builds a prompt that includes column names and summary statistics,
        then calls the AI API.

        Returns a narrative string between 150 and 400 words.
        Raises NarrativeError on network errors, API timeouts, or malformed responses.
        """
        ...
```

### 7. AppLogger

Thin wrapper around Python's standard `logging` module, providing ISO 8601 timestamps and
structured lifecycle event logging.

```python
class AppLogger:
    def log_lifecycle(self, event: str, **kwargs) -> None:
        """Logs a structured lifecycle event with an ISO 8601 timestamp."""
        ...

    def log_warning(self, message: str, **kwargs) -> None: ...

    def log_error(self, message: str, exc: Exception | None = None) -> None:
        """Logs an error with a full stack trace."""
        ...
```

---

## Data Models

### SessionState Keys

All session state is stored under `st.session_state` with the following keys:

| Key | Type | Description |
|---|---|---|
| `stage` | `str` | Current UI stage: `"upload"`, `"processing"`, `"dashboard"`, `"error"` |
| `raw_bytes` | `bytes \| None` | Raw file bytes after upload validation |
| `filename` | `str \| None` | Original filename of the uploaded file |
| `cleaned_df` | `pd.DataFrame \| None` | Cleaned Dataset produced by DataCleaner |
| `recommendation` | `ChartRecommendation \| None` | Output of SchemaAnalyzer |
| `narrative` | `str \| None` | AI-generated narrative, or `None` while loading |
| `narrative_state` | `str` | `"idle"`, `"loading"`, `"ready"`, `"error"` |
| `ma_window` | `int` | Moving average window size (default: 7) |
| `preview_expanded` | `bool` | Whether the Dataset Preview section is expanded |
| `error_message` | `str \| None` | User-facing error for the current stage |

### ColumnClassification

```python
@dataclass(frozen=True)
class ColumnClassification:
    name: str           # normalized column name
    col_type: str       # "datetime" | "numeric" | "categorical"
```

### ChartRecommendation (full definition)

```python
@dataclass(frozen=True)
class ChartRecommendation:
    chart_type: ChartType
    datetime_cols: list[str]   # columns classified as datetime
    numeric_cols: list[str]    # columns classified as numeric
    categorical_cols: list[str]  # columns classified as categorical
```

### Design Token Constants

```python
# eduviz/theme.py
PAGE_BG        = "#0d1b2a"   # deep navy
SURFACE_BG     = "#1b2a3b"   # slate
ACCENT         = "#c9a84c"   # gold
BODY_TEXT      = "#e8edf2"   # light slate
SECONDARY_TEXT = "#8fa3b1"   # muted slate
GRID_COLOR     = "#2e3f50"   # slightly lighter than SURFACE_BG
MIN_CHART_W    = 600         # pixels
MIN_CHART_H    = 400         # pixels
```

The Plotly template is registered once at module import:

```python
pio.templates["eduviz_dark"] = go.layout.Template(
    layout=go.Layout(
        paper_bgcolor=PAGE_BG,
        plot_bgcolor=SURFACE_BG,
        font={"color": BODY_TEXT},
        xaxis={"gridcolor": GRID_COLOR, "linecolor": GRID_COLOR},
        yaxis={"gridcolor": GRID_COLOR, "linecolor": GRID_COLOR},
    )
)
pio.templates.default = "eduviz_dark"
```

### File Structure

```
eduviz-studio/
├── app.py                    # Streamlit entry point
├── eduviz/
│   ├── __init__.py
│   ├── theme.py              # design tokens + Plotly template registration
│   ├── upload_validator.py   # UploadValidator, ValidationError
│   ├── data_ingester.py      # DataIngester, IngestionError
│   ├── data_cleaner.py       # DataCleaner
│   ├── schema_analyzer.py    # SchemaAnalyzer, ChartType, ChartRecommendation
│   ├── chart_renderer.py     # ChartRenderer, RenderError
│   ├── narrative_generator.py# NarrativeGenerator, NarrativeError
│   └── logger.py             # AppLogger
├── tests/
│   ├── unit/
│   │   ├── test_upload_validator.py
│   │   ├── test_data_ingester.py
│   │   ├── test_data_cleaner.py
│   │   ├── test_schema_analyzer.py
│   │   ├── test_chart_renderer.py
│   │   └── test_narrative_generator.py
│   └── property/
│       ├── test_ingester_properties.py
│       ├── test_cleaner_properties.py
│       ├── test_schema_properties.py
│       └── test_chart_renderer_properties.py
├── requirements.txt
└── .streamlit/
    └── config.toml           # dark-mode Streamlit theme overrides
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

---

### Property 1: File Size Rejection Invariant

*For any* byte payload whose length exceeds 50 MB and any filename with an accepted extension, `UploadValidator.validate()` SHALL raise a `ValidationError`.
Conversely, *for any* byte payload whose length is within 50 MB with an accepted extension, the validator SHALL not raise due to size.

**Validates: Requirements 1.3**

---

### Property 2: Unsupported Extension Rejection Invariant

*For any* filename whose extension (normalized to lowercase) is not in `{".csv", ".xls", ".xlsx"}`, `UploadValidator.validate()` SHALL raise a `ValidationError` regardless of file content or size.

**Validates: Requirements 1.4**

---

### Property 3: Data Ingestion Round-Trip

*For any* valid tabular DataFrame (varying column counts, row counts, numeric types, string columns, and null patterns), serializing it to CSV bytes and ingesting those bytes via `DataIngester.ingest()` SHALL produce a DataFrame with:
- the same column names (in the same order),
- the same row count,
- cell values equal within floating-point precision (tolerance 1e-9) for numeric cells,
- NaN values in the same positions as the original.

**Validates: Requirements 2.1, 2.4**

---

### Property 4: Column Name Normalization Invariant

*For any* DataFrame with column names of arbitrary mixed case, leading/trailing whitespace, or internal whitespace characters, applying `DataCleaner.clean()` SHALL produce a DataFrame whose every column name:
- is fully lowercase,
- contains no leading or trailing whitespace,
- has all internal whitespace sequences replaced by a single underscore.

**Validates: Requirements 3.1**

---

### Property 5: Duplicate Row Removal and Row Count Monotonicity

*For any* DataFrame (including one with duplicate rows), applying `DataCleaner.clean()` SHALL produce a DataFrame in which every row is unique across all columns, and the row count of the result is less than or equal to the row count of the input.

**Validates: Requirements 3.4, 3.5**

---

### Property 6: Data Cleaner Idempotence

*For any* DataFrame, applying `DataCleaner.clean()` twice SHALL produce the same result as applying it once: `clean(clean(df))` and `clean(df)` SHALL have identical column names, row counts, data types, and cell values.

**Validates: Requirements 3.6**

---

### Property 7: Column Classification Completeness

*For any* Cleaned DataFrame, `SchemaAnalyzer.analyze()` SHALL return a `ChartRecommendation` in which every column of the DataFrame appears in exactly one of `datetime_cols`, `numeric_cols`, or `categorical_cols` — no column appears in two lists, and no column is missing from all lists.

**Validates: Requirements 4.1**

---

### Property 8: Chart Type Rule Coverage

*For any* Cleaned DataFrame, `SchemaAnalyzer.analyze()` SHALL return a `chart_type` that is one of the four defined values (`timeseries_line`, `bar`, `scatter`, `table`), and the following sub-properties SHALL hold:
- If the DataFrame has exactly one datetime column and at least one numeric column → `timeseries_line`.
- If the DataFrame has no datetime column, exactly one categorical column, and at least one numeric column → `bar`.
- If the DataFrame has exactly two numeric columns and no datetime column → `scatter`.
- If none of the above → `table`.

**Validates: Requirements 4.2, 4.3, 4.4, 4.5, 4.6, 4.7**

---

### Property 9: Time-Series Figure Trace Structure

*For any* Cleaned DataFrame that triggers a `timeseries_line` recommendation, calling `ChartRenderer.render()` SHALL produce a Plotly figure containing:
- exactly one raw-data trace per numeric column (assigned to the datetime x-axis),
- exactly one corresponding Moving Average trace per numeric column styled with `dash="dash"`,
- for any numeric series with fewer than 2 data points, no MA trace is added.

**Validates: Requirements 5.1, 5.2, 5.7**

---

### Property 10: Moving Average Length Preservation and Correctness

*For any* `pd.Series` of length N ≥ 0 and any window size `w` in [2, 90], `ChartRenderer._compute_moving_average(series, w)` SHALL return a Series of length N, and each value SHALL equal the result of `series.rolling(w, min_periods=1).mean()` at the same position.

**Validates: Requirements 5.3, 5.5**

---

### Property 11: Dark-Mode Theme Applied to All Chart Types

*For any* Cleaned DataFrame and the resulting `ChartRecommendation` (any of the four chart types), `ChartRenderer.render()` SHALL return a Plotly figure whose `layout.paper_bgcolor` equals `PAGE_BG` (`#0d1b2a`) and `layout.plot_bgcolor` equals `SURFACE_BG` (`#1b2a3b`).

**Validates: Requirements 6.3, 9.1**

---

### Property 12: Narrative Word Count Bounds

*For any* Cleaned DataFrame and `ChartRecommendation`, when `NarrativeGenerator.generate()` returns successfully, the narrative string SHALL contain between 150 and 400 words (inclusive) as measured by whitespace-delimited token count.

**Validates: Requirements 8.1**

---

### Property 13: Narrative Column Name Inclusion

*For any* Cleaned DataFrame, the narrative produced by `NarrativeGenerator.generate()` SHALL contain each column name from the DataFrame's column list as a substring of the narrative text.

**Validates: Requirements 8.2**

---

### Property 14: Narrative Paragraph Formatting

*For any* narrative string returned by `NarrativeGenerator.generate()`, the narrative SHALL contain at least two occurrences of a paragraph break (`\n\n`), ensuring distinct concepts are separated.

**Validates: Requirements 8.6**

---

### Property 15: Error Handler Completeness Invariant

*For any* exception raised by any pipeline stage (ingestion, cleaning, schema analysis, chart rendering, narrative generation), the top-level error handler SHALL:
- catch the exception without re-raising it,
- log it with a non-empty timestamp and stack trace to the server-side log,
- produce a non-empty user-readable error string that names the failed operation.

**Validates: Requirements 11.1**

---

### Property 16: Lifecycle Log ISO 8601 Timestamp Format

*For any* lifecycle event name passed to `AppLogger.log_lifecycle()`, the resulting log entry SHALL contain a timestamp string matching the ISO 8601 format (`YYYY-MM-DDTHH:MM:SS` with optional fractional seconds and timezone offset).

**Validates: Requirements 11.2**

---

## Error Handling

### Pipeline Error Strategy

Each pipeline stage uses its own typed exception (`ValidationError`, `IngestionError`, `RenderError`, `NarrativeError`). The Streamlit `app.py` entry point wraps the full pipeline call in a try/except block that catches all exceptions, routes to `AppLogger.log_error`, and surfaces a user-readable message via `st.error()`.

Specific handling per stage:

| Stage | Exception | User message | Session state |
|---|---|---|---|
| Upload Validation | `ValidationError` | Validation message from exception | Stays on upload step |
| Data Ingestion | `IngestionError` | "Could not read the file. Please verify it is not corrupted." | Stays on upload step |
| Data Cleaning | Any | "An error occurred during data cleaning." | Returns to upload step |
| Schema Analysis | Any | "An error occurred during schema analysis." | Returns to upload step |
| Chart Rendering | `RenderError` | Inline: "Chart could not be rendered." | Sidebar and preview still visible |
| Narrative Generation | `NarrativeError` (network) | "Narrative temporarily unavailable. [Try again]" | Chart remains fully interactive |
| Narrative Generation | `NarrativeError` (AI error) | "Narrative could not be generated for this dataset." | Chart remains fully interactive |
| Session Reset | Any | Error indicator; session state preserved | Unchanged |

### Null Column Handling

Before rendering, `ChartRenderer.render()` scans for all-null columns in the numeric or datetime column lists. For each all-null column:
1. Log a `WARNING` via `AppLogger` naming the column.
2. Remove the column from the rendering column list.
3. If any columns were excluded, render a `st.warning()` notice listing excluded columns above the chart.
4. If all renderable columns are excluded, raise `RenderError("No renderable data available after excluding null columns.")`.

### Empty DataFrame Propagation

The `DataCleaner` returns an empty DataFrame unchanged (requirement 3.7). The `SchemaAnalyzer` will classify an empty DataFrame (zero rows) with no datetime/numeric/categorical columns, producing a `table` recommendation. The `ChartRenderer` detects this state and displays the no-renderable-data error message rather than rendering an empty table trace.

---

## Testing Strategy

### Overview

The testing strategy uses a dual-layer approach:

1. **Unit / Example tests** (`tests/unit/`): Verify specific behaviors, error conditions, and integration points with concrete inputs.
2. **Property-based tests** (`tests/property/`): Use the [Hypothesis](https://hypothesis.readthedocs.io/) library to verify universal properties (Properties 1–16 above) across hundreds of randomly generated inputs.

Property-based testing is appropriate here because the core pipeline components — `UploadValidator`, `DataIngester`, `DataCleaner`, `SchemaAnalyzer`, `ChartRenderer._compute_moving_average` — are pure or near-pure functions with clear input/output contracts, and their input spaces (DataFrames, byte payloads, column names) are large and structured. Hypothesis with `hypothesis[pandas]` provides native DataFrame generation strategies.

### Property-Based Testing Configuration

- **Library**: `hypothesis` (≥ 6.x) with `hypothesis[pandas]` extra for DataFrame strategies.
- **Minimum iterations**: Each property test is configured with `@settings(max_examples=100)`.
- **Tag format**: Each test is annotated with a comment:
  `# Feature: eduviz-insight-studio, Property {N}: {property_text}`

### Test Coverage Map

| Property | Test file | Key Hypothesis strategy |
|---|---|---|
| P1: File size rejection | `test_upload_validator.py` | `st.binary()` with size constraints |
| P2: Extension rejection | `test_upload_validator.py` | `st.text()` filtered to non-accepted extensions |
| P3: Ingestion round-trip | `test_ingester_properties.py` | `hypothesis[pandas]` `column()` / `data_frames()` |
| P4: Column name normalization | `test_cleaner_properties.py` | `st.text()` for column name generation |
| P5: Dedup + row monotonicity | `test_cleaner_properties.py` | `data_frames()` with duplicate rows appended |
| P6: Cleaner idempotence | `test_cleaner_properties.py` | `data_frames()` |
| P7: Column classification completeness | `test_schema_properties.py` | `data_frames()` with varied dtype columns |
| P8: Chart type rule coverage | `test_schema_properties.py` | Targeted `data_frames()` per rule branch |
| P9: Timeseries trace structure | `test_chart_renderer_properties.py` | Timeseries `data_frames()` |
| P10: MA length + correctness | `test_chart_renderer_properties.py` | `st.lists(st.floats())` + window `st.integers(2, 90)` |
| P11: Dark-mode theme on all chart types | `test_chart_renderer_properties.py` | One `data_frames()` per chart type branch |
| P12: Narrative word count | `test_narrative_generator.py` | Mocked AI client with `data_frames()` |
| P13: Narrative column name inclusion | `test_narrative_generator.py` | `data_frames()` with known column names |
| P14: Narrative paragraph formatting | `test_narrative_generator.py` | `data_frames()` + mocked response |
| P15: Error handler completeness | `test_error_handling.py` | `st.from_type(Exception)` for exception type generation |
| P16: Lifecycle log ISO 8601 | `test_logger_properties.py` | `st.text()` for event names |

### Unit Test Focus Areas

Unit tests focus on concrete examples and edge cases not well-covered by property generators:

- **UploadValidator**: zero-row file, corrupted bytes, exact 50 MB boundary.
- **DataIngester**: encoding fallback (latin-1), Excel multi-sheet (first sheet only), empty header-only CSV.
- **DataCleaner**: each of the 8 date column name patterns, partial numeric coercion (some values fail), empty DataFrame passthrough.
- **SchemaAnalyzer**: exact priority-rule conflict scenario (e.g., DataFrame matching both bar and scatter rules).
- **ChartRenderer**: all-null column warning + exclusion, all-null all-columns error, <2 points MA suppression, RenderError on malformed input.
- **NarrativeGenerator**: network error raises `NarrativeError`, AI content-policy rejection raises `NarrativeError`.
- **Session state**: reset clears all keys, failure during reset preserves state.

### Running Tests

```bash
# All tests
pytest tests/ -v

# Property-based tests only
pytest tests/property/ -v

# Single property test file with verbose output
pytest tests/property/test_cleaner_properties.py -v --hypothesis-show-statistics
```
