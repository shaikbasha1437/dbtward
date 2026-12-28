"""CLI, report formats, and input errors."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from dbtward.cli import main
from dbtward.samples import sample_files


def run(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(args)
    return code, out.getvalue(), err.getvalue()


def write_project(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_version():
    try:
        run(["--version"])
    except SystemExit as exc:
        assert exc.code == 0


def test_no_command():
    code, out, _ = run([])
    assert code == 2
    assert "usage" in out.lower()


def test_rules_text_and_json():
    code, out, _ = run(["rules"])
    assert code == 0
    assert "19 rules: 7 error, 8 warning, 4 info." in out
    code, out, _ = run(["rules", "--json"])
    assert code == 0
    data = json.loads(out)
    assert len(data) == 19


def test_demo_exit_codes():
    code, out, _ = run(["demo"])
    assert code == 1
    assert "Result: FAIL" in out
    code, out, _ = run(["demo", "--clean"])
    assert code == 0
    assert "0 error, 0 warning, 0 info" in out
    code, out, _ = run(["demo", "--fail-on", "none"])
    assert code == 0


def test_formats():
    for fmt in ("json", "sarif", "markdown"):
        code, out, _ = run(["demo", "--format", fmt, "--fail-on", "none"])
        assert code == 0
        if fmt != "markdown":
            json.loads(out)
        else:
            assert "dbtward" in out


def test_ignore_unknown():
    code, _, err = run(["demo", "--ignore", "nope"])
    assert code == 2
    assert "unknown rule" in err


def test_ignore_comma():
    code, out, _ = run(["demo", "--format", "json", "--ignore", "select-star,hardcoded-table"])
    data = json.loads(out)
    rules = {x["rule"] for f in data["files"] for x in f["findings"]}
    assert "select-star" not in rules
    assert data["summary"]["suppressed"] >= 2


def test_audit_directory(tmp_path):
    write_project(tmp_path, sample_files("clean"))
    code, out, _ = run(["audit", str(tmp_path)])
    assert code == 0
    assert "PASS" in out


def test_audit_missing_path(tmp_path):
    code, _, err = run(["audit", str(tmp_path / "missing")])
    assert code == 2
    assert "does not exist" in err


def test_audit_file_path(tmp_path):
    f = tmp_path / "dbt_project.yml"
    f.write_text("name: x\n", encoding="utf-8")
    code, _, err = run(["audit", str(f)])
    assert code == 2
    assert "directory" in err


def test_output_file(tmp_path):
    dest = tmp_path / "report.json"
    code, out, _ = run(["demo", "--clean", "--format", "json", "-o", str(dest)])
    assert code == 0
    assert out == ""
    json.loads(dest.read_text(encoding="utf-8"))


def test_output_bad_path(tmp_path):
    code, _, err = run(["demo", "--clean", "-o", str(tmp_path / "nope" / "x.txt")])
    assert code == 2
    assert "cannot write" in err


def test_fail_on_warning_clean():
    code, _, _ = run(["demo", "--clean", "--fail-on", "info"])
    assert code == 0
