"""Static auditor for dbt projects."""

from __future__ import annotations

__version__ = "0.1.0"

from .audit import audit_project, audit_tree
from .report import build_result, render
from .rules import RULES, rule_list

__all__ = [
    "RULES",
    "__version__",
    "audit_project",
    "audit_tree",
    "build_result",
    "render",
    "rule_list",
]
