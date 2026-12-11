"""Utilidades léxicas para SQL: limpieza de comentarios/literales y separación
de sentencias respetando comillas, dollar-quoting ($$) y DELIMITER de MySQL."""
from __future__ import annotations

import re

_DOLLAR = re.compile(r"\$([A-Za-z_]\w*)?\$")
_DELIMITER = re.compile(r"[ \t]*DELIMITER[ \t]+(\S+)[ \t]*(?:\r?\n|$)", re.I)


def _literal_end(text: str, i: int) -> int:
    """Índice final (exclusivo) del literal que empieza en text[i]."""
    quote, j, n = text[i], i + 1, len(text)
    while j < n:
        ch = text[j]
        if ch == "\\" and quote == "'":
            j += 2
            continue
        if ch == quote:
            if j + 1 < n and text[j + 1] == quote:  # comilla escapada duplicada
                j += 2
                continue
            return j + 1
        j += 1
    return n


def _scan(sql: str, blank_literals: bool) -> str:
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c, nxt = sql[i], sql[i + 1] if i + 1 < n else ""
        if (c == "-" and nxt == "-") or c == "#":
            j = sql.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and nxt == "*":
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        if c in "'\"`":
            end = _literal_end(sql, i)
            out.append("''" if (blank_literals and c == "'") else sql[i:end])
            i = end
            continue
        if c == "$":
            m = _DOLLAR.match(sql, i)
            if m:
                tag = m.group(0)
                j = sql.find(tag, m.end())
                end = n if j < 0 else j + len(tag)
                out.append(f"{tag} {tag}" if blank_literals else sql[i:end])
                i = end
                continue
        out.append(c)
        i += 1
    return "".join(out)


def strip_comments(sql: str) -> str:
    return _scan(sql, blank_literals=False)


def strip_comments_and_literals(sql: str) -> str:
    """Versión 'limpia' para detección de dialecto: sin comentarios y con los
    literales de texto vaciados, para que su contenido no genere falsos positivos."""
    return _scan(sql, blank_literals=True)


def split_statements(sql: str) -> list[str]:
    text = strip_comments(sql)
    stmts: list[str] = []
    buf: list[str] = []
    delim, i, n = ";", 0, len(text)

    def flush():
        s = "".join(buf).strip()
        if s:
            stmts.append(s)
        buf.clear()

    while i < n:
        if i == 0 or text[i - 1] == "\n":
            m = _DELIMITER.match(text, i)
            if m:
                flush()
                delim = m.group(1)
                i = m.end()
                continue
        c = text[i]
        if c in "'\"`":
            end = _literal_end(text, i)
            buf.append(text[i:end])
            i = end
            continue
        if c == "$":
            m = _DOLLAR.match(text, i)
            if m:
                j = text.find(m.group(0), m.end())
                end = n if j < 0 else j + len(m.group(0))
                buf.append(text[i:end])
                i = end
                continue
        if text.startswith(delim, i):
            flush()
            i += len(delim)
            continue
        buf.append(c)
        i += 1
    flush()
    return stmts


_DB_RE = re.compile(r"^(CREATE|DROP)\s+(DATABASE|SCHEMA)\b|^USE\s+|^\\c(onnect)?\b", re.I)
_SESSION_RE = re.compile(r"^(SET|START\s+TRANSACTION|BEGIN|COMMIT|ROLLBACK|LOCK\s+TABLES|UNLOCK\s+TABLES)\b", re.I)
_DML_RE = re.compile(r"^(INSERT|UPDATE|DELETE|SELECT|REPLACE|TRUNCATE|WITH|COPY)\b", re.I)


def classify(stmt: str) -> str:
    """'db' (crear/usar base), 'session', 'dml' o 'ddl'."""
    s = stmt.lstrip()
    if _DB_RE.match(s):
        return "db"
    if _SESSION_RE.match(s):
        return "session"
    if _DML_RE.match(s):
        return "dml"
    return "ddl"


def extract_code_block(text: str) -> str:
    """Extrae el bloque ```sql ...``` de una respuesta de LLM."""
    m = re.search(r"```(?:sql|mysql|postgresql|postgres)?\s*\n(.*?)```", text, re.S | re.I)
    return (m.group(1) if m else text).strip()
