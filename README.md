# dbtward

Statically audit a dbt project offline. dbtward reads `dbt_project.yml`, model SQL, schema YAML, macros and singular tests, and reports broken `ref()` and `source()` calls, `ref()` cycles, duplicate model names, hardcoded tables and secrets, missing tests, and model hygiene issues. It does not install `dbt-core` and does not connect to a warehouse.

## Install

[![PyPI](https://img.shields.io/pypi/v/dbtward)](https://pypi.org/project/dbtward/)
[![CI](https://github.com/shaikbasha1437/dbtward/actions/workflows/ci.yml/badge.svg)](https://github.com/shaikbasha1437/dbtward/actions/workflows/ci.yml)

Install from PyPI:

```bash
pip install dbtward
```

Or install from GitHub:

```bash
pip install "dbtward @ git+https://github.com/shaikbasha1437/dbtward.git"
```

Python 3.11 or later. The only runtime dependency is PyYAML.

## Usage

```bash
dbtward audit path/to/dbt_project
dbtward audit path/to/dbt_project --format json
dbtward audit path/to/dbt_project --format markdown --fail-on warning
dbtward audit path/to/dbt_project --format sarif -o dbtward.sarif
dbtward audit path/to/dbt_project --ignore select-star,naming-convention
dbtward rules
dbtward demo
dbtward demo --clean
dbtward --version
```

`audit` takes one dbt project directory. `--format` is `text` (default), `json`, `markdown` or `sarif`. `--fail-on` is `error` (default), `warning`, `info` or `none`, and the command exits 1 when a finding at that severity or worse remains. `--ignore` can be repeated or given a comma-separated list. Exit code 2 means bad input.

### Suppressing findings

In SQL, put `-- dbtward: ignore=RULE_ID` on the line of the finding, or on the line above it. In YAML, use `# dbtward: ignore=RULE_ID`. Lists are comma-separated. `ignore-file=RULE_ID`, or a suppression comment before any code in the file, suppresses that rule for the whole file. `all` suppresses every rule.

```sql
select * from {{ ref('stg_orders') }} -- dbtward: ignore=select-star
```

```yaml
# dbtward: ignore=missing-pk-tests
```

## Demo

`dbtward demo` audits a bundled sample project with planted issues:

```text
dbt_project.yml
       1:1  ERROR  invalid-project-config  [config]
                   dbt_project.yml is missing required field(s): profile.
                   Fix: Add a valid dbt_project.yml at the project root with non-empty name and profile keys.

macros/load_orders.sql
      2:10  ERROR  hardcoded-secret  [security]
                   Hardcoded secret (password) detected.
                   Fix: Move credentials to env_var() or your warehouse profile instead of committing them.

models/intermediate/customers.sql
       1:1  INFO   missing-model-yaml  [documentation]
                   Model 'customers' has no entry in any schema YAML file.
                   Fix: Add a model entry with a description and column tests to a schema.yml file.
       1:1  INFO   naming-convention  [style]
                   Intermediate model 'customers' should start with 'int_'.
                   Fix: Prefix staging models with stg_, intermediate models with int_, and mart models with fct_ or dim_.
      4:14  ERROR  broken-ref  [dependencies]
                   ref('stg_regions') points to a model that does not exist in the project.
                   Fix: Fix the model name in ref() or add the missing SQL model under models/.

models/intermediate/int_customer_orders.sql
       1:1  INFO  missing-model-yaml  [documentation]
                  Model 'int_customer_orders' has no entry in any schema YAML file.
                  Fix: Add a model entry with a description and column tests to a schema.yml file.

models/intermediate/int_order_items.sql
       1:1  INFO   missing-model-yaml  [documentation]
                   Model 'int_order_items' has no entry in any schema YAML file.
                   Fix: Add a model entry with a description and column tests to a schema.yml file.
       4:9  ERROR  ref-cycle  [dependencies]
                   Circular ref() dependency: int_customer_orders -> int_order_items -> int_customer_orders.
                   Fix: Remove the ref() edge that closes the cycle so the model graph stays acyclic.

models/marts/broken.yml
       4:4  ERROR  invalid-yaml  [syntax]
                   YAML parse error: expected <block end>, but found '<block mapping start>'.
                   Fix: Fix the YAML syntax error so dbt can load the configuration or schema file.

models/marts/data.sql
       1:1  INFO     naming-convention  [style]
                     Mart model 'data' should start with 'fct_' or 'dim_', or use a descriptive name.
                     Fix: Prefix staging models with stg_, intermediate models with int_, and mart models with fct_ or dim_.
      3:32  WARNING  sql-antipattern  [sql]
                     Model SQL ends with a trailing semicolon ';', which breaks dbt view and CTE wrapping.
                     Fix: Remove trailing semicolons and drop top-level ORDER BY clauses unless paired with LIMIT.

models/marts/dim_customers.sql
       4:9  WARNING  layer-violation  [architecture]
                     Mart model 'dim_customers' calls source('shop', 'customers') directly instead of ref().
                     Fix: Keep staging models reading from source() and mart models reading from upstream models via ref().
       5:1  WARNING  sql-antipattern  [sql]
                     Top-level ORDER BY without LIMIT adds warehouse sorting cost to a model.
                     Fix: Remove trailing semicolons and drop top-level ORDER BY clauses unless paired with LIMIT.

models/marts/dup/fct_revenue.sql
       1:1  INFO  missing-model-yaml  [documentation]
                  Model 'fct_revenue' has no entry in any schema YAML file.
                  Fix: Add a model entry with a description and column tests to a schema.yml file.

models/marts/fct_orders.sql
      1:11  WARNING  unsafe-incremental  [reliability]
                     Incremental model 'fct_orders' is missing an is_incremental() guard and a unique_key.
                     Fix: Add an {% if is_incremental() %} filter and set unique_key in config() to prevent duplicate rows.
       4:5  WARNING  select-star  [sql]
                     Model 'fct_orders' uses SELECT * instead of explicit columns.
                     Fix: List the needed columns explicitly so upstream schema changes do not silently break downstream models.
       6:6  WARNING  hardcoded-table  [dependencies]
                     Hardcoded table reference 'analytics.order_payments' instead of ref() or source().
                     Fix: Replace the hardcoded table name with {{ ref('...') }} or {{ source('...', '...') }}.

models/marts/fct_revenue.sql
       1:1  ERROR  duplicate-model  [identity]
                   Model 'fct_revenue' is already defined in models/marts/dup/fct_revenue.sql.
                   Fix: Rename one of the conflicting .sql files so every model name in the project is unique.
       1:1  INFO   missing-model-yaml  [documentation]
                   Model 'fct_revenue' has no entry in any schema YAML file.
                   Fix: Add a model entry with a description and column tests to a schema.yml file.

models/marts/schema.yml
     11:11  WARNING  missing-pk-tests  [testing]
                     Model 'dim_customers' has no column with both unique and not_null tests.
                     Fix: Add unique and not_null data_tests on the model's primary key column (or a unique combination test).

models/staging/_sources.yml
     13:15  WARNING  unused-source-table  [schema]
                     Source table 'shop.legacy_events' is declared in YAML but never referenced by source().
                     Fix: Reference the source table in a staging model or remove the unused declaration from YAML.
     13:15  INFO     missing-source-description  [documentation]
                     Source table 'shop.legacy_events' is missing a description.
                     Fix: Add descriptions to sources and source tables so downstream users know where the data comes from.

models/staging/orders.sql
       1:1  INFO  naming-convention  [style]
                  Staging model 'orders' should start with 'stg_'.
                  Fix: Prefix staging models with stg_, intermediate models with int_, and mart models with fct_ or dim_.

models/staging/schema.yml
     18:11  INFO     missing-model-description  [documentation]
                     Model 'stg_payments' is missing a description in YAML.
                     Fix: Add a clear description explaining the model's grain and purpose.
     38:11  WARNING  orphan-yaml-model  [schema]
                     Model 'stg_legacy_returns' is declared in YAML but has no matching .sql file.
                     Fix: Remove the stale YAML entry or create the matching SQL model file.

models/staging/stg_customers.sql
       4:9  WARNING  layer-violation  [architecture]
                     Staging model 'stg_customers' calls ref('stg_orders') instead of reading from source().
                     Fix: Keep staging models reading from source() and mart models reading from upstream models via ref().

models/staging/stg_orders.sql
  No issues found.

models/staging/stg_payments.sql
  No issues found.

models/staging/stg_products.sql
       4:9  ERROR  broken-source  [dependencies]
                   source('shop', 'prodcuts') references undeclared table 'prodcuts' in source 'shop'.
                   Fix: Declare the source and table in a schema YAML file or fix the source() arguments.

Summary: 7 error, 10 warning, 10 info in 19 files, 13 models (0 suppressed)
Result: FAIL (fail-on error)
```

`dbtward demo --clean` audits a bundled clean project and reports 0 findings.

## Rules

| Rule | Severity | Category | Description |
| --- | --- | --- | --- |
| invalid-yaml | error | syntax | YAML file cannot be parsed cleanly. |
| invalid-project-config | error | config | dbt_project.yml is missing or lacks required name or profile fields. |
| ref-cycle | error | dependencies | Circular ref() dependency between models (including self-references). |
| broken-ref | error | dependencies | ref() points to a model that does not exist in the project. |
| broken-source | error | dependencies | source() points to an undeclared source or table. |
| duplicate-model | error | identity | Multiple SQL model files share the same model name. |
| hardcoded-secret | error | security | Hardcoded password, API key, token or credential URI in SQL or YAML. |
| hardcoded-table | warning | dependencies | Hardcoded schema.table reference in FROM or JOIN instead of ref() or source(). |
| select-star | warning | sql | SELECT * used in a non-staging model instead of explicit columns. |
| missing-pk-tests | warning | testing | Model has no primary-key tests (missing unique and not_null tests in YAML). |
| layer-violation | warning | architecture | Staging model calls ref() or mart model calls source() directly. |
| unsafe-incremental | warning | reliability | Incremental model is missing an is_incremental() filter or unique_key. |
| orphan-yaml-model | warning | schema | Model declared in YAML has no matching .sql file. |
| unused-source-table | warning | schema | Source table declared in YAML is never referenced by source(). |
| sql-antipattern | warning | sql | Model SQL ends with a semicolon or has a top-level ORDER BY without LIMIT. |
| missing-model-yaml | info | documentation | SQL model has no entry in any schema YAML file. |
| missing-model-description | info | documentation | Model entry in YAML is missing a description. |
| missing-source-description | info | documentation | Source or source table in YAML is missing a description. |
| naming-convention | info | style | Model filename does not follow the layer prefix convention (stg_, int_, fct_/dim_). |

Primary-key tests are recognized from both the dbt 1.8+ `data_tests:` key and the legacy `tests:` key. A model satisfies the check when one column has both `unique` and `not_null`, when the model itself lists both tests, or when it uses `unique_combination_of_columns`.

## Limits

- dbtward reads SQL and YAML as text. It does not render Jinja, so `ref()` or `source()` calls built dynamically, and tables produced by macros, are not resolved.
- `ref()` is matched by model file name. A model renamed with a `name` override in config is not tracked, and a two-argument `ref()` whose package is not this project is treated as external and not checked.
- Hardcoded table detection looks for qualified names after `FROM` or `JOIN`. Unqualified table names are not flagged, and CTE names defined in the same query are ignored.
- Secret detection is pattern-based. Unusual secret names can be missed, and a harmless literal assigned to a sensitive-looking key can be flagged.
- Layer and naming checks use folder names (`staging`, `intermediate`, `marts`) and file prefixes (`stg_`, `int_`, `fct_`, `dim_`). Mart models with another descriptive name are accepted; only generic mart names such as `data` are flagged.
- Sources declared only in packages, and models that exist only as seeds or snapshots, are outside the scan.

## Development

```bash
python -m pip install -e ".[test]"
ruff check src tests
ruff format --check src tests
python -m pytest --cov --cov-report=term-missing
```

## License

MIT
