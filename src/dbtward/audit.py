"""Orchestrate dbt project auditing and suppression."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .checks import run_all_checks
from .parser import collect_project_files, parse_project_tree
from .rules import SEV_ORDER


def audit_tree(files: dict[str, str], ignore: set[str] | None = None) -> dict[str, Any]:
    """Audit an in-memory map of {relative_path: content}."""
    ignored = set(ignore or ())
    project = parse_project_tree(files)
    raw_findings = run_all_checks(project)

    file_ignores: dict[str, set[str]] = {}
    line_ignores: dict[str, dict[int, set[str]]] = {}
    if project.project_yml is not None:
        file_ignores[project.project_yml.path] = project.project_yml.file_ignores
        line_ignores[project.project_yml.path] = project.project_yml.line_ignores
    for yf in project.yaml_files:
        file_ignores[yf.path] = yf.file_ignores
        line_ignores[yf.path] = yf.line_ignores
    for sf in project.sql_models + project.sql_other:
        file_ignores[sf.path] = sf.file_ignores
        line_ignores[sf.path] = sf.line_ignores

    active_by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    suppressed_by: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for f in raw_findings:
        path = f["path"]
        rule = f["rule"]
        line = f["line"]
        item = {k: v for k, v in f.items() if k != "path"}
        if rule in ignored:
            item["suppressed_by"] = "--ignore"
            suppressed_by[path].append(item)
        elif rule in file_ignores.get(path, set()):
            item["suppressed_by"] = "inline (file)"
            suppressed_by[path].append(item)
        elif rule in line_ignores.get(path, {}).get(line, set()):
            item["suppressed_by"] = "inline"
            suppressed_by[path].append(item)
        else:
            active_by[path].append(item)

    all_paths = sorted(
        set(project.files) | set(active_by) | set(suppressed_by) | {"dbt_project.yml"}
        if project.project_yml is None
        else set(project.files) | set(active_by) | set(suppressed_by)
    )
    file_reports: list[dict[str, Any]] = []
    for path in all_paths:
        active = sorted(
            active_by[path],
            key=lambda x: (x["line"], x["column"], SEV_ORDER[x["severity"]], x["rule"]),
        )
        suppressed = sorted(
            suppressed_by[path],
            key=lambda x: (x["line"], x["column"], x["rule"]),
        )
        file_reports.append({"path": path, "findings": active, "suppressed": suppressed})

    return {
        "files": file_reports,
        "models": len(project.sql_models),
        "sources": sum(len(yf.sources) for yf in project.yaml_files),
    }


def audit_project(path: str | Path, ignore: set[str] | None = None) -> dict[str, Any]:
    """Audit a dbt project directory on disk."""
    return audit_tree(collect_project_files(path), ignore=ignore)
