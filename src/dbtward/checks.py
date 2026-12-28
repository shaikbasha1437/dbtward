"""Rule implementations for dbtward."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .parser import Project, SqlFile, YamlModelEntry
from .rules import RULES
from .sql_utils import (
    find_hardcoded_secrets,
    find_hardcoded_tables,
    find_select_star,
    find_trailing_semicolon,
    find_unbounded_order_by,
)

GENERIC_MART_NAMES = {"model", "models", "table", "data", "tmp", "temp", "test", "mart", "marts"}


def _finding(rule_id: str, path: str, line: int, column: int, message: str) -> dict[str, Any]:
    rule = RULES[rule_id]
    return {
        "path": path,
        "rule": rule.id,
        "severity": rule.severity,
        "category": rule.category,
        "line": max(1, line),
        "column": max(1, column),
        "message": message,
        "fix": rule.fix,
    }


def _check_project_config(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if project.project_yml is None or project.project_yml_path is None:
        out.append(
            _finding(
                "invalid-project-config",
                "dbt_project.yml",
                1,
                1,
                "dbt_project.yml is missing at the project root.",
            )
        )
        return out

    pyml = project.project_yml
    if pyml.error is not None:
        msg, line, col = pyml.error
        out.append(_finding("invalid-yaml", pyml.path, line, col, f"YAML parse error: {msg}."))
        return out

    if not isinstance(pyml.data, dict):
        out.append(
            _finding(
                "invalid-project-config",
                pyml.path,
                1,
                1,
                "dbt_project.yml must define a YAML mapping.",
            )
        )
        return out

    missing = [
        k
        for k in ("name", "profile")
        if not isinstance(pyml.data.get(k), str) or not str(pyml.data[k]).strip()
    ]
    if missing:
        out.append(
            _finding(
                "invalid-project-config",
                pyml.path,
                1,
                1,
                f"dbt_project.yml is missing required field(s): {', '.join(missing)}.",
            )
        )
    return out


def _check_yaml_syntax(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for yf in project.yaml_files:
        if yf.error is not None:
            msg, line, col = yf.error
            out.append(_finding("invalid-yaml", yf.path, line, col, f"YAML parse error: {msg}."))
    return out


def _check_duplicate_models(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    first_seen: dict[str, str] = {}
    for m in project.sql_models:
        if m.name in first_seen:
            out.append(
                _finding(
                    "duplicate-model",
                    m.path,
                    1,
                    1,
                    f"Model '{m.name}' is already defined in {first_seen[m.name]}.",
                )
            )
        else:
            first_seen[m.name] = m.path
    return out


def _external(package: str | None, project: Project) -> bool:
    if package is None:
        return False
    if project.project_name is None:
        return True
    return package != project.project_name


def _check_refs_and_cycles(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    known_models = {m.name for m in project.sql_models}
    model_by_name: dict[str, SqlFile] = {}
    for m in project.sql_models:
        model_by_name.setdefault(m.name, m)

    adj: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    for sf in project.sql_models + project.sql_other:
        for ref in sf.refs:
            if _external(ref.package, project):
                continue
            if ref.model not in known_models:
                label = (
                    f"ref('{ref.package}', '{ref.model}')"
                    if ref.package is not None
                    else f"ref('{ref.model}')"
                )
                out.append(
                    _finding(
                        "broken-ref",
                        sf.path,
                        ref.line,
                        ref.column,
                        f"{label} points to a model that does not exist in the project.",
                    )
                )
            elif sf.kind == "model" and sf.name in model_by_name and model_by_name[sf.name] is sf:
                adj[sf.name].append((ref.model, ref.line, ref.column))

    reported: set[tuple[str, ...]] = set()
    state: dict[str, int] = {}
    stack: list[str] = []

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for target, line, col in adj.get(node, []):
            if target == node:
                if (node,) not in reported:
                    reported.add((node,))
                    out.append(
                        _finding(
                            "ref-cycle",
                            model_by_name[node].path,
                            line,
                            col,
                            f"Model '{node}' references itself via ref('{node}').",
                        )
                    )
            elif state.get(target, 0) == 1:
                idx = stack.index(target)
                cycle = stack[idx:]
                min_i = min(range(len(cycle)), key=lambda i: cycle[i])
                canon = tuple(cycle[min_i:] + cycle[:min_i])
                if canon not in reported:
                    reported.add(canon)
                    chain = " -> ".join([*cycle, target])
                    out.append(
                        _finding(
                            "ref-cycle",
                            model_by_name[node].path,
                            line,
                            col,
                            f"Circular ref() dependency: {chain}.",
                        )
                    )
            elif state.get(target, 0) == 0 and target in model_by_name:
                dfs(target)
        stack.pop()
        state[node] = 2

    for name in sorted(model_by_name):
        if state.get(name, 0) == 0:
            dfs(name)
    return out


def _check_sources(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    declared: dict[str, set[str]] = {}
    for yf in project.yaml_files:
        for src in yf.sources:
            declared.setdefault(src.name, set())
            for tbl in src.tables:
                declared[src.name].add(tbl.name)

    referenced: set[tuple[str, str]] = set()
    for sf in project.sql_models + project.sql_other:
        for call in sf.sources:
            referenced.add((call.source, call.table))
            if call.source not in declared:
                out.append(
                    _finding(
                        "broken-source",
                        sf.path,
                        call.line,
                        call.column,
                        f"source('{call.source}', '{call.table}') references undeclared source "
                        f"'{call.source}'.",
                    )
                )
            elif call.table not in declared[call.source]:
                out.append(
                    _finding(
                        "broken-source",
                        sf.path,
                        call.line,
                        call.column,
                        f"source('{call.source}', '{call.table}') references undeclared table "
                        f"'{call.table}' in source '{call.source}'.",
                    )
                )

    for yf in project.yaml_files:
        for src in yf.sources:
            if not src.description:
                out.append(
                    _finding(
                        "missing-source-description",
                        yf.path,
                        src.line,
                        src.column,
                        f"Source '{src.name}' is missing a description.",
                    )
                )
            for tbl in src.tables:
                if not tbl.description:
                    out.append(
                        _finding(
                            "missing-source-description",
                            yf.path,
                            tbl.line,
                            tbl.column,
                            f"Source table '{src.name}.{tbl.name}' is missing a description.",
                        )
                    )
                if (src.name, tbl.name) not in referenced:
                    out.append(
                        _finding(
                            "unused-source-table",
                            yf.path,
                            tbl.line,
                            tbl.column,
                            f"Source table '{src.name}.{tbl.name}' is declared in YAML but never "
                            "referenced by source().",
                        )
                    )
    return out


def _test_name(item: Any) -> str:
    if isinstance(item, str):
        return item.strip().lower()
    if isinstance(item, dict) and item:
        first = next(iter(item))
        if isinstance(first, str):
            return first.strip().lower()
    return ""


def _has_pk_tests(entry: YamlModelEntry) -> bool:
    model_names = {_test_name(t) for t in entry.model_tests}
    if any("unique_combination_of_columns" in n for n in model_names):
        return True
    if "unique" in model_names and "not_null" in model_names:
        return True
    for col in entry.columns:
        tests: list[Any] = []
        for key in ("data_tests", "tests"):
            val = col.get(key)
            if isinstance(val, list):
                tests.extend(val)
        names = {_test_name(t) for t in tests}
        if "unique" in names and "not_null" in names:
            return True
    return False


def _check_yaml_models(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    sql_names = {m.name for m in project.sql_models}
    yaml_by_name: dict[str, YamlModelEntry] = {}

    for yf in project.yaml_files:
        for entry in yf.models:
            yaml_by_name.setdefault(entry.name, entry)
            if entry.name not in sql_names:
                out.append(
                    _finding(
                        "orphan-yaml-model",
                        entry.path,
                        entry.line,
                        entry.column,
                        f"Model '{entry.name}' is declared in YAML but has no matching .sql file.",
                    )
                )
                continue
            if not entry.description:
                out.append(
                    _finding(
                        "missing-model-description",
                        entry.path,
                        entry.line,
                        entry.column,
                        f"Model '{entry.name}' is missing a description in YAML.",
                    )
                )
            if not _has_pk_tests(entry):
                out.append(
                    _finding(
                        "missing-pk-tests",
                        entry.path,
                        entry.line,
                        entry.column,
                        f"Model '{entry.name}' has no column with both unique and not_null tests.",
                    )
                )

    for m in project.sql_models:
        if m.name not in yaml_by_name:
            out.append(
                _finding(
                    "missing-model-yaml",
                    m.path,
                    1,
                    1,
                    f"Model '{m.name}' has no entry in any schema YAML file.",
                )
            )
    return out


def _is_incremental_model(model: SqlFile, project: Project) -> tuple[bool, int, int]:
    for cfg in model.configs:
        if cfg.key == "materialized":
            return cfg.value.lower() == "incremental", cfg.line, cfg.column
    parts = Path(model.path).parts
    rel_dirs = parts[:-1]
    # dbt_project.yml folder keys are relative to the model path root.
    candidates = ["/".join(rel_dirs[i:]) for i in range(len(rel_dirs))]
    candidates.append("")
    for cand in candidates:
        if cand in project.incremental_dirs:
            return True, 1, 1
    if "" in project.incremental_dirs:
        return True, 1, 1
    return False, 1, 1


def _is_staging(m: SqlFile) -> bool:
    return m.layer == "staging" or m.name.startswith("stg_")


def _is_mart(m: SqlFile) -> bool:
    return m.layer == "marts" or m.name.startswith(("fct_", "dim_"))


def _check_sql_models(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in project.sql_models:
        for hit in find_hardcoded_tables(m.masked):
            out.append(
                _finding(
                    "hardcoded-table",
                    m.path,
                    hit.line,
                    hit.column,
                    f"Hardcoded table reference '{hit.value}' instead of ref() or source().",
                )
            )

        if not _is_staging(m):
            for hit in find_select_star(m.masked):
                out.append(
                    _finding(
                        "select-star",
                        m.path,
                        hit.line,
                        hit.column,
                        f"Model '{m.name}' uses SELECT {hit.value} instead of explicit columns.",
                    )
                )

        if _is_staging(m):
            for ref in m.refs:
                if _external(ref.package, project):
                    continue
                out.append(
                    _finding(
                        "layer-violation",
                        m.path,
                        ref.line,
                        ref.column,
                        f"Staging model '{m.name}' calls ref('{ref.model}') instead of reading "
                        "from source().",
                    )
                )
        if _is_mart(m):
            for src in m.sources:
                out.append(
                    _finding(
                        "layer-violation",
                        m.path,
                        src.line,
                        src.column,
                        f"Mart model '{m.name}' calls source('{src.source}', '{src.table}') "
                        "directly instead of ref().",
                    )
                )

        is_inc, inc_line, inc_col = _is_incremental_model(m, project)
        if is_inc:
            has_unique_key = any(c.key == "unique_key" and c.value for c in m.configs)
            missing: list[str] = []
            if not m.has_is_incremental:
                missing.append("an is_incremental() guard")
            if not has_unique_key:
                missing.append("a unique_key")
            if missing:
                out.append(
                    _finding(
                        "unsafe-incremental",
                        m.path,
                        inc_line,
                        inc_col,
                        f"Incremental model '{m.name}' is missing {' and '.join(missing)}.",
                    )
                )

        semi = find_trailing_semicolon(m.masked)
        if semi is not None:
            out.append(
                _finding(
                    "sql-antipattern",
                    m.path,
                    semi.line,
                    semi.column,
                    "Model SQL ends with a trailing semicolon ';', which breaks dbt view and "
                    "CTE wrapping.",
                )
            )
        order_hit = find_unbounded_order_by(m.masked)
        if order_hit is not None:
            out.append(
                _finding(
                    "sql-antipattern",
                    m.path,
                    order_hit.line,
                    order_hit.column,
                    "Top-level ORDER BY without LIMIT adds warehouse sorting cost to a model.",
                )
            )

        if m.layer == "staging" and not m.name.startswith("stg_"):
            out.append(
                _finding(
                    "naming-convention",
                    m.path,
                    1,
                    1,
                    f"Staging model '{m.name}' should start with 'stg_'.",
                )
            )
        elif m.layer == "intermediate" and not m.name.startswith("int_"):
            out.append(
                _finding(
                    "naming-convention",
                    m.path,
                    1,
                    1,
                    f"Intermediate model '{m.name}' should start with 'int_'.",
                )
            )
        elif m.layer == "marts" and not m.name.startswith(("fct_", "dim_")):
            if m.name.lower() in GENERIC_MART_NAMES or len(m.name) < 3:
                out.append(
                    _finding(
                        "naming-convention",
                        m.path,
                        1,
                        1,
                        f"Mart model '{m.name}' should start with 'fct_' or 'dim_', or use a "
                        "descriptive name.",
                    )
                )
    return out


def _check_secrets(project: Project) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path, text in sorted(project.files.items()):
        kind = "sql" if path.endswith(".sql") else "yaml"
        for hit in find_hardcoded_secrets(text, kind):
            out.append(
                _finding(
                    "hardcoded-secret",
                    path,
                    hit.line,
                    hit.column,
                    f"Hardcoded secret ({hit.value}) detected.",
                )
            )
    return out


def run_all_checks(project: Project) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    findings.extend(_check_project_config(project))
    findings.extend(_check_yaml_syntax(project))
    findings.extend(_check_duplicate_models(project))
    findings.extend(_check_refs_and_cycles(project))
    findings.extend(_check_sources(project))
    findings.extend(_check_yaml_models(project))
    findings.extend(_check_sql_models(project))
    findings.extend(_check_secrets(project))
    return findings
