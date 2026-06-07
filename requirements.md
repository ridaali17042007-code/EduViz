# Requirements Document

## Introduction

EduViz Insight Studio is an MVP web application that enables students, educators, and researchers to
upload raw scientific or medical datasets (e.g., wastewater surveillance data, public health trend
reports) and instantly receive professional-quality interactive data visualizations paired with
AI-generated educational narratives. The system automatically selects the most appropriate chart
type for the uploaded data, renders an interactive dashboard styled in a dark-mode aesthetic (navy
blue, slate, gold accents), and surfaces a sidebar explanation that teaches users the data literacy
concepts underlying each chart and its trends.

The backend is implemented in Python using Pandas for data ingestion, cleaning, and analysis. The
frontend is delivered via a Python-native dashboard framework (Streamlit) with a custom dark-mode
theme. An AI narrative component generates plain-language explanations of chart trends targeted at
students.

---

## Glossary

- **Studio**: The EduViz Insight Studio application as a whole.
- **User**: A student, educator, or researcher interacting with the Studio via the web browser.
- **Dataset**: A tabular data file (CSV or Excel) uploaded by the User containing scientific or
  medical observations.
- **Raw Dataset**: The Dataset as originally uploaded, before any cleaning or transformation.
- **Cleaned Dataset**: The Dataset after the Data Cleaner has normalized column names, coerced
  data types, and removed or imputed missing values.
- **Data Ingester**: The backend component responsible for reading an uploaded file into a Pandas
  DataFrame.
- **Data Cleaner**: The backend component responsible for transforming a Raw Dataset into a Cleaned
  Dataset.
- **Schema Analyzer**: The backend component that inspects the Cleaned Dataset's column types and
  shape to determine the optimal chart type.
- **Chart Renderer**: The frontend component that generates and displays an interactive Plotly
  chart from the Cleaned Dataset and the Schema Analyzer's recommendation.
- **Narrative Generator**: The backend component that calls an AI language model to produce an
  educational explanation of the chart's trends.
- **Sidebar**: The UI panel displayed alongside the chart that presents the Narrative Generator's
  output.
- **Moving Average**: A smoothing technique that computes a rolling mean over a configurable
  window of consecutive time-series data points.
- **Dashboard**: The full interactive web page composed of the chart, dataset preview table, and
  Sidebar.
- **Session**: A single user interaction cycle from file upload through dashboard display.

---

## Requirements

### Requirement 1: Dataset Upload

**User Story:** As a User, I want to upload a CSV or Excel file from my local machine, so that I
can analyze my dataset without needing any coding knowledge.

#### Acceptance Criteria

1. THE Studio SHALL provide a file-upload control that accepts files with the extensions `.csv`,
   `.xls`, and `.xlsx`.
2. WHEN a User selects a file for upload, THE Studio SHALL display a loading indicator within
   500 ms of the selection event, and SHALL dismiss the loading indicator once processing
   completes or the file is rejected.
3. IF a User uploads a file larger than 50 MB, THEN THE Studio SHALL reject the file and display
   an error message indicating the file size limit is 50 MB.
4. IF a User uploads a file with an unsupported extension, THEN THE Studio SHALL reject the file
   and display an error message indicating the accepted file types (`.csv`, `.xls`, `.xlsx`).
5. IF a User uploads a file with zero data rows (header only or completely empty), THEN THE
   Studio SHALL reject the file and display an error message indicating the file contains no
   data rows.
6. IF a file passes extension and size validation but cannot be read (e.g., corrupted bytes,
   unreadable encoding), THEN THE Studio SHALL reject the file and display an error message
   indicating the file could not be read and asking the User to verify it is not corrupted.
7. WHEN a valid file is accepted, THE Studio SHALL pass the file to the Data Ingester and
   transition the UI to the processing state with the loading indicator visible.

---

### Requirement 2: Data Ingestion and Parsing

**User Story:** As a User, I want the system to automatically read my uploaded file into a
structured table, so that I do not have to configure any parsing parameters.

#### Acceptance Criteria

1. WHEN a valid `.csv` file is uploaded (parseable delimiter, at least one data row, extension
   matches format), THE Data Ingester SHALL parse the file into a Pandas DataFrame preserving
   all columns and rows present in the source file.
2. WHEN a valid `.xls` or `.xlsx` file is uploaded (parseable structure, at least one data row,
   extension matches format), THE Data Ingester SHALL parse the first worksheet into a Pandas
   DataFrame preserving all columns and rows present in the source worksheet.
3. IF a file cannot be parsed due to encoding errors, structural corruption, or an unsupported
   internal format, THEN THE Data Ingester SHALL raise a descriptive error to the Studio and
   THE Studio SHALL display a message indicating the file could not be read and prompting the
   User to verify it is a valid, uncorrupted CSV or Excel file.
4. THE Data Ingester SHALL produce a DataFrame such that parsing a valid Dataset file, serializing
   that DataFrame back to CSV, and parsing the resulting CSV produces a DataFrame with: the same
   column names, the same row count, cell values equal within floating-point precision (1e-9),
   and nulls preserved in the same positions (round-trip property).
5. IF a file is uploaded with an unsupported extension that bypasses the upload control, THEN THE
   Data Ingester SHALL raise a descriptive error and THE Studio SHALL display an error message
   indicating the file type is not supported.

---

### Requirement 3: Data Cleaning and Normalization

**User Story:** As a User, I want the system to clean and normalize my dataset automatically, so
that my charts and analysis are based on consistent, well-formed data.

#### Acceptance Criteria

1. THE Data Cleaner SHALL normalize all column names by converting them to lowercase, replacing
   all whitespace characters with underscores, and stripping leading and trailing whitespace.
2. WHEN a column contains non-null values that can all be coerced to a numeric type, THE Data
   Cleaner SHALL coerce those values to a numeric type; non-convertible values SHALL be set to
   NaN rather than blocking coercion of the entire column.
3. WHEN a column name exactly matches one of the following patterns (case-insensitive after
   normalization): `date`, `datetime`, `timestamp`, `time`, `week`, `month`, `year`, `period`,
   THE Data Cleaner SHALL attempt to parse that column as a datetime type using pandas
   `to_datetime`; IF parsing fails, the column SHALL be retained with its original data type.
4. THE Data Cleaner SHALL remove rows that are exact duplicates across all columns, such that the
   Cleaned Dataset contains only unique rows.
5. THE Cleaned Dataset SHALL contain a number of rows less than or equal to the number of rows in
   the Raw Dataset.
6. THE Data Cleaner SHALL be idempotent: applying it to an already-Cleaned Dataset SHALL produce
   a Dataset with the same column names, same row count, same data types, and same cell values
   as the input.
7. WHEN the Data Ingester produces an empty DataFrame (zero data rows), THEN THE Data Cleaner
   SHALL skip all cleaning operations and return the empty DataFrame without further processing.

---

### Requirement 4: Schema Analysis and Chart Type Selection

**User Story:** As a User, I want the system to automatically choose the most appropriate chart
type for my data, so that I always see a meaningful visualization without having to select one
myself.

#### Acceptance Criteria

1. THE Schema Analyzer SHALL classify each column in the Cleaned Dataset as exactly one of the
   following types: `datetime` (all non-null values parseable as date/time), `numeric` (all
   non-null values parseable as numbers), or `categorical` (all other columns).
2. THE Schema Analyzer SHALL evaluate chart-type rules in the following priority order: (1)
   timeseries_line, (2) bar, (3) scatter, (4) table. The first matching rule SHALL be applied.
3. WHEN the Cleaned Dataset contains exactly one `datetime` column and at least one `numeric`
   column, THE Schema Analyzer SHALL recommend a `timeseries_line` chart type.
4. WHEN the Cleaned Dataset contains no `datetime` column, exactly one `categorical` column, and
   at least one `numeric` column, THE Schema Analyzer SHALL recommend a `bar` chart type.
5. WHEN the Cleaned Dataset contains exactly two `numeric` columns and no `datetime` column, THE
   Schema Analyzer SHALL recommend a `scatter` chart type.
6. IF the Cleaned Dataset does not match any of the above patterns, THEN THE Schema Analyzer SHALL
   recommend a `table` chart type as the default fallback.
7. THE Schema Analyzer SHALL return a recommendation that is one of the four defined chart types:
   `timeseries_line`, `bar`, `scatter`, or `table`.

---

### Requirement 5: Time-Series Chart with Moving Average

**User Story:** As a User, I want time-series data to be displayed with a smoothed moving average
overlay, so that I can see underlying trends without being distracted by short-term noise.

#### Acceptance Criteria

1. WHEN the Schema Analyzer recommends a `timeseries_line` chart, THE Chart Renderer SHALL render
   an interactive line chart with the `datetime` column on the x-axis and each `numeric` column
   as a separate line series on the y-axis.
2. WHEN rendering a `timeseries_line` chart, THE Chart Renderer SHALL compute and overlay a Moving
   Average for each numeric series as a dashed line with a color visually distinct from the
   corresponding raw series line.
3. THE Moving Average series SHALL be computed using a rolling window of 7 data points (default)
   with a minimum period of 1.
4. WHEN the User changes the Moving Average window size using the provided slider control (range:
   2 to 90 data points, initial value: 7), THE Chart Renderer SHALL recompute and re-render the
   Moving Average overlay within 1 second.
5. THE Moving Average series SHALL have a length equal to the length of the numeric series N, and
   each value SHALL be the mean of up to the preceding window-size data points.
6. WHILE a `timeseries_line` chart is rendered, WHEN a User hovers over a data point on the
   Moving Average overlay, THE Chart Renderer SHALL display a tooltip showing the date/label
   and the Moving Average value at that point.
7. WHEN a numeric series contains fewer than 2 data points, THE Chart Renderer SHALL NOT render
   a Moving Average overlay for that series.

---

### Requirement 6: Interactive Chart Rendering

**User Story:** As a User, I want all charts to be interactive, so that I can zoom, pan, and
hover over data points to explore the data in detail.

#### Acceptance Criteria

1. THE Chart Renderer SHALL render all charts using the Plotly library, enabling built-in
   interactivity including zoom, pan, and hover tooltips.
2. WHILE a chart is fully interactive (Plotly library loaded and chart rendered without error),
   WHEN a User hovers over a data point, THE Chart Renderer SHALL display a tooltip showing the
   x-axis value, the y-axis value, and the series name.
3. THE Chart Renderer SHALL apply the dashboard's defined dark-mode color theme properties
   (page background, plot area background, grid line color, and primary accent color) to all
   rendered charts.
4. THE Chart Renderer SHALL render charts that are responsive to the browser window width,
   maintaining a minimum width of 600 pixels and a minimum height of 400 pixels; WHERE a
   non-interactive fallback chart is used, THE Chart Renderer SHALL apply the same minimum
   dimensions.
5. IF the Chart Renderer encounters an error during chart rendering, THEN THE Chart Renderer
   SHALL display an inline error message within the chart area indicating the chart could not
   be rendered, without affecting the Sidebar or Dataset Preview sections.

---

### Requirement 7: Dataset Preview Table

**User Story:** As a User, I want to preview the cleaned dataset as a table, so that I can verify
the data was parsed correctly before trusting the charts.

#### Acceptance Criteria

1. WHILE a Cleaned Dataset is available and contains at least one row, THE Dashboard SHALL
   display a collapsible Dataset Preview section showing the first 100 rows of the Cleaned
   Dataset in a scrollable table.
2. IF no Cleaned Dataset exists in the current Session, THEN THE Dashboard SHALL hide the Dataset
   Preview section entirely.
3. IF the Cleaned Dataset contains zero rows (empty DataFrame passed through from Requirement 3
   criterion 7), THEN THE Dashboard SHALL hide the Dataset Preview section.
4. THE Dataset Preview table SHALL display the normalized column names produced by the Data
   Cleaner as column headers.
5. WHEN the Cleaned Dataset contains more than 100 rows, THE Dashboard SHALL display a label
   above the table stating "Showing first 100 of [total] rows", where [total] is the actual row
   count.
6. THE Dataset Preview table SHALL be collapsed by default; WHEN the User clicks the section
   header it SHALL expand; WHEN the User clicks the section header again while expanded, it
   SHALL collapse.

---

### Requirement 8: AI-Powered Educational Narrative

**User Story:** As a student, I want an AI-generated explanation of what the chart is showing and
what data literacy concepts it illustrates, so that I can learn from the visualization without
needing prior statistics knowledge.

#### Acceptance Criteria

1. WHEN a chart is rendered, THE Narrative Generator SHALL produce an educational narrative of
   between 150 and 400 words explaining the chart's key trends, anomalies, and the data literacy
   concepts illustrated (e.g., correlation, seasonality, outliers, moving averages); narrative
   generation SHALL NOT block chart interactivity — the chart SHALL be interactive while the
   narrative is generating.
2. THE Narrative Generator SHALL include the dataset's column names and observable trend
   descriptions in the narrative to ensure it is specific to the uploaded data.
3. WHILE the Narrative Generator is producing a narrative, THE Sidebar SHALL display a loading
   indicator in place of the narrative text.
4. WHEN the Narrative Generator fails to reach the AI service (e.g., network error or API
   timeout), THEN THE Sidebar SHALL display a message indicating the narrative is temporarily
   unavailable and providing a retry affordance (e.g., a "Try again" button or link).
5. WHEN the Narrative Generator encounters an AI processing error (e.g., malformed model
   response or content policy rejection), THEN THE Sidebar SHALL display a message indicating
   the narrative could not be generated for this dataset; THE chart SHALL remain visible and
   fully interactive.
6. THE Sidebar SHALL render the narrative as formatted text with at least two paragraph breaks to
   separate distinct concepts, and MAY include bullet points to highlight key concepts.
7. WHEN a User uploads a new Dataset, THE Sidebar SHALL immediately clear any previously
   displayed narrative and display the loading indicator before the new narrative is generated.
8. WHEN a User uploads a new Dataset, THE Narrative Generator SHALL generate a new narrative
   specific to the new Dataset's content and chart.

---

### Requirement 9: Dashboard Visual Design

**User Story:** As a User, I want the dashboard to have a professional dark-mode aesthetic, so
that the application feels polished and reduces eye strain during extended sessions.

#### Acceptance Criteria

1. THE Dashboard SHALL apply a global dark-mode theme using the defined color tokens: page
   background (deep navy `#0d1b2a`), surface/card background (slate `#1b2a3b`), primary accent
   (gold `#c9a84c`), body text (light slate `#e8edf2`), and secondary text (muted slate
   `#8fa3b1`), as specified in the design token configuration.
2. THE Dashboard SHALL display the application title "EduViz Insight Studio" in the page header
   using the primary accent color token (`#c9a84c`).
3. THE Dashboard SHALL organize content in a two-column layout on screens 1025 pixels wide or
   wider, with the chart column occupying at least 60% of the available width and the Sidebar
   column occupying at most 40% of the available width.
4. WHEN the Dashboard loads initially, THE Dashboard SHALL display a loading spinner with a
   descriptive label in place of the chart and Sidebar.
5. WHEN the Studio begins processing an uploaded Dataset, THE Dashboard SHALL display a loading
   spinner with the label "Analyzing your dataset…" in place of the chart and Sidebar.
6. WHEN processing completes (successfully or with an error), THE Dashboard SHALL replace the
   loading spinner with the chart and Sidebar (or the appropriate error state).
7. On screens narrower than 1025 pixels, THE Dashboard SHALL stack the chart and Sidebar
   vertically in a single column.

---

### Requirement 10: Session State and Reset

**User Story:** As a User, I want to clear the current session and upload a new dataset without
refreshing the browser, so that I can analyze multiple datasets in a single sitting.

#### Acceptance Criteria

1. WHEN a Session is active (a Cleaned Dataset is present), THE Dashboard SHALL display a
   visible and enabled "Upload New Dataset" button that, when clicked, presents a confirmation
   prompt before clearing the Session state (Cleaned Dataset, chart, Moving Average settings,
   and Narrative).
2. WHEN the User confirms the reset action, THE Dashboard SHALL return to the initial upload
   state — upload widget visible, no Cleaned Dataset, chart, Moving Average settings, or
   Narrative present — within 500 ms of confirmation.
3. WHILE a browser tab or window containing the Studio remains open, THE Studio SHALL preserve
   the current Session state (Cleaned Dataset, chart configuration, and Narrative) across
   browser page refreshes.
4. IF the reset operation fails (e.g., unexpected error during state clearing), THEN THE Studio
   SHALL preserve the existing Session state unchanged and display an error indicator to the
   User.

---

### Requirement 11: Error Resilience and Logging

**User Story:** As a User, I want the application to handle unexpected errors gracefully, so that
a single bad dataset does not crash my entire session.

#### Acceptance Criteria

1. WHEN an unhandled exception occurs during primary data processing operations (ingestion,
   cleaning, schema analysis, chart rendering, or narrative generation), THE Studio SHALL catch
   the exception, log it to the server-side application log with a timestamp and stack trace,
   display a user-readable error message naming the failed operation (e.g., "An error occurred
   during data cleaning"), and leave the UI on its current step without terminating the Session.
   Exceptions occurring within logging or cleanup routines are outside the scope of this catch
   behavior.
2. THE Studio SHALL log each Session's lifecycle events — file upload received, parsing complete,
   cleaning complete, chart type selected, narrative generated — to the server-side application
   log with ISO 8601 timestamps.
3. IF the Chart Renderer encounters a dataset column that produces all-null values after cleaning,
   THEN THE Chart Renderer SHALL exclude that column from the chart, log a warning identifying
   the excluded column name, and display a visible notice to the User listing the excluded
   column(s).
4. IF all renderable columns in the Cleaned Dataset are null after cleaning, THEN THE Chart
   Renderer SHALL not attempt to render a chart and SHALL display an error message indicating
   no renderable data is available.
