"""Fase 5 — Agente de migración columnar (Apache Cassandra).

Diseño query-driven, sin JOIN ni FK:
  * Tabla base por entidad: consulta "obtener <entidad> por su PK".
  * Por cada FK hijo→padre: tabla desnormalizada <hijo>_by_<padre> con
    partición = FK (todos los hijos de un padre en la misma partición) y
    clustering = PK del hijo; incluye columnas descriptivas del padre.
  * Tablas puente N:M: dos tablas de consulta, una por cada dirección."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.agents.base import BaseAgent, MigrationResult, llm_review
from app.db.nosql_connectors import CassandraConnector
from app.db.sql_connector import SQLConnector
from app.models.schema import SchemaInfo, Table
from app.utils.converters import sql_to_cql_type, to_cql_literal

MAX_PARENT_COLS = 3


@dataclass
class CqlTable:
    name: str
    source: str
    columns: list[tuple[str, str, str]]          # (nombre_cql, tipo_cql, expresión origen "tabla.columna")
    partition: list[str]
    clustering: list[str]
    query: str
    join: tuple | None = None                     # (tabla_padre, columnas_fk, columnas_ref) para desnormalizar

    def ddl(self, ks: str) -> str:
        cols = ",\n  ".join(f'"{n}" {t}' for n, t, _ in self.columns)
        pk = "(" + ", ".join(f'"{p}"' for p in self.partition) + ")"
        if self.clustering:
            pk += ", " + ", ".join(f'"{c}"' for c in self.clustering)
        order = ""
        if self.clustering:
            order = " WITH CLUSTERING ORDER BY (" + ", ".join(f'"{c}" ASC' for c in self.clustering) + ")"
        return f'CREATE TABLE IF NOT EXISTS "{ks}"."{self.name}" (\n  {cols},\n  PRIMARY KEY ({pk})\n){order}'


@dataclass
class CassandraPlan:
    tables: list[CqlTable] = field(default_factory=list)
    justification: list[str] = field(default_factory=list)


def _descriptive(t: Table) -> list[str]:
    cols = [c.name for c in t.attribute_columns if sql_to_cql_type(c.data_type) == "text"]
    return cols[:MAX_PARENT_COLS]


def _unique_name(base: str, used: set[str]) -> str:
    name = base.lower()[:48]
    i = 2
    while name in used:
        name = f"{base.lower()[:45]}_{i}"
        i += 1
    used.add(name)
    return name


def plan_cassandra(schema: SchemaInfo) -> CassandraPlan:
    plan, used = CassandraPlan(), set()
    for name, t in schema.tables.items():
        types = {c.name: sql_to_cql_type(c.data_type) for c in t.columns}
        own_cols = [(c.name.lower(), types[c.name], f"{name}.{c.name}") for c in t.columns]
        pk = [p.lower() for p in t.primary_key] or [c.name.lower() for c in t.columns]
        junction = schema.is_junction(name)
        if not junction:
            ct = CqlTable(_unique_name(name, used), name, own_cols, pk[:1] if len(pk) == 1 else pk, [],
                          f"SELECT * FROM {name} WHERE {' AND '.join(pk)} = ?")
            plan.tables.append(ct)
            plan.justification.append(
                f"Tabla '{ct.name}' — consulta: buscar {name} por su identificador. Clave de partición "
                f"({', '.join(ct.partition)}): distribución uniforme por PK, acceso O(1).")
        for fk in t.foreign_keys:
            if fk.ref_table not in schema.tables or (fk.ref_table == name and not t.primary_key):
                continue
            part = [c.lower() for c in fk.columns]
            clustering = [p for p in pk if p not in part] or [c.name.lower() for c in t.columns if c.name.lower() not in part][:1]
            # En N:M se desnormaliza el OTRO extremo (p.ej. cursos de un estudiante → datos del curso)
            other = next((f for f in t.foreign_keys if f is not fk), None) if junction else None
            join_fk = other or fk
            parent = schema.tables[join_fk.ref_table]
            pcols = _descriptive(parent)
            extra = [(f"{join_fk.ref_table}_{c}".lower(), "text", f"{join_fk.ref_table}.{c}") for c in pcols
                     if f"{join_fk.ref_table}_{c}".lower() not in {x[0] for x in own_cols}]
            if junction:
                tname = f"{join_fk.ref_table}_by_{fk.ref_table}"
            else:
                tname = f"{name}_by_{fk.ref_table}" if fk.ref_table != name else f"{name}_by_{part[0]}"
            ct = CqlTable(_unique_name(tname, used), name, own_cols + extra, part, clustering,
                          f"SELECT * FROM {tname} WHERE {' AND '.join(part)} = ?",
                          (join_fk.ref_table, join_fk.columns, join_fk.ref_columns))
            plan.tables.append(ct)
            what = (f"listar los {join_fk.ref_table} asociados a un registro de {fk.ref_table} (N:M vía {name})"
                    if junction else f"listar los {name} de un registro de {fk.ref_table} (1:N)")
            plan.justification.append(
                f"Tabla '{ct.name}' — consulta: {what}. Partición "
                f"({', '.join(part)}) agrupa todos los hijos del mismo padre en un nodo; clustering "
                f"({', '.join(clustering)}) ordena y hace única la fila"
                + (f"; se desnormalizan {', '.join(pcols)} de {join_fk.ref_table} para evitar JOIN." if extra else "."))
    plan.justification.append("Sin JOIN ni llaves foráneas: la integridad se garantiza en la escritura (desnormalización "
                              "controlada) y cada tabla responde exactamente una consulta.")
    return plan


class CassandraAgent(BaseAgent):
    name = "Agente Cassandra"

    def run(self, schema: SchemaInfo, out_dir: Path | None = None) -> MigrationResult:
        ks = self.s.cassandra_keyspace
        plan = plan_cassandra(schema)
        for j in plan.justification:
            self.log(j)
        sql = SQLConnector(self.s, schema.dialect)
        data = {name: sql.fetch_all(name) for name in schema.tables}

        stmts = [f'DROP KEYSPACE IF EXISTS "{ks}"',
                 f"CREATE KEYSPACE \"{ks}\" WITH replication = {{'class': 'SimpleStrategy', 'replication_factor': 1}}"]
        stats: dict[str, int] = {}
        for ct in plan.tables:
            stmts.append(ct.ddl(ks))
            parent_idx = {}
            if ct.join:
                ptable, fcols, rcols = ct.join
                parent_idx = {tuple(r[c] for c in rcols): r for r in data[ptable]}
            count = 0
            seen = set()
            for row in data[ct.source]:
                values = {}
                parent = parent_idx.get(tuple(row[c] for c in ct.join[1])) if ct.join else None
                for cname, ctype, src in ct.columns:
                    tbl, col = src.split(".", 1)
                    v = row.get(col) if tbl == ct.source else (parent or {}).get(col)
                    values[cname] = to_cql_literal(v, ctype)
                key = tuple(values[k] for k in ct.partition + ct.clustering)
                if "null" in key or key in seen:
                    continue
                seen.add(key)
                cols = ", ".join(f'"{c}"' for c in values)
                stmts.append(f'INSERT INTO "{ks}"."{ct.name}" ({cols}) VALUES ({", ".join(values.values())})')
                count += 1
            stats[ct.name] = count

        path = None
        if out_dir:
            path = Path(out_dir) / "cassandra_modelo.cql"
            path.write_text(";\n".join(stmts) + ";\n", encoding="utf-8")

        conn = CassandraConnector(self.s)
        try:
            conn.connect()
            self.log(f"Conectado a Cassandra (modo {conn.mode}). Ejecutando {len(stmts)} sentencias CQL…")
            conn.execute_all(stmts)
        finally:
            conn.close()
        for name, n in stats.items():
            self.log(f"Tabla CQL '{name}': {n} filas cargadas.", "success")
        preview = ";\n\n".join(ct.ddl(ks) for ct in plan.tables) + ";"
        return MigrationResult("Cassandra", plan.justification, preview, stats, str(path) if path else None,
                               llm_review(self.llm, "Apache Cassandra", plan.justification))
