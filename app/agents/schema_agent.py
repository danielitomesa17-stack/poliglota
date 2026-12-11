"""Fase 2 — Agente de materialización e inspección de relaciones."""
from __future__ import annotations

from app.agents.base import BaseAgent
from app.db.sql_connector import SQLConnector
from app.models.schema import SchemaInfo
from app.utils.sql_utils import split_statements


class SchemaAgent(BaseAgent):
    name = "Agente Inspector"

    def run(self, script: str, dialect: str) -> SchemaInfo:
        db = SQLConnector(self.s, dialect)
        self.log(f"Recreando sandbox '{db.sandbox_name}' y aplicando el DDL corregido…")
        skipped = db.materialize(split_statements(script))
        if skipped:
            self.log(f"Se omitieron {len(skipped)} sentencia(s) no-DDL (INSERT/USE/SET) para garantizar "
                     f"la cantidad exacta de registros sintéticos.", "warning")
        self.log("Consultando information_schema (tables, columns, table_constraints, key_column_usage)…")
        schema = db.inspect_schema()
        if not schema.tables:
            raise RuntimeError("No se creó ninguna tabla en la sandbox.")
        for t in schema.tables.values():
            fks = ", ".join(f"{'/'.join(f.columns)}→{f.ref_table}" for f in t.foreign_keys) or "—"
            self.log(f"  {t.name}: {len(t.columns)} columnas | PK({', '.join(t.primary_key) or '—'}) | FK: {fks}")
        n_fk = sum(len(t.foreign_keys) for t in schema.tables.values())
        self.log(f"Verificadas {len(schema.tables)} tablas y {n_fk} llaves foráneas en el motor real.", "success")
        return schema
