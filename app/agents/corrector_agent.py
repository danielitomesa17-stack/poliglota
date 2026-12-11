"""Fase 1b — Agente validador/corrector.

Ciclo iterativo:  validación estática (sqlglot) + ejecución real en Docker con
ROLLBACK → si hay errores, Gemini propone un script corregido → se revalida,
hasta lograr cero errores o agotar MAX_CORRECTION_RETRIES."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel

from app.agents.base import BaseAgent
from app.db.sql_connector import SQLConnector
from app.utils.sql_utils import classify, extract_code_block, split_statements

logging.getLogger("sqlglot").setLevel(logging.ERROR)

_KNOWN_START = re.compile(
    r"^(CREATE|ALTER|DROP|INSERT|UPDATE|DELETE|SELECT|WITH|COMMENT|GRANT|REVOKE|TRUNCATE|REPLACE|"
    r"SET|USE|START|BEGIN|COMMIT|ROLLBACK|LOCK|UNLOCK|DO|CALL|COPY|\\c)\b", re.I)
_SKIP_STATIC = re.compile(r"^CREATE\s+(OR\s+REPLACE\s+)?(DEFINER\s*=\s*\S+\s+)?(FUNCTION|PROCEDURE|TRIGGER|EVENT)\b", re.I)

SYSTEM_PROMPT = (
    "Eres un DBA senior experto en {engine}. Tu tarea es reparar scripts SQL para que se ejecuten sin "
    "errores en {engine_version}. Reglas estrictas:\n"
    "1. Conserva el dialecto {engine}; no lo traduzcas a otro motor.\n"
    "2. Conserva TODAS las tablas, columnas, llaves primarias, llaves foráneas, CHECK, UNIQUE y DEFAULT; "
    "solo corrige lo que está mal (palabras clave mal escritas, tipos inexistentes, paréntesis o comas "
    "faltantes, FK que apuntan a tablas/columnas inexistentes o con tipo incompatible, orden de creación).\n"
    "3. Si una FK referencia una tabla creada después, reordena las sentencias.\n"
    "4. Si hay INSERT con datos inválidos, corrígelos para que cumplan las restricciones.\n"
    "5. No agregues CREATE DATABASE ni USE.\n"
    "6. Responde ÚNICAMENTE con el script completo dentro de un bloque ```sql, sin explicaciones."
)


@dataclass
class CorrectionAttempt:
    number: int
    errors: list[str]
    script: str


@dataclass
class CorrectionResult:
    original: str
    corrected: str
    valid: bool
    attempts: list[CorrectionAttempt] = field(default_factory=list)

    @property
    def was_modified(self) -> bool:
        return self.original.strip() != self.corrected.strip()


def static_validate(script: str, dialect: str) -> list[str]:
    errors: list[str] = []
    stmts = split_statements(script)
    if not stmts:
        return ["[estático] El script no contiene sentencias SQL."]
    for idx, st in enumerate(stmts, 1):
        if classify(st) in ("db", "session") or _SKIP_STATIC.match(st):
            continue
        snippet = re.sub(r"\s+", " ", st)[:160]
        if not _KNOWN_START.match(st):
            errors.append(f"[estático] sentencia #{idx}: palabra clave inicial no reconocida\n    → {snippet}")
            continue
        try:
            tree = sqlglot.parse_one(st, read=dialect, error_level=ErrorLevel.RAISE)
            if isinstance(tree, exp.Command) and re.match(r"^(CREATE|ALTER)\s+TABLE", st, re.I):
                errors.append(f"[estático] sentencia #{idx}: estructura CREATE/ALTER TABLE no interpretable\n    → {snippet}")
        except sqlglot.errors.ParseError as exc:
            if exc.errors:
                e0 = exc.errors[0]
                detail = f"{e0.get('description')} (línea {e0.get('line')}, col {e0.get('col')}, cerca de '{e0.get('highlight')}')"
            else:
                detail = str(exc).splitlines()[0]
            errors.append(f"[estático] sentencia #{idx}: {detail}\n    → {snippet}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"[estático] sentencia #{idx}: {str(exc).splitlines()[0]}\n    → {snippet}")
    return errors


class CorrectorAgent(BaseAgent):
    name = "Agente Corrector"

    def run(self, script: str, dialect: str) -> CorrectionResult:
        db = SQLConnector(self.s, dialect)
        engine = "MySQL" if dialect == "mysql" else "PostgreSQL"
        result = CorrectionResult(original=script, corrected=script, valid=False)
        current = script
        for attempt in range(1, self.s.max_correction_retries + 2):
            self.check_cancel()
            self.log(f"Intento {attempt}: validación estática con sqlglot ({dialect})…")
            errors = static_validate(current, dialect)
            self.log(f"Intento {attempt}: ejecución real en contenedor {engine} dentro de transacción con ROLLBACK…")
            errors += db.validate_in_transaction(split_statements(current))
            result.attempts.append(CorrectionAttempt(attempt, errors, current))
            if not errors:
                result.corrected, result.valid = current, True
                self.log(f"Script válido en {attempt} intento(s): 0 errores estáticos y 0 errores de ejecución.", "success")
                return result
            self.log(f"Se encontraron {len(errors)} error(es):", "warning")
            for e in errors[:12]:
                self.log("  " + e.splitlines()[0], "error")
            if attempt > self.s.max_correction_retries:
                break
            if self.llm is None:
                raise RuntimeError("El script tiene errores y Gemini no está configurado para corregirlo.")
            self.log(f"Solicitando corrección a Gemini ({self.llm.model})…")
            prompt = (f"Errores detectados (estáticos y de ejecución real en {engine}):\n"
                      + "\n".join(errors[:40])
                      + f"\n\nScript actual:\n```sql\n{current}\n```")
            reply = self.llm.generate(prompt, system=SYSTEM_PROMPT.format(
                engine=engine, engine_version="MySQL 8.4" if dialect == "mysql" else "PostgreSQL 16"))
            fixed = extract_code_block(reply)
            if not fixed or fixed.strip() == current.strip():
                self.log("Gemini no propuso cambios; se reintenta con el mismo contexto.", "warning")
            current = fixed or current
        result.corrected = current
        raise RuntimeError(f"No se logró validar el script tras {self.s.max_correction_retries} correcciones.")
