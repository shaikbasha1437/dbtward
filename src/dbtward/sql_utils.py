"""Static SQL and Jinja helpers for dbtward."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .rules import RULES

BT = chr(96)


@dataclass(frozen=True)
class RefCall:
    package: str | None
    model: str
    line: int
    column: int


@dataclass(frozen=True)
class SourceCall:
    source: str
    table: str
    line: int
    column: int


@dataclass(frozen=True)
class ConfigEntry:
    key: str
    value: str
    line: int
    column: int


@dataclass(frozen=True)
class TokenHit:
    value: str
    line: int
    column: int


def offset_to_line_col(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_nl = text.rfind("\n", 0, offset)
    return line, offset - last_nl


def _blank(s: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in s)


def _scan(sql: str, mask_strings: bool, mask_jinja: bool) -> str:
    """Walk SQL, blanking comments; optionally mask string contents and Jinja."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "'" or (ch == '"' and not mask_strings):
            j = i + 1
            while j < n:
                if sql[j] == ch and j + 1 < n and sql[j + 1] == ch:
                    j += 2
                elif sql[j] == ch:
                    j += 1
                    break
                else:
                    j += 1
            span = sql[i:j]
            if mask_strings:
                closed = len(span) >= 2 and span[-1] == ch
                inner = span[1:-1] if closed else span[1:]
                out.append(ch + _blank(inner) + (ch if closed else ""))
            else:
                out.append(span)
            i = j
            continue
        if ch == "{" and nxt == "#":
            end = sql.find("#}", i + 2)
            end = n if end == -1 else end + 2
            out.append(_blank(sql[i:end]))
            i = end
            continue
        if ch == "-" and nxt == "-":
            end = sql.find("\n", i + 2)
            end = n if end == -1 else end
            out.append(" " * (end - i))
            i = end
            continue
        if ch == "/" and nxt == "*":
            end = sql.find("*/", i + 2)
            end = n if end == -1 else end + 2
            out.append(_blank(sql[i:end]))
            i = end
            continue
        if mask_jinja and ch == "{" and nxt in ("{", "%"):
            close = "}}" if nxt == "{" else "%}"
            end = sql.find(close, i + 2)
            end = n if end == -1 else end + 2
            span = sql[i:end]
            masked = _blank(span)
            if nxt == "{":
                # Keep an identifier so FROM {{ ref(...) }} is not read as a table.
                token = "__JINJA__"
                if len(masked) >= len(token) and "\n" not in masked[: len(token)]:
                    masked = token + masked[len(token) :]
                else:
                    masked = masked.replace(" ", "J", 1)
            out.append(masked)
            i = end
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def strip_comments(sql: str) -> str:
    """Blank SQL and Jinja comments, keeping string contents and line offsets."""
    return _scan(sql, mask_strings=False, mask_jinja=False)


def mask_sql(sql: str) -> str:
    """Blank comments, string contents and Jinja blocks, keeping line offsets."""
    return _scan(sql, mask_strings=True, mask_jinja=True)


_REF_RE = re.compile(
    r"\bref\s*\(\s*(['\"])([^'\"]+)\1"
    r"(?:\s*,\s*(['\"])([^'\"]+)\3)?"
    r"[^)]*\)",
    re.IGNORECASE,
)

_SOURCE_RE = re.compile(
    r"\bsource\s*\(\s*(['\"])([^'\"]+)\1\s*,\s*(['\"])([^'\"]+)\3\s*\)",
    re.IGNORECASE,
)

_CONFIG_CALL_RE = re.compile(r"\bconfig\s*\((.*?)\)\s*(?:%\}|\}\})", re.IGNORECASE | re.DOTALL)
_CONFIG_KV_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:(['\"])([^'\"]*)\2|\[([^\]]*)\]|(true|false|[0-9]+))",
    re.IGNORECASE,
)
_IS_INCREMENTAL_RE = re.compile(r"\bis_incremental\s*\(\s*\)", re.IGNORECASE)


def extract_refs(sql: str) -> list[RefCall]:
    cleaned = strip_comments(sql)
    refs: list[RefCall] = []
    for m in _REF_RE.finditer(cleaned):
        line, col = offset_to_line_col(cleaned, m.start())
        if m.group(4) is not None:
            refs.append(RefCall(package=m.group(2), model=m.group(4), line=line, column=col))
        else:
            refs.append(RefCall(package=None, model=m.group(2), line=line, column=col))
    return refs


def extract_sources(sql: str) -> list[SourceCall]:
    cleaned = strip_comments(sql)
    calls: list[SourceCall] = []
    for m in _SOURCE_RE.finditer(cleaned):
        line, col = offset_to_line_col(cleaned, m.start())
        calls.append(SourceCall(source=m.group(2), table=m.group(4), line=line, column=col))
    return calls


def extract_configs(sql: str) -> list[ConfigEntry]:
    cleaned = strip_comments(sql)
    entries: list[ConfigEntry] = []
    for call in _CONFIG_CALL_RE.finditer(cleaned):
        body = call.group(1)
        body_start = call.start(1)
        for kv in _CONFIG_KV_RE.finditer(body):
            key = kv.group(1).lower()
            if kv.group(3) is not None:
                val = kv.group(3)
            elif kv.group(4) is not None:
                val = kv.group(4)
            else:
                val = kv.group(5) or ""
            line, col = offset_to_line_col(cleaned, body_start + kv.start())
            entries.append(ConfigEntry(key=key, value=val.strip(), line=line, column=col))
    return entries


def has_is_incremental(sql: str) -> bool:
    return bool(_IS_INCREMENTAL_RE.search(strip_comments(sql)))


_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")


def _tokens(sql: str) -> list[tuple[str, int]]:
    return [(m.group(0), m.start()) for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_$]*|[(),.]", sql)]


def extract_cte_names(masked_sql: str) -> set[str]:
    """Extract CTE names defined by WITH clauses."""
    tokens = _tokens(masked_sql)
    ctes: set[str] = set()
    i = 0
    n = len(tokens)
    while i < n:
        if tokens[i][0].upper() != "WITH":
            i += 1
            continue
        i += 1
        if i < n and tokens[i][0].upper() == "RECURSIVE":
            i += 1
        while i < n and _WORD.fullmatch(tokens[i][0]):
            name = tokens[i][0]
            j = i + 1
            if j < n and tokens[j][0] == "(":
                depth = 1
                j += 1
                while j < n and depth:
                    if tokens[j][0] == "(":
                        depth += 1
                    elif tokens[j][0] == ")":
                        depth -= 1
                    j += 1
            if j < n and tokens[j][0].upper() == "NOT":
                j += 1
            if j < n and tokens[j][0].upper() == "MATERIALIZED":
                j += 1
            if j >= n or tokens[j][0].upper() != "AS":
                break
            j += 1
            if j >= n or tokens[j][0] != "(":
                break
            ctes.add(name.lower())
            depth = 1
            j += 1
            while j < n and depth:
                if tokens[j][0] == "(":
                    depth += 1
                elif tokens[j][0] == ")":
                    depth -= 1
                j += 1
            if j < n and tokens[j][0] == ",":
                i = j + 1
                continue
            i = j
            break
    return ctes


_IDENT = r"(?:[A-Za-z_][A-Za-z0-9_$]*|\"[^\"]+\"|" + BT + r"[^" + BT + r"]+" + BT + r"|\[[^\]]+\])"
_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+(" + _IDENT + r"(?:\s*\.\s*" + _IDENT + r")*)",
    re.IGNORECASE,
)
_FUNC_FROM_RE = re.compile(
    r"\b(?:EXTRACT|SUBSTRING|TRIM|OVERLAY|POSITION)\s*\([^()]*$", re.IGNORECASE
)
_STOP_WORDS = (
    "WHERE|JOIN|LEFT|RIGHT|INNER|FULL|CROSS|ON|GROUP|ORDER|LIMIT|HAVING|UNION|EXCEPT|"
    "INTERSECT|QUALIFY|WINDOW|LATERAL"
)


def _split_ident(raw: str) -> list[str]:
    parts = re.findall(_IDENT, raw)
    return [p.strip('"' + BT + "[]").lower() for p in parts]


def find_hardcoded_tables(masked_sql: str) -> list[TokenHit]:
    """Find qualified table names in FROM/JOIN, including comma-separated FROM lists."""
    ctes = extract_cte_names(masked_sql)
    hits: list[TokenHit] = []
    seen: set[int] = set()

    def consider(raw: str, start: int) -> None:
        parts = _split_ident(raw)
        if len(parts) < 2 or start in seen:
            return
        if parts[0] in ctes or "__jinja__" in parts[0]:
            return
        seen.add(start)
        line, col = offset_to_line_col(masked_sql, start)
        hits.append(TokenHit(value=".".join(parts), line=line, column=col))

    for m in _TABLE_REF_RE.finditer(masked_sql):
        prefix = masked_sql[max(0, m.start() - 80) : m.start()]
        if _FUNC_FROM_RE.search(prefix):
            continue
        consider(m.group(1), m.start(1))
        # Comma-separated tables after FROM: FROM a.b, c.d x, e.f
        if not masked_sql[m.start() : m.start() + 4].upper().startswith("FROM"):
            continue
        pos = m.end()
        while True:
            rest = masked_sql[pos:]
            alias = re.match(
                r"\s+(?:AS\s+)?(?!(?:" + _STOP_WORDS + r")\b)[A-Za-z_]\w*",
                rest,
                re.IGNORECASE,
            )
            if alias:
                pos += alias.end()
                rest = masked_sql[pos:]
            comma = re.match(r"\s*,\s*(" + _IDENT + r"(?:\s*\.\s*" + _IDENT + r")*)", rest)
            if not comma:
                break
            consider(comma.group(1), pos + comma.start(1))
            pos += comma.end()
    hits.sort(key=lambda h: (h.line, h.column))
    return hits


_SELECT_STAR_RE = re.compile(
    r"(?:\bSELECT\s+(?:DISTINCT\s+|ALL\s+)?|,\s*)((?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?\*)"
    r"(?=\s*(?:,|\bFROM\b|\bEXCEPT\b|\bEXCLUDE\b|\bREPLACE\b|$|\)))",
    re.IGNORECASE,
)


def find_select_star(masked_sql: str) -> list[TokenHit]:
    hits: list[TokenHit] = []
    for m in _SELECT_STAR_RE.finditer(masked_sql):
        line, col = offset_to_line_col(masked_sql, m.start(1))
        hits.append(TokenHit(value=re.sub(r"\s+", "", m.group(1)), line=line, column=col))
    return hits


def find_trailing_semicolon(masked_sql: str) -> TokenHit | None:
    stripped = masked_sql.rstrip()
    if stripped.endswith(";"):
        idx = len(stripped) - 1
        line, col = offset_to_line_col(masked_sql, idx)
        return TokenHit(value=";", line=line, column=col)
    return None


def find_unbounded_order_by(masked_sql: str) -> TokenHit | None:
    """Top-level ORDER BY (paren depth 0) with no following top-level LIMIT or FETCH."""
    tokens = _tokens(masked_sql)
    depth = 0
    order_hit: TokenHit | None = None
    has_limit = False
    for i, (tok, start) in enumerate(tokens):
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            up = tok.upper()
            if up == "ORDER" and i + 1 < len(tokens) and tokens[i + 1][0].upper() == "BY":
                line, col = offset_to_line_col(masked_sql, start)
                order_hit = TokenHit(value="ORDER BY", line=line, column=col)
                has_limit = False
            elif order_hit is not None and up in ("LIMIT", "FETCH"):
                has_limit = True
    if order_hit is not None and not has_limit:
        return order_hit
    return None


_SUPPRESS_SQL_RE = re.compile(
    r"--\s*dbtward\s*:\s*ignore(-file)?\s*=\s*([A-Za-z0-9_,\s-]+)", re.IGNORECASE
)
_SUPPRESS_YAML_RE = re.compile(
    r"#\s*dbtward\s*:\s*ignore(-file)?\s*=\s*([A-Za-z0-9_,\s-]+)", re.IGNORECASE
)


def parse_suppressions(text: str, kind: str) -> tuple[set[str], dict[int, set[str]]]:
    """Return (file_level_rules, line -> rules) from inline suppression comments.

    A comment on a code line applies to that line. A comment-only line applies to the
    next non-blank line. A comment-only line before any code applies to the whole file,
    as does ignore-file=. The value all suppresses every rule.
    """
    pattern = _SUPPRESS_SQL_RE if kind == "sql" else _SUPPRESS_YAML_RE
    comment_prefix = "--" if kind == "sql" else "#"
    file_rules: set[str] = set()
    line_rules: dict[int, set[str]] = {}
    lines = text.splitlines()
    seen_code = False

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        is_comment_only = stripped.startswith(comment_prefix)
        m = pattern.search(line)
        if m:
            raw_ids = [part.strip().lower() for part in m.group(2).split(",") if part.strip()]
            valid = set(RULES) if "all" in raw_ids else {r for r in raw_ids if r in RULES}
            if valid:
                if m.group(1) or (is_comment_only and not seen_code):
                    file_rules.update(valid)
                else:
                    line_rules.setdefault(idx, set()).update(valid)
                    if is_comment_only:
                        nxt = idx + 1
                        while nxt <= len(lines) and not lines[nxt - 1].strip():
                            nxt += 1
                        if nxt <= len(lines):
                            line_rules.setdefault(nxt, set()).update(valid)
        if stripped and not is_comment_only:
            seen_code = True
    return file_rules, line_rules


_SECRET_URI_RE = re.compile(
    r"\b(?:postgres(?:ql)?|mysql|snowflake|redshift|mssql|mongodb(?:\+srv)?|redis|https?)"
    r"://[^\s:/'\"{}]+:([^\s@/'\"{}]+)@",
    re.IGNORECASE,
)
_SECRET_KV_RE = re.compile(
    r"(?<![A-Za-z0-9_])(password|passwd|pwd|api[_-]?key|secret[_-]?key|access[_-]?token|"
    r"auth[_-]?token|client[_-]?secret|private[_-]?key)"
    r"\s*[:=]\s*(['\"]?)([^\s'\",})\]#]+)\2",
    re.IGNORECASE,
)
_SAFE_SECRET_VALUES = {
    "none",
    "null",
    "true",
    "false",
    "redacted",
    "changeme",
    "placeholder",
    "password",
    "***",
    "...",
}


def _templated(value: str) -> bool:
    return value.startswith(("$", "<", "{", "%")) or "{{" in value or "{%" in value


def find_hardcoded_secrets(text: str, kind: str) -> list[TokenHit]:
    """Scan SQL or YAML text for literal passwords, keys, tokens or credential URIs."""
    hits: list[TokenHit] = []
    suppress_re = _SUPPRESS_SQL_RE if kind == "sql" else _SUPPRESS_YAML_RE
    for line_no, line in enumerate(text.splitlines(), start=1):
        if suppress_re.search(line):
            continue
        found = False
        m_uri = _SECRET_URI_RE.search(line)
        if m_uri:
            pw = m_uri.group(1)
            if not _templated(pw) and pw.lower() not in _SAFE_SECRET_VALUES:
                hits.append(
                    TokenHit(
                        value="connection URI with a password",
                        line=line_no,
                        column=m_uri.start() + 1,
                    )
                )
                found = True
        if found:
            continue
        for m_kv in _SECRET_KV_RE.finditer(line):
            val = m_kv.group(3)
            if _templated(val) or len(val) < 4 or val.lower() in _SAFE_SECRET_VALUES:
                continue
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\(\)?", val) and m_kv.group(2) == "":
                continue
            hits.append(TokenHit(value=m_kv.group(1), line=line_no, column=m_kv.start() + 1))
            break
    return hits
