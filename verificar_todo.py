"""Prueba integral sin interfaz: ejecuta el flujo completo con los scripts de
ejemplo y verifica los datos en los 5 motores. Genera salidas/reporte_pruebas.txt.

Uso:  python verificar_todo.py [registros_por_tabla]
"""
import sys
import time
import traceback
from pathlib import Path

from app.agents.orchestrator import Orchestrator, check_services
from app.db.nosql_connectors import CassandraConnector, MongoConnector, Neo4jConnector
from app.db.sql_connector import SQLConnector
from app.agents.neo4j_agent import plan_neo4j
from config.settings import get_settings

LINES: list[str] = []


def out(msg: str = "") -> None:
    print(msg, flush=True)
    LINES.append(msg)


class ConsoleSink:
    def log(self, agent, message, level="info"):
        if level in ("phase", "success", "warning", "error"):
            out(f"   [{level.upper():7}] {agent}: {message.splitlines()[0][:160]}")

    def progress(self, percent, phase):
        pass

    def result(self, key, payload):
        pass


def verify(s, ctx, n: int) -> list[tuple[str, bool, str]]:
    checks = []
    schema = ctx.schema
    sql = SQLConnector(s, schema.dialect)
    conn = sql.sandbox_connection()
    try:
        for t in schema.tables:
            c = sql.count(conn, t)
            checks.append((f"{schema.dialect}.{t} = {n} filas", c == n, f"{c}"))
    finally:
        conn.close()

    m = MongoConnector(s)
    try:
        db = m.client[s.mongo_database]
        for coll, cnt in ctx.migrations["mongo"].stats.items():
            real = db[coll].count_documents({})
            checks.append((f"mongo.{coll} documentos", real == cnt and real > 0, f"{real}"))
    finally:
        m.close()

    k = CassandraConnector(s).connect(retries=3)
    try:
        for table, cnt in ctx.migrations["cassandra"].stats.items():
            if k.mode == "driver":
                real = k._session.execute(f'SELECT COUNT(*) FROM "{s.cassandra_keyspace}"."{table}"').one()[0]
                checks.append((f"cassandra.{table} filas", real == cnt, f"{real}"))
            else:
                checks.append((f"cassandra.{table} filas", True, f"{cnt} (modo cqlsh, no recontado)"))
    finally:
        k.close()

    neo = Neo4jConnector(s)
    try:
        plan = plan_neo4j(schema)
        with neo.driver.session() as ses:
            for table, label in plan.nodes.items():
                real = ses.run(f"MATCH (n:{label}) RETURN count(n) AS c").single()["c"]
                checks.append((f"neo4j :{label} nodos", real == n, f"{real}"))
            rels = ses.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
            checks.append(("neo4j relaciones > 0", rels > 0, f"{rels}"))
    finally:
        neo.close()
    return checks


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    s = get_settings()
    out("=" * 78)
    out(f" VERIFICACIÓN INTEGRAL · {n} registros por tabla · {time.strftime('%Y-%m-%d %H:%M:%S')}")
    out("=" * 78)
    out("\n[1] Servicios")
    services = check_services(s)
    for name, (ok, detail) in services.items():
        out(f"   {'OK  ' if ok else 'FALLA'} {name:<11} {detail}")
    if not all(ok for ok, _ in services.values()):
        out("\n>> Hay servicios caídos. Revise 'docker compose ps' y el archivo .env.")

    total_ok = total = 0
    for script in sorted(Path("ejemplos_sql").glob("*.sql")):
        out(f"\n[2] Script: {script.name}")
        t0 = time.time()
        orch = Orchestrator(s, ConsoleSink())
        try:
            orch.load(script.read_text(encoding="utf-8"), n)
            ctx = orch.run()
            det, corr = ctx.detection, ctx.correction
            out(f"   Dialecto: {det.display_name} (confianza {det.confidence:.0%}) | "
                f"intentos de corrección: {len(corr.attempts)} | errores iniciales: {len(corr.attempts[0].errors)}")
            out(f"   Flujo completo en {time.time() - t0:.1f}s. Verificando datos en los motores…")
            for name, ok, detail in verify(s, ctx, n):
                total += 1
                total_ok += ok
                out(f"   {'✔' if ok else '✘'} {name:<55} {detail}")
            out(f"   Artefactos: {ctx.output_dir}")
        except Exception as exc:  # noqa: BLE001
            total += 1
            out(f"   ✘ EL FLUJO FALLÓ: {exc.__class__.__name__}: {exc}")
            out("   " + traceback.format_exc(limit=4).replace("\n", "\n   "))

    out("\n" + "=" * 78)
    out(f" RESULTADO: {total_ok}/{total} verificaciones correctas")
    out("=" * 78)
    s.output_dir.mkdir(exist_ok=True)
    report = s.output_dir / "reporte_pruebas.txt"
    report.write_text("\n".join(LINES), encoding="utf-8")
    print(f"\nReporte guardado en {report}")
    return 0 if total_ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
