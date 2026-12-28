"""Parse dbt project files from disk or an in-memory file map."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .sql_utils import (
    ConfigEntry,
    RefCall,
    SourceCall,
    extract_configs,
    extract_refs,
    extract_sources,
    has_is_incremental,
    mask_sql,
    parse_suppressions,
)

SKIP_DIRS = {
    ".git",
    "target",
    "dbt_packages",
    "logs",
    ".venv",
    "venv",
    "dev-venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
}


class InputError(Exception):
    """Unreadable or missing input path."""


@dataclass
class SqlFile:
    path: str
    kind: str  # "model" | "macro" | "test"
    name: str
    text: str
    masked: str
    layer: str | None
    refs: list[RefCall]
    sources: list[SourceCall]
    configs: list[ConfigEntry]
    has_is_incremental: bool
    file_ignores: set[str]
    line_ignores: dict[int, set[str]]


@dataclass
class YamlModelEntry:
    name: str
    path: str
    line: int
    column: int
    description: str
    columns: list[dict[str, Any]]
    model_tests: list[Any]


@dataclass
class YamlSourceTable:
    name: str
    line: int
    column: int
    description: str


@dataclass
class YamlSourceEntry:
    name: str
    path: str
    line: int
    column: int
    description: str
    tables: list[YamlSourceTable]


@dataclass
class YamlFile:
    path: str
    text: str
    data: Any
    error: tuple[str, int, int] | None
    file_ignores: set[str]
    line_ignores: dict[int, set[str]]
    models: list[YamlModelEntry] = field(default_factory=list)
    sources: list[YamlSourceEntry] = field(default_factory=list)


@dataclass
class Project:
    files: dict[str, str]
    project_yml_path: str | None
    project_yml: YamlFile | None
    project_name: str | None
    sql_models: list[SqlFile]
    sql_other: list[SqlFile]
    yaml_files: list[YamlFile]
    incremental_dirs: set[str]


def _detect_layer(rel_path: str) -> str | None:
    parts = [p.lower() for p in Path(rel_path).parts]
    if "staging" in parts:
        return "staging"
    if "intermediate" in parts:
        return "intermediate"
    if "marts" in parts or "mart" in parts:
        return "marts"
    return None


def _pos(node: yaml.Node) -> tuple[int, int]:
    return node.start_mark.line + 1, node.start_mark.column + 1


def _parse_yaml(
    text: str,
) -> tuple[
    Any,
    dict[int, tuple[int, int]],
    dict[int, tuple[int, int]],
    dict[tuple[int, int], tuple[int, int]],
    tuple[str, int, int] | None,
]:
    """Parse YAML and record positions keyed by item index."""
    model_pos: dict[int, tuple[int, int]] = {}
    source_pos: dict[int, tuple[int, int]] = {}
    table_pos: dict[tuple[int, int], tuple[int, int]] = {}
    try:
        node = yaml.compose(text, Loader=yaml.SafeLoader)
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = (mark.line + 1) if mark is not None else 1
        col = (mark.column + 1) if mark is not None else 1
        problem = getattr(exc, "problem", None) or "invalid YAML syntax"
        return None, model_pos, source_pos, table_pos, (str(problem), line, col)

    if isinstance(node, yaml.MappingNode):
        for k_node, v_node in node.value:
            key = k_node.value if isinstance(k_node, yaml.ScalarNode) else None
            if key == "models" and isinstance(v_node, yaml.SequenceNode):
                for idx, item in enumerate(v_node.value):
                    model_pos[idx] = _pos(item)
                    if isinstance(item, yaml.MappingNode):
                        for mk, mv in item.value:
                            if isinstance(mk, yaml.ScalarNode) and mk.value == "name":
                                model_pos[idx] = _pos(mv)
            elif key == "sources" and isinstance(v_node, yaml.SequenceNode):
                for sidx, item in enumerate(v_node.value):
                    source_pos[sidx] = _pos(item)
                    if not isinstance(item, yaml.MappingNode):
                        continue
                    for sk, sv in item.value:
                        if isinstance(sk, yaml.ScalarNode) and sk.value == "name":
                            source_pos[sidx] = _pos(sv)
                        elif isinstance(sk, yaml.ScalarNode) and sk.value == "tables":
                            if isinstance(sv, yaml.SequenceNode):
                                for tidx, t_item in enumerate(sv.value):
                                    table_pos[(sidx, tidx)] = _pos(t_item)
                                    if isinstance(t_item, yaml.MappingNode):
                                        for tk, tv in t_item.value:
                                            if (
                                                isinstance(tk, yaml.ScalarNode)
                                                and tk.value == "name"
                                            ):
                                                table_pos[(sidx, tidx)] = _pos(tv)
    return data, model_pos, source_pos, table_pos, None


def _extract_tests_list(mapping: dict[str, Any]) -> list[Any]:
    out: list[Any] = []
    for key in ("data_tests", "tests"):
        val = mapping.get(key)
        if isinstance(val, list):
            out.extend(val)
    return out


def _desc(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _build_yaml_file(path: str, text: str) -> YamlFile:
    file_ign, line_ign = parse_suppressions(text, "yaml")
    data, model_pos, source_pos, table_pos, err = _parse_yaml(text)
    yf = YamlFile(
        path=path,
        text=text,
        data=data,
        error=err,
        file_ignores=file_ign,
        line_ignores=line_ign,
    )
    if err is not None or not isinstance(data, dict):
        return yf

    raw_models = data.get("models")
    if isinstance(raw_models, list):
        for idx, item in enumerate(raw_models):
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            name = item["name"].strip()
            if not name:
                continue
            line, col = model_pos.get(idx, (1, 1))
            cols = [c for c in (item.get("columns") or []) if isinstance(c, dict)]
            yf.models.append(
                YamlModelEntry(
                    name=name,
                    path=path,
                    line=line,
                    column=col,
                    description=_desc(item.get("description")),
                    columns=cols,
                    model_tests=_extract_tests_list(item),
                )
            )

    raw_sources = data.get("sources")
    if isinstance(raw_sources, list):
        for sidx, item in enumerate(raw_sources):
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            sname = item["name"].strip()
            if not sname:
                continue
            sline, scol = source_pos.get(sidx, (1, 1))
            tables: list[YamlSourceTable] = []
            raw_tables = item.get("tables")
            if isinstance(raw_tables, list):
                for tidx, t in enumerate(raw_tables):
                    if not isinstance(t, dict) or not isinstance(t.get("name"), str):
                        continue
                    tname = t["name"].strip()
                    if not tname:
                        continue
                    tline, tcol = table_pos.get((sidx, tidx), (sline, scol))
                    tables.append(
                        YamlSourceTable(
                            name=tname,
                            line=tline,
                            column=tcol,
                            description=_desc(t.get("description")),
                        )
                    )
            yf.sources.append(
                YamlSourceEntry(
                    name=sname,
                    path=path,
                    line=sline,
                    column=scol,
                    description=_desc(item.get("description")),
                    tables=tables,
                )
            )
    return yf


def _collect_incremental_dirs(models_cfg: Any, prefix: tuple[str, ...] = ()) -> set[str]:
    out: set[str] = set()
    if not isinstance(models_cfg, dict):
        return out
    mat = models_cfg.get("+materialized")
    if isinstance(mat, str) and mat.lower() == "incremental":
        out.add("/".join(prefix))
    for k, v in models_cfg.items():
        if isinstance(k, str) and not k.startswith("+") and isinstance(v, dict):
            out.update(_collect_incremental_dirs(v, prefix + (k,)))
    return out


def _build_sql_file(path: str, kind: str, text: str) -> SqlFile:
    file_ign, line_ign = parse_suppressions(text, "sql")
    return SqlFile(
        path=path,
        kind=kind,
        name=Path(path).stem,
        text=text,
        masked=mask_sql(text),
        layer=_detect_layer(path) if kind == "model" else None,
        refs=extract_refs(text),
        sources=extract_sources(text),
        configs=extract_configs(text),
        has_is_incremental=has_is_incremental(text),
        file_ignores=file_ign,
        line_ignores=line_ign,
    )


def _path_under(rel_path: str, roots: list[str]) -> bool:
    parts = Path(rel_path).parts
    for r in roots:
        r_parts = Path(r.strip("/")).parts
        if r_parts and len(parts) > len(r_parts) and parts[: len(r_parts)] == r_parts:
            return True
    return False


def _paths(data: dict[str, Any], key: str, legacy: str, default: str) -> list[str]:
    for k in (key, legacy):
        val = data.get(k)
        if isinstance(val, list) and val and all(isinstance(x, str) for x in val):
            return list(val)
    return [default]


def parse_project_tree(files: dict[str, str]) -> Project:
    """Parse an in-memory map of {relative_posix_path: text} into a Project."""
    normalized = {Path(k).as_posix(): v for k, v in sorted(files.items())}

    project_yml_path: str | None = None
    for candidate in ("dbt_project.yml", "dbt_project.yaml"):
        if candidate in normalized:
            project_yml_path = candidate
            break

    project_yml: YamlFile | None = None
    project_name: str | None = None
    model_paths = ["models"]
    macro_paths = ["macros"]
    test_paths = ["tests"]
    incremental_dirs: set[str] = set()

    if project_yml_path is not None:
        project_yml = _build_yaml_file(project_yml_path, normalized[project_yml_path])
        if isinstance(project_yml.data, dict):
            raw_name = project_yml.data.get("name")
            if isinstance(raw_name, str) and raw_name.strip():
                project_name = raw_name.strip()
            model_paths = _paths(project_yml.data, "model-paths", "source-paths", "models")
            macro_paths = _paths(project_yml.data, "macro-paths", "macro-paths", "macros")
            test_paths = _paths(project_yml.data, "test-paths", "test-paths", "tests")
            models_cfg = project_yml.data.get("models")
            if isinstance(models_cfg, dict):
                if project_name and isinstance(models_cfg.get(project_name), dict):
                    incremental_dirs = _collect_incremental_dirs(models_cfg[project_name])
                else:
                    incremental_dirs = _collect_incremental_dirs(models_cfg)

    sql_models: list[SqlFile] = []
    sql_other: list[SqlFile] = []
    yaml_files: list[YamlFile] = []

    for rel, text in normalized.items():
        if rel == project_yml_path:
            continue
        suffix = Path(rel).suffix.lower()
        if suffix in (".yml", ".yaml"):
            if _path_under(rel, model_paths + ["models"]) or "/" not in rel:
                if rel.split("/")[0] in ("seeds", "snapshots", "analyses"):
                    continue
                yaml_files.append(_build_yaml_file(rel, text))
        elif suffix == ".sql":
            if _path_under(rel, model_paths):
                sql_models.append(_build_sql_file(rel, "model", text))
            elif _path_under(rel, macro_paths):
                sql_other.append(_build_sql_file(rel, "macro", text))
            elif _path_under(rel, test_paths):
                sql_other.append(_build_sql_file(rel, "test", text))

    return Project(
        files=normalized,
        project_yml_path=project_yml_path,
        project_yml=project_yml,
        project_name=project_name,
        sql_models=sql_models,
        sql_other=sql_other,
        yaml_files=yaml_files,
        incremental_dirs=incremental_dirs,
    )


def collect_project_files(path: str | Path) -> dict[str, str]:
    """Read relevant dbt project files (.sql, .yml, .yaml) from a directory."""
    root = Path(path)
    if not root.exists():
        raise InputError(f"path does not exist: {path}")
    if not root.is_dir():
        raise InputError(f"expected a dbt project directory, got file: {path}")

    collected: dict[str, str] = {}
    for item in sorted(root.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if item.suffix.lower() not in (".sql", ".yml", ".yaml"):
            continue
        try:
            collected[rel.as_posix()] = item.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise InputError(f"cannot read {rel.as_posix()}: {exc}") from exc
    return collected
