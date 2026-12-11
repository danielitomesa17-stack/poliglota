"""Fase 4 — Agente de migración documental (MongoDB).

Reglas de modelado:
  * Tabla hoja (nadie la referencia) con FK NOT NULL hacia su padre → relación
    1:N fuerte (composición): se EMBEBE como arreglo de subdocumentos.
  * Tabla puente N:M → se REFERENCIA: arreglo de ids (con atributos de la relación).
  * Tablas referenciadas por otras o con FK opcionales → colección propia;
    las FK restantes se conservan como referencias por identificador."""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.base import BaseAgent, MigrationResult, llm_review
from app.db.nosql_connectors import MongoConnector
from app.db.sql_connector import SQLConnector
from app.models.schema import ForeignKey, SchemaInfo
from app.utils.converters import json_default, to_mongo


@dataclass
class MongoPlan:
    collections: list[str] = field(default_factory=list)
    embedded: dict[str, tuple[str, ForeignKey]] = field(default_factory=dict)   # hijo -> (padre, fk)
    many_to_many: dict[str, tuple[str, ForeignKey, str, ForeignKey]] = field(default_factory=dict)
    references: list[tuple[str, str, str]] = field(default_factory=list)        # (coleccion, campo, destino)
    justification: list[str] = field(default_factory=list)


def plan_mongo(schema: SchemaInfo) -> MongoPlan:
    plan = MongoPlan()
    for name, t in schema.tables.items():
        if schema.is_junction(name):
            a_fk, b_fk = t.foreign_keys
            plan.many_to_many[name] = (a_fk.ref_table, a_fk, b_fk.ref_table, b_fk)
            extra = [c.name for c in t.attribute_columns if not c.is_auto]
            plan.justification.append(
                f"REFERENCIA N:M — '{name}' es tabla puente entre '{a_fk.ref_table}' y '{b_fk.ref_table}': se "
                f"modela como arreglo '{b_fk.ref_table}_refs' de ids dentro de '{a_fk.ref_table}'"
                + (f" con atributos de la relación ({', '.join(extra)})." if extra else ".")
                + " Embeber duplicaría entidades independientes y crecería sin límite.")
            continue
        strong = [fk for fk in t.foreign_keys if fk.ref_table != name and fk.ref_table in schema.tables
                  and not schema.is_junction(fk.ref_table)
                  and all(t.column(c) and not t.column(c).nullable for c in fk.columns)]
        if strong and not schema.referenced_by(name):
            owner = strong[0]
            plan.embedded[name] = (owner.ref_table, owner)
            plan.justification.append(
                f"EMBEBIDO 1:N — '{name}' depende de '{owner.ref_table}' (FK {'/'.join(owner.columns)} NOT NULL) y "
                f"ninguna otra tabla la referencia: se guarda como arreglo '{name}' dentro de cada documento de "
                f"'{owner.ref_table}', así una sola lectura trae la entidad completa (patrón composición).")
            for fk in t.foreign_keys:
                if fk is not owner:
                    plan.references.append((f"{owner.ref_table}.{name}", "/".join(fk.columns), fk.ref_table))
            continue
        plan.collections.append(name)
        reason = ("es referenciada por " + ", ".join(sorted({x.name for x, _ in schema.referenced_by(name)}))
                  if schema.referenced_by(name) else "es una entidad independiente / con FK opcionales")
        plan.justification.append(f"COLECCIÓN PROPIA — '{name}' {reason}; se mantiene como colección raíz con _id = PK.")
        for fk in t.foreign_keys:
            plan.references.append((name, "/".join(fk.columns), fk.ref_table))
    for coll, fld, target in plan.references:
        plan.justification.append(f"REFERENCIA — '{coll}.{fld}' guarda el id de '{target}' (relación con entidad independiente; se indexa).")
    return plan


class MongoAgent(BaseAgent):
    name = "Agente MongoDB"

    def run(self, schema: SchemaInfo, out_dir: Path | None = None) -> MigrationResult:
        plan = plan_mongo(schema)
        for j in plan.justification:
            self.log(j)
        sql = SQLConnector(self.s, schema.dialect)
        data = {name: sql.fetch_all(name) for name in schema.tables}

        def pk_of(table: str, row: dict):
            pk = schema.tables[table].primary_key
            if len(pk) == 1:
                return row[pk[0]]
            return {k: row[k] for k in pk} if pk else None

        def clean(row: dict, drop: set[str] = frozenset()) -> dict:
            return {k: to_mongo(v) for k, v in row.items() if k not in drop}

        docs: dict[str, list[dict]] = {}
        for coll in plan.collections:
            t = schema.tables[coll]
            out = []
            for r in data[coll]:
                d = clean(r, set(t.primary_key) if len(t.primary_key) == 1 else set())
                key = pk_of(coll, r)
                if key is not None:
                    d = {"_id": to_mongo(key) if not isinstance(key, dict) else {k: to_mongo(v) for k, v in key.items()}, **d}
                out.append(d)
            docs[coll] = out

        index = {coll: {json.dumps(pk_of(coll, r), default=json_default): docs[coll][i]
                        for i, r in enumerate(data[coll])} for coll in plan.collections}

        def find_parent(parent: str, fk: ForeignKey, row: dict):
            ref = schema.tables[parent]
            vals = dict(zip(fk.ref_columns, (row[c] for c in fk.columns)))
            if ref.primary_key and set(ref.primary_key) == set(fk.ref_columns):
                key = vals[ref.primary_key[0]] if len(ref.primary_key) == 1 else {k: vals[k] for k in ref.primary_key}
                return index.get(parent, {}).get(json.dumps(key, default=json_default))
            for i, pr in enumerate(data[parent]):
                if all(pr.get(k) == v for k, v in vals.items()):
                    return docs[parent][i]
            return None

        for child, (parent, fk) in plan.embedded.items():
            for r in data[child]:
                target = find_parent(parent, fk, r)
                if target is not None:
                    target.setdefault(child, []).append(clean(r, set(fk.columns)))
        for jt, (a, a_fk, b, b_fk) in plan.many_to_many.items():
            if a not in index:
                continue
            extra = [c.name for c in schema.tables[jt].attribute_columns if not c.is_auto]
            for r in data[jt]:
                target = find_parent(a, a_fk, r)
                if target is None:
                    continue
                b_id = r[b_fk.columns[0]] if len(b_fk.columns) == 1 else {c: r[c] for c in b_fk.columns}
                entry = {f"{b}_id": to_mongo(b_id) if not isinstance(b_id, dict) else b_id,
                         **{c: to_mongo(r[c]) for c in extra}}
                target.setdefault(f"{b}_refs", []).append(entry if extra else entry[f"{b}_id"])

        conn = MongoConnector(self.s)
        try:
            db = conn.reset()
            stats = {}
            for coll, items in docs.items():
                if items:
                    db[coll].insert_many(items)
                for c, fld, _ in plan.references:
                    if c == coll and "/" not in fld:
                        db[coll].create_index(fld)
                stats[coll] = db[coll].count_documents({})
                self.log(f"Colección '{coll}': {stats[coll]} documentos insertados.", "success")
        finally:
            conn.close()

        sample = {c: max(items, key=lambda d: len(json.dumps(d, default=json_default))) for c, items in docs.items() if items}
        preview = json.dumps(sample, default=json_default, indent=2, ensure_ascii=False)
        path = None
        if out_dir:
            path = Path(out_dir) / "mongodb_documentos.json"
            path.write_text(json.dumps(docs, default=json_default, indent=2, ensure_ascii=False), encoding="utf-8")
        return MigrationResult("MongoDB", plan.justification, preview, stats, str(path) if path else None,
                               llm_review(self.llm, "MongoDB", plan.justification))
