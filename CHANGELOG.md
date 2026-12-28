# Changelog

## 0.1.0 (2026-12-28)

First version.

- Statically audits dbt project directories offline (`dbt_project.yml`, `models/**/*.sql`, `models/**/*.yml`, `macros/**/*.sql`, `tests/**/*.sql`) without requiring `dbt-core` or a warehouse connection.
- 19 rules (7 error, 8 warning, 4 info): invalid YAML, missing or incomplete `dbt_project.yml`, circular `ref()` cycles, broken `ref()` and `source()` calls, duplicate model names, hardcoded secrets, hardcoded table references, `SELECT *` in non-staging models, missing primary-key tests (supporting both `data_tests:` and legacy `tests:`), staging/mart layer violations, unsafe incremental models, orphan YAML models, unused source tables, SQL anti-patterns (trailing semicolons and unbounded `ORDER BY`), missing model YAML coverage, missing model/source descriptions, and layer naming conventions.
- Inline suppression with `-- dbtward: ignore=RULE_ID` (SQL) and `# dbtward: ignore=RULE_ID` (YAML), plus `--ignore RULE_ID`.
- Text, JSON, Markdown and SARIF reports, with `--fail-on error|warning|info|none`.
- Commands: `audit`, `rules` and `demo` (with `--clean`).
