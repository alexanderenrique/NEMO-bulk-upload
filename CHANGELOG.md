# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-08-15

### Added

- Spreadsheet bulk create for **billing rates** (`NEMO_billing.rates.Rate`) when NEMO-billing is installed: rate type, item, category, amount, required effective date, optional flat/daily/schedule/fees.
- Friendly-name resolvers for rate type, category, schedule, tool/area/consumable; create-only dated rates (annual FY workflow).
- Optional `NEMO-billing` extra in packaging docs; Create requires `rates.add_rate`.
- Rate type is omitted from the picker when `NEMO_billing.rates` is not installed.

### Changed

- Preview **Resolved PTA** column only appears for upload types that use Project / PTA.
- Create path supports optional per-type `save_instance` (rates use `Rate.save_with_user` for audit log).

## [1.0.0] - 2026-08-14

First release of **NEMO-bulk-upload**. Requires NEMO or NEMO-CE ≥ 7.3.0 and Python ≥ 3.10.

### Added

- Spreadsheet bulk create for **tool usage** (`UsageEvent`): pick type, drop xlsx/csv, **Check for errors**, then **Create records**.
- Friendly-name resolvers (username, tool name, project / PTA); no IDs and no fuzzy match.
- Optional Project / PTA defaults to the user's first active project with a warning.
- Extra spreadsheet columns warned and ignored; create-only (reject `id` column).
- Excel template download, errors-file download, audit log, and `bulk_upload.use_bulk_upload` permission.
