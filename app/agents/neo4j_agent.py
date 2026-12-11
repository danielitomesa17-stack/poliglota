"""Fase 6 — Agente de migración de grafos (Neo4j).

  * Cada entidad → nodo con etiqueta PascalCase y todas sus columnas como propiedades.
  * Cada FK → relación dirigida (hijo)-[:TIPO]->(padre).
  * Cada tabla puente N:M → relación directa entre los dos extremos, con los
    atributos de la tabla puente como propiedades de la relación."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.base import BaseAgent, MigrationResult, llm_review
from app.db.nosql_connectors import Neo4jConnector
from app.db.sql_connector import SQLConnector
from app.models.schema import ForeignKey, SchemaInfo
from app.utils.converters import json_default, to_neo4j


def _singular(word: str) -> str:
    w = word.lower()
    if len(w) > 4 and w.endswith("es") and w[-3] in "rnldzj":
        return word[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return word[:-1]
    return word


def label_of(table: str) -> str:
    """Etiqueta en PascalCase y singular (convención de Neo4j): profesores → Profesor."""
    return "".join(_singular(p).capitalize() for p in re.split(r"[_\W]+", table) if p)


def rel_type(fk: ForeignKey, child: str) -> str:
    base = re.sub(r"(^id_|_id$|^fk_|_fk$|id$)", "", fk.columns[0].lower()).strip("_") or fk.ref_table
    parent = fk.ref_table.lower()
    if base in (parent, _singular(parent).lower()):
        return "PERTENECE_A_" + re.sub(r"[^A-Z0-9_]", "_", _singular(parent).upper())
    return f"TIENE_{re.sub(r'[^A-Z0-9_]', '_', base.upper())}"


@dataclass
class GraphPlan:
    nodes: dict[str, str] = field(default_factory=dict)                     # tabla -> etiqueta
    rels: list[dict] = field(default_factory=list)
    justification: list[str] = field(default_factory=list)


def plan_neo4j(schema: SchemaInfo) -> GraphPlan:
    plan = GraphPlan()
    for name in schema.tables:
        if not schema.is_junction(name):
            plan.nodes[name] = label_of(name)
            plan.justification.append(f"NODO :{label_of(name)} ← tabla '{name}' (propiedades = columnas; "
                                      f"clave {', '.join(schema.tables[name].primary_key) or '—'}).")
    for name, t in schema.tables.items():
        if schema.is_junction(name):
            a, b = t.foreign_keys
            props = [c.name for c in t.attribute_columns if not c.is_auto]
            rtype = re.sub(r"[^A-Z0-9_]", "_", name.upper())
            plan.rels.append({"kind": "junction", "table": name, "type": rtype, "from": a, "to": b, "props": props})
            plan.justification.append(
                f"RELACIÓN (:{label_of(a.ref_table)})-[:{rtype}]->(:{label_of(b.ref_table)}) ← tabla puente '{name}'"
                + (f" con propiedades {', '.join(props)}" if props else "")
                + ". En un grafo la N:M es una arista directa, no una entidad intermedia.")
            continue
        for fk in t.foreign_keys:
            if fk.ref_table not in plan.nodes:
                continue
            rtype = rel_type(fk, name)
            plan.rels.append({"kind": "fk", "table": name, "type": rtype, "fk": fk})
            plan.justification.append(
                f"RELACIÓN (:{label_of(name)})-[:{rtype}]->(:{label_of(fk.ref_table)}) ← FK "
                f"{name}.{'/'.join(fk.columns)} (dirección hijo→padre, como en el modelo relacional).")
    return plan


def _props(row: dict) -> dict:
    return {k: to_neo4j(v) for k, v in row.items() if v is not None}


class Neo4jAgent(BaseAgent):
    name = "Agente Neo4j"

    def run(self, schema: SchemaInfo, out_dir: Path | None = None) -> MigrationResult:
        plan = plan_neo4j(schema)
        for j in plan.justification:
            self.log(j)
        sql = SQLConnector(self.s, schema.dialect)
        data = {name: sql.fetch_all(name) for name in schema.tables}
        neo = Neo4jConnector(self.s)
        stats: dict[str, int] = {}
        cypher_log: list[str] = []
        try:
            neo.run("MATCH (n) DETACH DELETE n")
            for table, label in plan.nodes.items():
                pk = schema.tables[table].primary_key
                if len(pk) == 1:
                    q = f"CREATE CONSTRAINT {label.lower()}_pk IF NOT EXISTS FOR (n:{label}) REQUIRE n.`{pk[0]}` IS UNIQUE"
                    neo.run(q)
                    cypher_log.append(q)
                q = f"UNWIND $rows AS r CREATE (n:{label}) SET n = r"
                neo.run(q, rows=[_props(r) for r in data[table]])
                cypher_log.append(q)
                stats[f":{label}"] = len(data[table])
                self.log(f"Nodos :{label} creados: {len(data[table])}", "success")

            for rel in plan.rels:
                if rel["kind"] == "fk":
                    fk: ForeignKey = rel["fk"]
                    src_l, dst_l = plan.nodes[rel["table"]], plan.nodes[fk.ref_table]
                    src_keys = schema.tables[rel["table"]].primary_key or [c.name for c in schema.tables[rel["table"]].columns]
                    pairs = [{"a": {k: to_neo4j(r[k]) for k in src_keys},
                              "b": {rc: to_neo4j(r[c]) for c, rc in zip(fk.columns, fk.ref_columns)}, "p": {}}
                             for r in data[rel["table"]] if all(r[c] is not None for c in fk.columns)]
                    a_cond = " AND ".join(f"a.`{k}` = x.a.`{k}`" for k in src_keys)
                    b_cond = " AND ".join(f"b.`{k}` = x.b.`{k}`" for k in fk.ref_columns)
                else:
                    a_fk, b_fk = rel["from"], rel["to"]
                    src_l, dst_l = plan.nodes[a_fk.ref_table], plan.nodes[b_fk.ref_table]
                    pairs = [{"a": {rc: to_neo4j(r[c]) for c, rc in zip(a_fk.columns, a_fk.ref_columns)},
                              "b": {rc: to_neo4j(r[c]) for c, rc in zip(b_fk.columns, b_fk.ref_columns)},
                              "p": _props({k: r[k] for k in rel["props"]})} for r in data[rel["table"]]]
                    a_cond = " AND ".join(f"a.`{k}` = x.a.`{k}`" for k in a_fk.ref_columns)
                    b_cond = " AND ".join(f"b.`{k}` = x.b.`{k}`" for k in b_fk.ref_columns)
                q = (f"UNWIND $pairs AS x MATCH (a:{src_l}) WHERE {a_cond} "
                     f"MATCH (b:{dst_l}) WHERE {b_cond} CREATE (a)-[r:{rel['type']}]->(b) SET r = x.p")
                summary = neo.run(q, pairs=pairs)
                cypher_log.append(q)
                created = summary.counters.relationships_created
                stats[f"[:{rel['type']}]"] = stats.get(f"[:{rel['type']}]", 0) + created
                self.log(f"Relaciones (:{src_l})-[:{rel['type']}]->(:{dst_l}) creadas: {created}", "success")
        finally:
            neo.close()

        path = None
        if out_dir:
            path = Path(out_dir) / "neo4j_cargas.cypher"
            path.write_text(";\n\n".join(cypher_log) + ";\n", encoding="utf-8")
        preview = ("// Modelo de grafo generado\n" + "\n".join(f"(:{l})" for l in plan.nodes.values()) + "\n"
                   + "\n".join(f"(:{plan.nodes[r['table']] if r['kind'] == 'fk' else label_of(r['from'].ref_table)})"
                               f"-[:{r['type']}]->"
                               f"(:{label_of(r['fk'].ref_table) if r['kind'] == 'fk' else label_of(r['to'].ref_table)})"
                               for r in plan.rels)
                   + "\n\n// Consulta sugerida en Neo4j Browser:\nMATCH p=()-[]->() RETURN p LIMIT 150;")
        return MigrationResult("Neo4j", plan.justification, preview, stats, str(path) if path else None,
                               llm_review(self.llm, "Neo4j", plan.justification))
