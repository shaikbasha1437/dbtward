"""Bundled sample dbt projects used by the demo command."""

from __future__ import annotations

from importlib import resources


def sample_files(which: str) -> dict[str, str]:
    """Return {relative_path: text} for the planted or clean sample project."""
    if which not in ("planted", "clean"):
        raise ValueError(f"unknown sample {which!r}")
    root = resources.files(__package__).joinpath(which)
    out: dict[str, str] = {}

    def walk(node, prefix: str) -> None:
        for child in sorted(node.iterdir(), key=lambda c: c.name):
            rel = f"{prefix}{child.name}"
            if child.is_dir():
                walk(child, rel + "/")
            else:
                out[rel] = child.read_text(encoding="utf-8")

    walk(root, "")
    return out
