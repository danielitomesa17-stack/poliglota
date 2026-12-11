"""Fase 1a — Agente detector de dialecto (MySQL vs PostgreSQL).

Se eliminan comentarios y literales de texto y se evalúan patrones ponderados
exclusivos de cada motor. Cada patrón suma peso × ocurrencias (tope de 3 para
que un único rasgo repetido no domine). Empates se resuelven con sqlglot."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.agents.base import BaseAgent
from app.utils.sql_utils import split_statements, strip_comments_and_literals

F = re.I | re.M
MYSQL_PATTERNS: list[tuple[str, int, str]] = [
    (r"\bAUTO_INCREMENT\b", 3, "AUTO_INCREMENT"),
    (r"\bENGINE\s*=\s*\w+", 3, "ENGINE=<motor>"),
    (r"`[^`\n]+`", 2, "Identificadores con backticks"),
    (r"\bUNSIGNED\b", 2, "UNSIGNED"),
    (r"\b(DEFAULT\s+)?CHARSET\s*=|\bCHARACTER\s+SET\s+\w+", 2, "CHARSET / CHARACTER SET"),
    (r"\b(TINYINT|MEDIUMINT|TINYTEXT|MEDIUMTEXT|LONGTEXT|LONGBLOB|MEDIUMBLOB)\b", 2, "Tipos TINY/MEDIUM/LONG"),
    (r"\bDATETIME\b", 1, "DATETIME"),
    (r"\b(?!AS\b)\w+\s+ENUM\s*\(", 2, "ENUM declarado en la columna"),
    (r"\bON\s+UPDATE\s+CURRENT_TIMESTAMP\b", 3, "ON UPDATE CURRENT_TIMESTAMP"),
    (r"^\s*DELIMITER\s+\S+", 3, "DELIMITER"),
    (r"^\s*USE\s+\w+", 1, "USE <base>"),
    (r"\bINSERT\s+IGNORE\b|\bON\s+DUPLICATE\s+KEY\b", 3, "INSERT IGNORE / ON DUPLICATE KEY"),
    (r"\b(UNIQUE\s+)?KEY\s+`?\w+`?\s*\(", 2, "KEY/INDEX dentro del CREATE TABLE"),
    (r"\bIFNULL\s*\(|\bGROUP_CONCAT\s*\(", 2, "Funciones IFNULL / GROUP_CONCAT"),
    (r"\bLOCK\s+TABLES\b", 2, "LOCK TABLES"),
]
PG_PATTERNS: list[tuple[str, int, str]] = [
    (r"\b(BIG|SMALL)?SERIAL\b", 3, "SERIAL / BIGSERIAL"),
    (r"\bGENERATED\s+(ALWAYS|BY\s+DEFAULT)\s+AS\s+IDENTITY\b", 3, "GENERATED ... AS IDENTITY"),
    (r"::\s*[A-Za-z_]\w*", 2, "Casteo con ::"),
    (r"\bCREATE\s+TYPE\s+\w+\s+AS\s+ENUM\b", 3, "CREATE TYPE ... AS ENUM"),
    (r"\bTIMESTAMPTZ\b|\bWITH(OUT)?\s+TIME\s+ZONE\b", 2, "TIMESTAMPTZ / WITH TIME ZONE"),
    (r"\bBYTEA\b", 3, "BYTEA"),
    (r"\bJSONB\b", 3, "JSONB"),
    (r"\bUUID\b(?!\s*\()", 2, "Tipo UUID"),
    (r"\$\w*\$", 3, "Dollar quoting ($$)"),
    (r"\bILIKE\b", 2, "ILIKE"),
    (r"\bRETURNING\b", 2, "RETURNING"),
    (r"\bLANGUAGE\s+plpgsql\b", 3, "LANGUAGE plpgsql"),
    (r"\bCREATE\s+SEQUENCE\b|\bNEXTVAL\s*\(", 2, "SEQUENCE / nextval()"),
    (r"\bCREATE\s+EXTENSION\b", 3, "CREATE EXTENSION"),
    (r"\b\w+\s*\[\s*\]", 2, "Tipos arreglo []"),
    (r"\bCREATE\s+DOMAIN\b", 3, "CREATE DOMAIN"),
    (r"^\s*\\c(onnect)?\b", 3, "Meta-comando \\c"),
    (r"\bDOUBLE\s+PRECISION\b", 1, "DOUBLE PRECISION"),
    (r"\"[A-Za-z_][\w ]*\"", 1, "Identificadores con comillas dobles"),
]


@dataclass
class PatternHit:
    engine: str
    label: str
    count: int
    weight: int

    @property
    def points(self) -> int:
        return self.weight * min(self.count, 3)


@dataclass
class DetectionResult:
    dialect: str
    scores: dict[str, int]
    confidence: float
    hits: list[PatternHit] = field(default_factory=list)
    tie_break: str | None = None

    @property
    def display_name(self) -> str:
        return "MySQL" if self.dialect == "mysql" else "PostgreSQL"


def detect_dialect(sql: str) -> DetectionResult:
    clean = strip_comments_and_literals(sql)
    hits: list[PatternHit] = []
    scores = {"mysql": 0, "postgres": 0}
    for engine, patterns in (("mysql", MYSQL_PATTERNS), ("postgres", PG_PATTERNS)):
        for pattern, weight, label in patterns:
            n = len(re.findall(pattern, clean, F))
            if n:
                hit = PatternHit(engine, label, n, weight)
                hits.append(hit)
                scores[engine] += hit.points
    tie_break = None
    if scores["mysql"] == scores["postgres"]:
        ok = {d: _parses(clean, d) for d in ("mysql", "postgres")}
        if ok["mysql"] != ok["postgres"]:
            dialect = "mysql" if ok["mysql"] else "postgres"
            tie_break = f"Empate de puntaje: resuelto porque solo el parser de {dialect} acepta el script."
        else:
            dialect = "postgres"
            tie_break = "Empate de puntaje y ambos parsers aceptan el script: se asume SQL estándar (PostgreSQL)."
    else:
        dialect = max(scores, key=scores.get)
    total = sum(scores.values())
    conf = scores[dialect] / total if total else 0.5
    return DetectionResult(dialect, scores, round(conf, 3), sorted(hits, key=lambda h: -h.points), tie_break)


def _parses(sql: str, dialect: str) -> bool:
    import sqlglot
    from sqlglot.errors import ErrorLevel
    try:
        for st in split_statements(sql):
            sqlglot.parse_one(st, read=dialect, error_level=ErrorLevel.RAISE)
        return True
    except Exception:  # noqa: BLE001
        return False


class DialectAgent(BaseAgent):
    name = "Agente Detector"

    def run(self, sql: str) -> DetectionResult:
        self.log("Eliminando comentarios y literales de texto antes de evaluar patrones…")
        res = detect_dialect(sql)
        for h in res.hits:
            self.log(f"  {h.engine:<8} | {h.label:<40} ×{h.count} (peso {h.weight}) = {h.points} pts")
        self.log(f"Puntaje MySQL={res.scores['mysql']}  PostgreSQL={res.scores['postgres']}")
        if res.tie_break:
            self.log(res.tie_break, "warning")
        self.log(f"Dialecto detectado: {res.display_name} (confianza {res.confidence:.0%})", "success")
        return res
