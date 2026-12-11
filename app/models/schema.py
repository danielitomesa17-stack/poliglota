"""Modelo de dominio del esquema relacional descubierto en information_schema."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Column:
    name: str
    data_type: str                 # tipo base (int, varchar, numeric...)
    full_type: str                 # tipo completo (varchar(100), enum('a','b')...)
    nullable: bool
    default: Any = None
    max_length: int | None = None
    num_precision: int | None = None
    num_scale: int | None = None
    is_auto: bool = False          # AUTO_INCREMENT / SERIAL / IDENTITY
    enum_values: list[str] = field(default_factory=list)
    unsigned: bool = False


@dataclass
class ForeignKey:
    name: str
    columns: list[str]
    ref_table: str
    ref_columns: list[str]


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    primary_key: list[str] = field(default_factory=list)
    unique: list[list[str]] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)
    check_names: dict[str, str] = field(default_factory=dict)   # nombre -> cláusula
    row_count: int = 0

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)

    @property
    def fk_columns(self) -> set[str]:
        return {c for fk in self.foreign_keys for c in fk.columns}

    @property
    def attribute_columns(self) -> list[Column]:
        """Columnas que no son PK ni FK."""
        keys = set(self.primary_key) | self.fk_columns
        return [c for c in self.columns if c.name not in keys]


@dataclass
class SchemaInfo:
    dialect: str
    database: str
    tables: dict[str, Table] = field(default_factory=dict)

    # ---------- navegación de relaciones ----------
    def referenced_by(self, table: str) -> list[tuple[Table, ForeignKey]]:
        return [(t, fk) for t in self.tables.values() for fk in t.foreign_keys
                if fk.ref_table == table and t.name != table]

    def is_junction(self, table: str) -> bool:
        """Tabla puente N:M: dos FK hacia tablas distintas, nadie la referencia y
        su PK está formada por las FK o tiene muy pocos atributos propios."""
        t = self.tables[table]
        targets = {fk.ref_table for fk in t.foreign_keys if fk.ref_table != t.name}
        if len(targets) != 2 or len(t.foreign_keys) != 2 or self.referenced_by(table):
            return False
        pk_is_fks = len(t.primary_key) >= 2 and set(t.primary_key) <= t.fk_columns
        few_attrs = len([c for c in t.attribute_columns if not c.is_auto]) <= 3
        return pk_is_fks or few_attrs

    def topological_order(self) -> tuple[list[str], list[tuple[str, ForeignKey]]]:
        """Orden padre→hijo (Kahn). Devuelve también las FK que se difieren:
        auto-referencias y FK que rompen ciclos (se llenan con UPDATE al final)."""
        deferred: list[tuple[str, ForeignKey]] = []
        deps: dict[str, set[str]] = {n: set() for n in self.tables}
        for t in self.tables.values():
            for fk in t.foreign_keys:
                if fk.ref_table == t.name:
                    deferred.append((t.name, fk))
                elif fk.ref_table in self.tables:
                    deps[t.name].add(fk.ref_table)
        order: list[str] = []
        pending = {k: set(v) for k, v in deps.items()}
        while pending:
            ready = sorted(n for n, d in pending.items() if not d)
            if not ready:  # ciclo: romperlo por una FK anulable
                breaker = None
                for name in sorted(pending):
                    for fk in self.tables[name].foreign_keys:
                        cols = [self.tables[name].column(c) for c in fk.columns]
                        if fk.ref_table in pending and all(c and c.nullable for c in cols):
                            breaker = (name, fk)
                            break
                    if breaker:
                        break
                if breaker is None:  # ciclo sin FK anulable: se fuerza
                    name = sorted(pending)[0]
                    fk = next(f for f in self.tables[name].foreign_keys if f.ref_table in pending)
                    breaker = (name, fk)
                deferred.append(breaker)
                pending[breaker[0]].discard(breaker[1].ref_table)
                continue
            for n in ready:
                order.append(n)
                del pending[n]
            for d in pending.values():
                d.difference_update(ready)
        return order, deferred

    def to_dict(self) -> dict:
        return {
            "dialect": self.dialect, "database": self.database,
            "tables": {n: {
                "rows": t.row_count, "primary_key": t.primary_key, "unique": t.unique,
                "checks": t.checks,
                "columns": [{"name": c.name, "type": c.full_type, "nullable": c.nullable,
                             "auto": c.is_auto} for c in t.columns],
                "foreign_keys": [{"name": f.name, "columns": f.columns, "ref_table": f.ref_table,
                                  "ref_columns": f.ref_columns} for f in t.foreign_keys],
            } for n, t in self.tables.items()},
        }
