"""Rule catalog for dbtward."""

from __future__ import annotations

from dataclasses import dataclass

SEV_ORDER: dict[str, int] = {"error": 0, "warning": 1, "info": 2}


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    category: str
    description: str
    fix: str


_RULES: tuple[Rule, ...] = (
    # Errors (7)
    Rule(
        id="invalid-yaml",
        severity="error",
        category="syntax",
        description="YAML file cannot be parsed cleanly.",
        fix="Fix the YAML syntax error so dbt can load the configuration or schema file.",
    ),
    Rule(
        id="invalid-project-config",
        severity="error",
        category="config",
        description="dbt_project.yml is missing or lacks required name or profile fields.",
        fix="Add a valid dbt_project.yml at the project root with non-empty name and profile keys.",
    ),
    Rule(
        id="ref-cycle",
        severity="error",
        category="dependencies",
        description="Circular ref() dependency between models (including self-references).",
        fix="Remove the ref() edge that closes the cycle so the model graph stays acyclic.",
    ),
    Rule(
        id="broken-ref",
        severity="error",
        category="dependencies",
        description="ref() points to a model that does not exist in the project.",
        fix="Fix the model name in ref() or add the missing SQL model under models/.",
    ),
    Rule(
        id="broken-source",
        severity="error",
        category="dependencies",
        description="source() points to an undeclared source or table.",
        fix="Declare the source and table in a schema YAML file or fix the source() arguments.",
    ),
    Rule(
        id="duplicate-model",
        severity="error",
        category="identity",
        description="Multiple SQL model files share the same model name.",
        fix="Rename one of the conflicting .sql files so every model name in the project is unique.",
    ),
    Rule(
        id="hardcoded-secret",
        severity="error",
        category="security",
        description="Hardcoded password, API key, token or credential URI in SQL or YAML.",
        fix="Move credentials to env_var() or your warehouse profile instead of committing them.",
    ),
    # Warnings (8)
    Rule(
        id="hardcoded-table",
        severity="warning",
        category="dependencies",
        description="Hardcoded schema.table reference in FROM or JOIN instead of ref() or source().",
        fix="Replace the hardcoded table name with {{ ref('...') }} or {{ source('...', '...') }}.",
    ),
    Rule(
        id="select-star",
        severity="warning",
        category="sql",
        description="SELECT * used in a non-staging model instead of explicit columns.",
        fix="List the needed columns explicitly so upstream schema changes do not silently break downstream models.",
    ),
    Rule(
        id="missing-pk-tests",
        severity="warning",
        category="testing",
        description="Model has no primary-key tests (missing unique and not_null tests in YAML).",
        fix="Add unique and not_null data_tests on the model's primary key column (or a unique combination test).",
    ),
    Rule(
        id="layer-violation",
        severity="warning",
        category="architecture",
        description="Staging model calls ref() or mart model calls source() directly.",
        fix="Keep staging models reading from source() and mart models reading from upstream models via ref().",
    ),
    Rule(
        id="unsafe-incremental",
        severity="warning",
        category="reliability",
        description="Incremental model is missing an is_incremental() filter or unique_key.",
        fix="Add an {% if is_incremental() %} filter and set unique_key in config() to prevent duplicate rows.",
    ),
    Rule(
        id="orphan-yaml-model",
        severity="warning",
        category="schema",
        description="Model declared in YAML has no matching .sql file.",
        fix="Remove the stale YAML entry or create the matching SQL model file.",
    ),
    Rule(
        id="unused-source-table",
        severity="warning",
        category="schema",
        description="Source table declared in YAML is never referenced by source().",
        fix="Reference the source table in a staging model or remove the unused declaration from YAML.",
    ),
    Rule(
        id="sql-antipattern",
        severity="warning",
        category="sql",
        description="Model SQL ends with a semicolon or has a top-level ORDER BY without LIMIT.",
        fix="Remove trailing semicolons and drop top-level ORDER BY clauses unless paired with LIMIT.",
    ),
    # Info (4)
    Rule(
        id="missing-model-yaml",
        severity="info",
        category="documentation",
        description="SQL model has no entry in any schema YAML file.",
        fix="Add a model entry with a description and column tests to a schema.yml file.",
    ),
    Rule(
        id="missing-model-description",
        severity="info",
        category="documentation",
        description="Model entry in YAML is missing a description.",
        fix="Add a clear description explaining the model's grain and purpose.",
    ),
    Rule(
        id="missing-source-description",
        severity="info",
        category="documentation",
        description="Source or source table in YAML is missing a description.",
        fix="Add descriptions to sources and source tables so downstream users know where the data comes from.",
    ),
    Rule(
        id="naming-convention",
        severity="info",
        category="style",
        description="Model filename does not follow the layer prefix convention (stg_, int_, fct_/dim_).",
        fix="Prefix staging models with stg_, intermediate models with int_, and mart models with fct_ or dim_.",
    ),
)

RULES: dict[str, Rule] = {r.id: r for r in _RULES}


def rule_list() -> list[dict[str, str]]:
    return [
        {
            "id": r.id,
            "severity": r.severity,
            "category": r.category,
            "description": r.description,
            "fix": r.fix,
        }
        for r in _RULES
    ]
