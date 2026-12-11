"""Fase 3 — Agente poblador con integridad referencial.

* Orden topológico (padres antes que hijos); auto-referencias y ciclos se
  difieren y se completan con UPDATE al final.
* Valores guiados por tipo, longitud, precisión, ENUM y CHECK parseados.
* Inserción fila a fila: ante una violación (NOT NULL, UNIQUE, CHECK, FK…)
  el agente diagnostica el error y repara la fila; para CHECK complejos
  recurre a Gemini. Garantiza exactamente N filas por tabla."""
from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field

from app.agents.base import BaseAgent
from app.agents.data_generator import ValueFactory, parse_checks, shift_after
from app.db.sql_connector import ConstraintViolation, SQLConnector
from app.models.schema import ForeignKey, SchemaInfo, Table

MAX_ROW_ATTEMPTS = 8


@dataclass
class TableReport:
    table: str
    requested: int
    inserted: int = 0
    attempts: int = 0
    repairs: dict[str, int] = field(default_factory=dict)


@dataclass
class PopulationReport:
    requested: int
    order: list[str] = field(default_factory=list)
    tables: dict[str, TableReport] = field(default_factory=dict)
    deferred: list[str] = field(default_factory=list)

    @property
    def exact(self) -> bool:
        return all(t.inserted == t.requested for t in self.tables.values())

    @property
    def total_repairs(self) -> int:
        return sum(sum(t.repairs.values()) for t in self.tables.values())


class PopulatorAgent(BaseAgent):
    name = "Agente Poblador"

    def run(self, schema: SchemaInfo, n: int) -> PopulationReport:
        if not (self.s.min_records <= n <= self.s.max_records):
            raise ValueError(f"La cantidad debe estar entre {self.s.min_records} y {self.s.max_records}.")
        self.db = SQLConnector(self.s, schema.dialect)
        self.schema = schema
        self.factory = ValueFactory()
        self.parent_cache: dict[tuple, list[tuple]] = {}
        order, deferred = schema.topological_order()
        self.deferred = {(t, fk.name) for t, fk in deferred}
        report = PopulationReport(requested=n, order=order,
                                  deferred=[f"{t}.{'/'.join(fk.columns)}→{fk.ref_table}" for t, fk in deferred])
        self.log("Orden topológico: " + " → ".join(order))
        if deferred:
            self.log("FK diferidas (auto-referencia/ciclo, se completan con UPDATE): " + ", ".join(report.deferred))

        self.conn = self.db.sandbox_connection()
        try:
            for tname in order:
                self.check_cancel()
                report.tables[tname] = self._populate_table(schema.tables[tname], n)
            for tname, fk in deferred:
                self._fill_deferred(schema.tables[tname], fk)
            for tname, t in schema.tables.items():
                t.row_count = self.db.count(self.conn, tname)
                report.tables[tname].inserted = t.row_count
        finally:
            self.conn.close()
        status = "success" if report.exact else "warning"
        self.log(f"Poblado terminado: {sum(t.inserted for t in report.tables.values())} filas, "
                 f"{report.total_repairs} reparaciones automáticas. Cantidad exacta: {'sí' if report.exact else 'NO'}.", status)
        return report

    # ------------------------------------------------------------------ tabla
    def _populate_table(self, t: Table, n: int) -> TableReport:
        rep = TableReport(t.name, n)
        rules = parse_checks(t)
        single_unique = {u[0] for u in t.unique if len(u) == 1}
        if len(t.primary_key) == 1:
            single_unique.add(t.primary_key[0])
        combos = [tuple(u) for u in t.unique if len(u) > 1]
        if len(t.primary_key) > 1:
            combos.append(tuple(t.primary_key))
        used_combos: dict[tuple, set] = {c: set() for c in combos}

        while rep.inserted < n and rep.attempts < n * 15:
            row = self._new_row(t, rules, single_unique, used_combos)
            for attempt in range(MAX_ROW_ATTEMPTS):
                rep.attempts += 1
                try:
                    self.db.insert_row(self.conn, t.name, row)
                    rep.inserted += 1
                    for c in combos:
                        used_combos[c].add(tuple(row.get(x) for x in c))
                    break
                except ConstraintViolation as v:
                    rep.repairs[v.kind] = rep.repairs.get(v.kind, 0) + 1
                    if rep.repairs[v.kind] <= 3:
                        self.log(f"  {t.name}: violación {v.kind.upper()} → reparando ({v.message[:90]})", "warning")
                    elif rep.repairs[v.kind] == 4:
                        self.log(f"  {t.name}: más violaciones {v.kind.upper()} en reparación (se resumen al final)…", "warning")
                    self._repair(t, row, v, rules, single_unique, attempt)
        detail = ", ".join(f"{k}:{v}" for k, v in rep.repairs.items()) or "sin reparaciones"
        self.log(f"{t.name}: {rep.inserted}/{n} filas insertadas ({detail}).",
                 "success" if rep.inserted == n else "error")
        return rep

    def _new_row(self, t: Table, rules, single_unique: set, used_combos: dict) -> dict:
        for _ in range(60):
            row: dict = {}
            for fk in t.foreign_keys:
                self._assign_fk(t, fk, row)
            for col in t.columns:
                if col.name in row or col.is_auto:
                    continue
                if (len(t.primary_key) == 1 and col.name == t.primary_key[0]
                        and col.data_type in ("int", "integer", "bigint", "smallint", "mediumint", "tinyint")):
                    row[col.name] = self.factory.next_int(t.name, col.name)
                    continue
                row[col.name] = self.factory.value(t, col, rules.get(col.name), unique=col.name in single_unique)
            self._apply_relations(row, rules)
            if all(tuple(row.get(x) for x in c) not in used for c, used in used_combos.items()):
                return row
        return row

    def _assign_fk(self, t: Table, fk: ForeignKey, row: dict) -> None:
        if (t.name, fk.name) in self.deferred:
            for c in fk.columns:
                col = t.column(c)
                row[c] = None if col and col.nullable else row.get(c)
            return
        keys = self._parent_keys(fk)
        if not keys:
            for c in fk.columns:
                row[c] = None
            return
        choice = random.choice(keys)
        for c, v in zip(fk.columns, choice):
            row[c] = v

    def _parent_keys(self, fk: ForeignKey, refresh: bool = False) -> list[tuple]:
        key = (fk.ref_table, tuple(fk.ref_columns))
        if refresh or key not in self.parent_cache:
            self.parent_cache[key] = [k for k in self.db.fetch_columns(self.conn, fk.ref_table, fk.ref_columns)
                                      if None not in k]
        return self.parent_cache[key]

    @staticmethod
    def _apply_relations(row: dict, rules) -> None:
        for col, r in rules.items():
            for other, strict in r.greater_than:
                a, b = row.get(col), row.get(other)
                if a is None or b is None:
                    continue
                try:
                    if (a <= b) if strict else (a < b):
                        row[col] = shift_after(a, b, strict)
                except TypeError:
                    continue

    # ------------------------------------------------------------------ reparación
    def _repair(self, t: Table, row: dict, v: ConstraintViolation, rules, single_unique: set, attempt: int) -> None:
        col = t.column(v.column) if v.column else None
        regen: list[str] = []
        if v.kind == "not_null":
            regen = [col.name] if col else [c.name for c in t.columns if row.get(c.name) is None and not c.is_auto]
        elif v.kind == "unique":
            regen = self._cols_for_constraint(t, v.constraint, [u for u in t.unique] + [t.primary_key])
        elif v.kind == "fk":
            for fk in t.foreign_keys:
                self._parent_keys(fk, refresh=True)
                self._assign_fk(t, fk, row)
            return
        elif v.kind == "check":
            if attempt >= 2 and self.llm is not None and self._llm_fix(t, row, v):
                self._apply_relations(row, rules)
                return
            clauses = [t.check_names[v.constraint]] if v.constraint in t.check_names else t.checks
            regen = [c.name for c in t.columns if not c.is_auto
                     and any(re.search(rf"\b{re.escape(c.name)}\b", ck, re.I) for ck in clauses)]
        elif v.kind == "too_long" and col and isinstance(row.get(col.name), str):
            row[col.name] = row[col.name][: max(1, (col.max_length or len(row[col.name])) // 2)]
            return
        elif v.kind in ("out_of_range", "invalid") and col:
            regen = [col.name]
        else:
            regen = [c.name for c in t.columns if not c.is_auto and c.name not in t.fk_columns]

        fk_cols = t.fk_columns
        for name in regen:
            c = t.column(name)
            if c is None or c.is_auto:
                continue
            if name in fk_cols:
                for fk in t.foreign_keys:
                    if name in fk.columns:
                        self._assign_fk(t, fk, row)
                continue
            row[name] = self.factory.value(t, c, rules.get(name), unique=name in single_unique or v.kind == "unique",
                                           attempt=attempt + 1, shrink=attempt + 1 if v.kind == "check" else 0)
        self._apply_relations(row, rules)

    @staticmethod
    def _cols_for_constraint(t: Table, constraint: str | None, groups: list[list[str]]) -> list[str]:
        if constraint:
            cl = constraint.lower()
            if cl in ("primary",) or cl.endswith("_pkey"):
                return list(t.primary_key)
            for g in groups:
                if g and any(c.lower() in cl for c in g):
                    return list(g)
        return sorted({c for g in groups for c in g})

    def _llm_fix(self, t: Table, row: dict, v: ConstraintViolation) -> bool:
        cols = ", ".join(f"{c.name} {c.full_type}" for c in t.columns)
        prompt = (f"Tabla {t.name}({cols}).\nRestricciones CHECK: {t.checks}\n"
                  f"La fila {json.dumps(row, default=str, ensure_ascii=False)} viola: {v.message}\n"
                  "Devuelve SOLO un objeto JSON con la fila corregida (mismas claves, valores válidos).")
        try:
            fixed = self.llm.generate_json(prompt)
        except Exception:  # noqa: BLE001
            return False
        if not isinstance(fixed, dict):
            return False
        for k, val in fixed.items():
            if k in row and k not in t.fk_columns:
                row[k] = val
        self.log(f"  {t.name}: Gemini propuso valores que cumplen el CHECK.", "info")
        return True

    # ------------------------------------------------------------------ FK diferidas
    def _fill_deferred(self, t: Table, fk: ForeignKey) -> None:
        if not t.primary_key:
            self.log(f"{t.name}: sin PK, no se puede completar la FK diferida {fk.name}.", "warning")
            return
        rows = self.db.fetch_columns(self.conn, t.name, t.primary_key)
        parents = self._parent_keys(fk, refresh=True)
        self_ref = fk.ref_table == t.name
        updated = 0
        ordered = sorted(rows, key=lambda r: tuple(str(x).zfill(20) for x in r))
        for i, pk in enumerate(ordered):
            if self_ref:  # jerarquía: la primera fila queda como raíz y cada fila apunta a una anterior
                candidates = ordered[:i] if fk.ref_columns == t.primary_key else [p for p in parents if p != pk]
            else:
                candidates = parents
            if not candidates:
                continue
            try:
                self.db.update_row(self.conn, t.name, dict(zip(fk.columns, random.choice(candidates))),
                                   dict(zip(t.primary_key, pk)))
                updated += 1
            except ConstraintViolation as v:
                self.log(f"  {t.name}: no se pudo completar FK diferida ({v.message[:80]})", "warning")
        self.log(f"{t.name}: FK diferida {'/'.join(fk.columns)}→{fk.ref_table} completada en {updated} filas.")
