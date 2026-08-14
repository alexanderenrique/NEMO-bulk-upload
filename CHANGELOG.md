# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-08-14

First release of **NEMO-bulk-upload**. Requires NEMO or NEMO-CE ≥ 7.3.0 and Python ≥ 3.10.

### Added

- Spreadsheet bulk create for **tool usage** (`UsageEvent`): pick type, drop xlsx/csv, **Check for errors**, then **Create records**.
- Friendly-name resolvers (username, tool name, project / PTA); no IDs and no fuzzy match.
- Optional Project / PTA defaults to the user's first active project with a warning.
- Extra spreadsheet columns warned and ignored; create-only (reject `id` column).
- Excel template download, errors-file download, audit log, and `bulk_upload.use_bulk_upload` permission.
