# Implementation Plan: EduViz Insight Studio

## Overview

This plan scaffolds the project, implements all seven backend pipeline components, wires them into
the Streamlit dashboard with session state and dark-mode theming, and covers every unit and
property-based test. Tasks are ordered by dependency so each step builds directly on the last.

---

## Tasks

- [x] 1. Project scaffolding and dependency configuration
  - Create the directory tree: `eduviz/`, `tests/unit/`, `tests/property/`, `.streamlit/`
  - Add `__init__.py` files to `eduviz/`, `tests/unit/`, `tests/property/`
  - Write `requirements.txt` pinning: `streamlit`, `pandas`, `plotly`, `openpyxl`, `xlrd`,
    `openai`, `hypothesis[pandas]`, `pytest`
  - Add `.streamlit/config.toml` with Streamlit dark-mode theme overrides matching the color
    tokens (`#0d1b2a` base background, `#c9a84c` primary color)
  - _Requirements: 9.1_

- [x] 2. Design token constants and Plotly template registration
  - [x] 2.1 Create `eduviz/theme.py` with all design token constants and register the
        `"eduviz_dark"` Plotly template
    - Define `PAGE_BG`, `SURFACE_BG`, `ACCENT`, `BODY_TEXT`, `SECONDARY_TEXT`, `GRID_COLOR`,
      `MIN_CHART_W`, `MIN_CHART_H` as module-level constants
    - Register `pio.templates["eduviz_dark"]` and set it as the default template so that
      all subsequent Plotly figures inherit the theme automatically
    - _Requirements: 9.1, 6.3_

- [x] 3. AppLogger
  - [x] 3.1 Implement `eduviz/logger.py` with the `AppLogger` class
    - Implement `log_lifecycle(event, **kwargs)` that emits an ISO 8601 timestamp and
      structured key-value pairs
    - Implement `log_warning(message, **kwargs)` and `log_error(message, exc=None)` that
      includes a full stack trace via `traceback.format_exc()`
    - Wrap Python's standard `logging` module; configure a module-level logger
    - _Requirements: 11.2, 11.1_

  - [ ]* 3.2 Write property test for ISO 8601 timestamp format (Property 16)
    - **Property 16: Lifecycle Log ISO 8601 Timestamp Format**
    - For any event name string, the log entry emitted by `log_lifecycle` SHALL contain a
      timestamp matching `YYYY-MM-DDTHH:MM:SS` (with optional fractional seconds / offset)
    - Use `st.text()` Hypothesis strategy for event names; capture log output with
      `logging.handlers.MemoryHandler`
    - **Validates: Requirements 11.2**

  - [ ]* 3.3 Write unit tests for `AppLogger`
    - Verify `log_error` includes stack trace text when an exception is supplied
    - Verify `log_lifecycle` includes the event name and each supplied keyword argument
    - _Requirements: 11.1, 11.2_

- [x] 4. UploadValidator
  - [x] 4.1 Implement `eduviz/upload_validator.py` with `ValidationError` and `UploadValidator`
    - Implement `validate(filename, file_bytes)` checking extension, size (≤ 50 MB), and
      empty-content (zero bytes) in that order; raise `ValidationError` with a user-facing
      message for each failing check
    - Constants: `MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024`,
      `ACCEPTED_EXTENSIONS = frozenset({".csv", ".xls", ".xlsx"})`
    - _Requirements: 1.1, 1.3, 1.4, 1.5_

  - [ ]* 4.2 Write property test for file-size rejection invariant (Property 1)
    - **Property 1: File Size Rejection Invariant**
    - For any byte payload > 50 MB with accepted extension, `validate` SHALL raise
      `ValidationError`; for any payload ≤ 50 MB with accepted extension, it SHALL NOT raise
      due to size
    - Use `st.binary()` with `min_size`/`max_size` constraints
    - **Validates: Requirements 1.3**

  - [ ]* 4.3 Write property test for unsupported-extension rejection invariant (Property 2)
    - **Property 2: Unsupported Extension Rejection Invariant**
    - For any filename whose lowercase extension is not in `{".csv", ".xls", ".xlsx"}`,
      `validate` SHALL raise `ValidationError` regardless of file content or size
    - Use `st.text()` filtered to exclude the three accepted extensions
    - **Validates: Requirements 1.4**

  - [ ]* 4.4 Write unit tests for `UploadValidator`
    - Zero-byte file (empty content), file at exactly 50 MB boundary, file 1 byte over limit,
      each accepted extension, corrupted extension casing (e.g. `.CSV`, `.Xlsx`)
    - _Requirements: 1.1, 1.3, 1.4, 1.5_

- [ ] 5. DataIngester
  - [x] 5.1 Implement `eduviz/data_ingester.py` with `IngestionError` and `DataIngester`
    - Implement `ingest(filename, file_bytes)` dispatching on extension
    - CSV: `pd.read_csv` with UTF-8 encoding, fallback to `latin-1`
    - Excel (`.xls`/`.xlsx`): `pd.read_excel` reading the first worksheet only
    - Raise `IngestionError` with a descriptive message on any parse failure
    - _Requirements: 2.1, 2.2, 2.3, 2.5_

  - [ ]* 5.2 Write property test for data ingestion round-trip (Property 3)
    - **Property 3: Data Ingestion Round-Trip**
    - For any valid tabular DataFrame, serialize to CSV bytes, ingest via `DataIngester`,
      and verify: same column names and order, same row count, numeric cell values equal
      within 1e-9, NaN positions preserved
    - Use `hypothesis[pandas]` `data_frames()` strategy
    - **Validates: Requirements 2.1, 2.4**

  - [ ]* 5.3 Write unit tests for `DataIngester`
    - Latin-1 encoded CSV, multi-sheet Excel (asserts only first sheet loaded), header-only
      CSV raises `IngestionError`, unsupported extension raises `IngestionError`
    - _Requirements: 2.1, 2.2, 2.3, 2.5_

- [x] 6. DataCleaner
  - [x] 6.1 Implement `eduviz/data_cleaner.py` with `DataCleaner`
    - Implement `clean(df)` applying transformations in order:
      1. Normalize column names (lowercase, strip, whitespace → underscore)
      2. Coerce numeric columns (non-convertible → NaN)
      3. Parse date-named columns as datetime; retain original type on failure
      4. Drop exact-duplicate rows
    - Early-return unchanged if `df` is empty
    - `DATE_COLUMN_PATTERNS` constant covers all 8 patterns from the requirements
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.7_

  - [ ]* 6.2 Write property test for column name normalization invariant (Property 4)
    - **Property 4: Column Name Normalization Invariant**
    - For any DataFrame with arbitrary mixed-case or whitespace-containing column names,
      `clean()` SHALL produce columns that are fully lowercase, stripped, and have internal
      whitespace replaced by underscores
    - Use `st.text()` strategy for column name generation
    - **Validates: Requirements 3.1**

  - [ ]* 6.3 Write property test for duplicate removal and row count monotonicity (Property 5)
    - **Property 5: Duplicate Row Removal and Row Count Monotonicity**
    - For any DataFrame (including with duplicate rows), `clean()` SHALL produce a DataFrame
      with unique rows and row count ≤ input row count
    - Use `data_frames()` with duplicate rows appended in the strategy
    - **Validates: Requirements 3.4, 3.5**

  - [ ]* 6.4 Write property test for DataCleaner idempotence (Property 6)
    - **Property 6: Data Cleaner Idempotence**
    - `clean(clean(df))` SHALL equal `clean(df)` for any DataFrame: same column names,
      same row count, same dtypes, same cell values
    - Use `data_frames()` strategy
    - **Validates: Requirements 3.6**

  - [ ]* 6.5 Write unit tests for `DataCleaner`
    - Each of the 8 date column name patterns, partial numeric coercion (some values fail),
      empty DataFrame passthrough, mixed-case and whitespace column names
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.7_

- [x] 7. Checkpoint — core pipeline unit tests passing
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. SchemaAnalyzer
  - [x] 8.1 Implement `eduviz/schema_analyzer.py` with `ChartType`, `ChartRecommendation`,
        and `SchemaAnalyzer`
    - Define `ChartType` enum (`TIMESERIES_LINE`, `BAR`, `SCATTER`, `TABLE`)
    - Define frozen `ChartRecommendation` dataclass with `chart_type`, `datetime_cols`,
      `numeric_cols`, `categorical_cols`
    - Implement `analyze(df)` classifying each column then applying priority-ordered
      chart-type rules: timeseries_line > bar > scatter > table (fallback)
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7_

  - [ ]* 8.2 Write property test for column classification completeness (Property 7)
    - **Property 7: Column Classification Completeness**
    - For any Cleaned DataFrame, every column SHALL appear in exactly one of `datetime_cols`,
      `numeric_cols`, or `categorical_cols`; no column is duplicated or absent
    - Use `data_frames()` with varied dtype columns
    - **Validates: Requirements 4.1**

  - [ ]* 8.3 Write property test for chart type rule coverage (Property 8)
    - **Property 8: Chart Type Rule Coverage**
    - Verify all four chart-type selection sub-properties hold across generated DataFrames,
      including priority-order conflict cases (e.g., matching both bar and scatter criteria)
    - Use targeted `data_frames()` per rule branch
    - **Validates: Requirements 4.2, 4.3, 4.4, 4.5, 4.6, 4.7**

  - [ ]* 8.4 Write unit tests for `SchemaAnalyzer`
    - Priority-rule conflict scenario (DataFrame matching both bar and scatter rules — should
      select bar per priority order), all-datetime DataFrame, all-categorical DataFrame,
      single-column DataFrame, empty DataFrame
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7_

- [x] 9. ChartRenderer
  - [x] 9.1 Implement `eduviz/chart_renderer.py` with `RenderError` and `ChartRenderer`
    - Implement `_compute_moving_average(series, window)`: returns `Series` of same length N
      using `series.rolling(window, min_periods=1).mean()`; returns empty `Series` if N < 2
    - Implement `render(df, recommendation, ma_window=7)` dispatching to private render
      methods per `ChartType`
    - `_render_timeseries`: one raw line trace per numeric column + one dashed MA trace per
      numeric column (skip MA if series has < 2 points); datetime column on x-axis
    - `_render_bar`: grouped bar chart with categorical column as x-axis
    - `_render_scatter`: scatter plot for the two numeric columns
    - `_render_table`: Plotly Table trace
    - Apply `"eduviz_dark"` Plotly template to all figures
    - Scan for all-null numeric/datetime columns; log warning per exclusion via `AppLogger`;
      if all renderable columns excluded, raise `RenderError`
    - _Requirements: 5.1, 5.2, 5.3, 5.7, 6.1, 6.3, 6.4, 6.5, 11.3, 11.4_

  - [ ]* 9.2 Write property test for time-series trace structure (Property 9)
    - **Property 9: Time-Series Figure Trace Structure**
    - For any timeseries-triggering DataFrame, `render()` SHALL produce a figure with exactly
      one raw trace and one dashed MA trace per numeric column; no MA trace for series < 2 pts
    - Use timeseries `data_frames()` strategy with a datetime column and ≥ 1 numeric column
    - **Validates: Requirements 5.1, 5.2, 5.7**

  - [ ]* 9.3 Write property test for Moving Average length and correctness (Property 10)
    - **Property 10: Moving Average Length Preservation and Correctness**
    - For any `pd.Series` of length N ≥ 0 and window `w` in [2, 90], `_compute_moving_average`
      SHALL return a Series of length N whose values equal `series.rolling(w, min_periods=1).mean()`
    - Use `st.lists(st.floats())` for series and `st.integers(2, 90)` for window
    - **Validates: Requirements 5.3, 5.5**

  - [ ]* 9.4 Write property test for dark-mode theme applied to all chart types (Property 11)
    - **Property 11: Dark-Mode Theme Applied to All Chart Types**
    - For any DataFrame and its resulting `ChartRecommendation`, `render()` SHALL return a
      figure whose `layout.paper_bgcolor == PAGE_BG` and `layout.plot_bgcolor == SURFACE_BG`
    - Generate one `data_frames()` per chart type branch
    - **Validates: Requirements 6.3, 9.1**

  - [ ]* 9.5 Write unit tests for `ChartRenderer`
    - All-null column triggers warning and exclusion from chart, all-null all-columns raises
      `RenderError`, < 2 data points suppresses MA overlay, MA window slider 2–90 recomputes
      correctly, RenderError message is user-readable
    - _Requirements: 5.7, 6.5, 11.3, 11.4_

- [x] 10. Checkpoint — chart pipeline tests passing
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. NarrativeGenerator
  - [x] 11.1 Implement `eduviz/narrative_generator.py` with `NarrativeError` and
          `NarrativeGenerator`
    - Constructor accepts `api_client` and `model` parameters
    - Implement `generate(df, recommendation)`: build a prompt including all column names and
      summary statistics (`df.describe()` output); call the AI API; return the narrative string
    - Raise `NarrativeError` on network errors, API timeouts, and malformed/empty responses
    - _Requirements: 8.1, 8.2, 8.4, 8.5_

  - [ ]* 11.2 Write property test for narrative word count bounds (Property 12)
    - **Property 12: Narrative Word Count Bounds**
    - For any DataFrame and `ChartRecommendation`, when `generate()` returns successfully,
      the narrative string SHALL contain between 150 and 400 whitespace-delimited tokens
    - Use mocked AI client returning variable-length responses with `data_frames()` strategy
    - **Validates: Requirements 8.1**

  - [ ]* 11.3 Write property test for narrative column name inclusion (Property 13)
    - **Property 13: Narrative Column Name Inclusion**
    - For any DataFrame, the narrative SHALL contain each column name from
      `df.columns` as a substring
    - Use `data_frames()` with known column names; mock AI client echoes them back
    - **Validates: Requirements 8.2**

  - [ ]* 11.4 Write property test for narrative paragraph formatting (Property 14)
    - **Property 14: Narrative Paragraph Formatting**
    - For any valid narrative returned by `generate()`, the string SHALL contain at least two
      occurrences of `\n\n`
    - Use `data_frames()` + mocked AI client returning multi-paragraph responses
    - **Validates: Requirements 8.6**

  - [ ]* 11.5 Write unit tests for `NarrativeGenerator`
    - Network error raises `NarrativeError`, API timeout raises `NarrativeError`, malformed
      model response raises `NarrativeError`, content-policy rejection raises `NarrativeError`
    - _Requirements: 8.4, 8.5_

- [x] 12. Error handler completeness
  - [x] 12.1 Add top-level try/except wrapper in `app.py` (stub) that catches any pipeline
          exception, calls `AppLogger.log_error`, sets `st.session_state["stage"] = "error"`,
          and stores a user-readable `error_message` naming the failed operation
    - This task creates only the error-handler skeleton in `app.py`; full UI wiring is done
      in task 13
    - _Requirements: 11.1_

  - [ ]* 12.2 Write property test for error handler completeness invariant (Property 15)
    - **Property 15: Error Handler Completeness Invariant**
    - For any exception raised by any pipeline stage, the handler SHALL catch it, log a
      non-empty timestamp and stack trace, and produce a non-empty user-readable string
      naming the failed operation
    - Use `st.from_type(Exception)` Hypothesis strategy for exception type generation
    - **Validates: Requirements 11.1**

- [x] 13. Streamlit dashboard and session state management
  - [x] 13.1 Implement session state initialization and reset logic in `app.py`
    - Initialize all `st.session_state` keys on first run:
      `stage`, `raw_bytes`, `filename`, `cleaned_df`, `recommendation`, `narrative`,
      `narrative_state`, `ma_window`, `preview_expanded`, `error_message`
    - Implement reset handler: on "Upload New Dataset" confirmation clear all keys and
      set `stage = "upload"` within 500 ms; on reset failure preserve state and show error
    - _Requirements: 10.1, 10.2, 10.4_

  - [x] 13.2 Implement the upload stage UI in `app.py`
    - Render `st.file_uploader` accepting `.csv`, `.xls`, `.xlsx`
    - On file selection: set loading indicator within 500 ms, call `UploadValidator.validate`,
      then `DataIngester.ingest`, then `DataCleaner.clean`, then `SchemaAnalyzer.analyze`,
      storing results in `st.session_state`; dismiss loading indicator on completion or error
    - Handle `ValidationError` and `IngestionError` by displaying the error message and
      staying on the upload step
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.1, 2.2, 2.3_

  - [x] 13.3 Implement the dashboard stage layout in `app.py`
    - Display "EduViz Insight Studio" header in accent color `#c9a84c`
    - Two-column layout (≥ 60 % chart, ≤ 40 % sidebar) on screens ≥ 1025 px; single-column
      on narrower screens (Streamlit `st.columns` with responsive ratios)
    - Left column: call `ChartRenderer.render` and display the Plotly figure via
      `st.plotly_chart` with `use_container_width=True`; show inline `RenderError` message
      if rendering fails without affecting the sidebar
    - Right column (Sidebar): show narrative loading spinner while `narrative_state == "loading"`;
      display narrative text with formatted paragraphs when ready; show retry affordance on
      network error; show "could not be generated" message on AI error
    - MA window slider (range 2–90, default 7) wired to `st.session_state["ma_window"]`;
      changing it triggers re-render within 1 second
    - _Requirements: 5.4, 6.1, 6.2, 8.3, 8.4, 8.5, 8.6, 8.7, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7_

  - [x] 13.4 Implement the Dataset Preview section in `app.py`
    - Use `st.expander` (collapsed by default) to render the first 100 rows of `cleaned_df`
      via `st.dataframe`; hide entirely when no `cleaned_df` exists or it is empty
    - Show "Showing first 100 of [total] rows" label when `len(cleaned_df) > 100`
    - Column headers display normalized names from `DataCleaner`
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

  - [x] 13.5 Implement asynchronous narrative generation in `app.py`
    - Set `narrative_state = "loading"` before launching narrative generation
    - Launch `NarrativeGenerator.generate` in a background thread (or `st.fragment`) so the
      chart is interactive immediately; update `narrative` and `narrative_state` in
      `st.session_state` when the thread completes
    - On new dataset upload: clear previous narrative and set `narrative_state = "loading"`
      before triggering generation
    - _Requirements: 8.1, 8.3, 8.7, 8.8_

  - [x] 13.6 Wire the full processing pipeline in `app.py` and apply error handling
    - Connect all pipeline stages through the top-level try/except error handler from task 12.1
    - Log lifecycle events via `AppLogger.log_lifecycle` for: file upload received, parsing
      complete, cleaning complete, chart type selected, narrative generated
    - Handle `RenderError` inline in the chart column without affecting other UI sections
    - _Requirements: 11.1, 11.2_

- [x] 14. Checkpoint — full pipeline wired and session state working
  - Ensure all tests pass, ask the user if questions arise.

- [x] 15. Dark-mode theme end-to-end wiring
  - [x] 15.1 Verify `.streamlit/config.toml` applies the dark-mode tokens to the Streamlit
          shell (sidebar background, header text, widget colors) matching the design tokens
    - Update `config.toml` so `primaryColor = "#c9a84c"`, `backgroundColor = "#0d1b2a"`,
      `secondaryBackgroundColor = "#1b2a3b"`, `textColor = "#e8edf2"`
    - _Requirements: 9.1_

  - [x] 15.2 Apply dark-mode theme to the Dataset Preview table
    - Use `st.markdown` CSS injection or Streamlit's native theming to ensure the dataframe
      table adopts the surface background (`#1b2a3b`) and body text (`#e8edf2`) colors
    - _Requirements: 9.1_

  - [ ]* 15.3 Write unit test for theme token constants in `eduviz/theme.py`
    - Assert each constant matches its specification value (e.g., `PAGE_BG == "#0d1b2a"`)
    - Verify the `"eduviz_dark"` Plotly template is registered and set as default
    - _Requirements: 9.1, 6.3_

- [x] 16. Final checkpoint — all tests passing
  - Run `pytest tests/ -v` and confirm all unit and property-based tests pass.
  - Ensure all tests pass, ask the user if questions arise.

---

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP delivery
- Each task references specific requirements for full traceability
- Checkpoints at tasks 7, 10, 14, and 16 ensure incremental validation at every major milestone
- Property tests use Hypothesis `@settings(max_examples=100)` and are annotated with
  `# Feature: eduviz-insight-studio, Property {N}: {property_text}`
- Unit tests and property tests are complementary and reside in `tests/unit/` and
  `tests/property/` respectively
- The NarrativeGenerator AI client is injected via constructor, enabling easy mocking in tests
- Session state keys are initialized in a single `_init_session_state()` helper to avoid
  repetition across reruns

---

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["2.1"] },
    { "id": 1, "tasks": ["3.1"] },
    { "id": 2, "tasks": ["3.2", "3.3", "4.1"] },
    { "id": 3, "tasks": ["4.2", "4.3", "4.4", "5.1"] },
    { "id": 4, "tasks": ["5.2", "5.3", "6.1"] },
    { "id": 5, "tasks": ["6.2", "6.3", "6.4", "6.5", "8.1"] },
    { "id": 6, "tasks": ["8.2", "8.3", "8.4", "9.1"] },
    { "id": 7, "tasks": ["9.2", "9.3", "9.4", "9.5", "11.1"] },
    { "id": 8, "tasks": ["11.2", "11.3", "11.4", "11.5", "12.1"] },
    { "id": 9, "tasks": ["12.2", "13.1"] },
    { "id": 10, "tasks": ["13.2"] },
    { "id": 11, "tasks": ["13.3", "13.4"] },
    { "id": 12, "tasks": ["13.5"] },
    { "id": 13, "tasks": ["13.6"] },
    { "id": 14, "tasks": ["15.1", "15.2"] },
    { "id": 15, "tasks": ["15.3"] }
  ]
}
```
