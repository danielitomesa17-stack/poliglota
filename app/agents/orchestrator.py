"""Orquestador del flujo multi-agente (6 fases en secuencia)."""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from typing import Callable

from app.agents.base import EventSink, PipelineContext
from app.agents.cassandra_agent import CassandraAgent
from app.agents.corrector_agent import CorrectorAgent
from app.agents.dialect_agent import DialectAgent
from app.agents.llm_client import GeminiClient, LLMUnavailable
from app.agents.mongo_agent import MongoAgent
from app.agents.neo4j_agent import Neo4jAgent
from app.agents.populator_agent import PopulatorAgent
from app.agents.schema_agent import SchemaAgent
from config.settings import Settings

PHASES = [
    ("detect", "1. Detección y corrección SQL"),
    ("schema", "2. Materialización e inspección"),
    ("populate", "3. Poblado sintético"),
    ("mongo", "4. Migración MongoDB"),
    ("cassandra", "5. Migración Cassandra"),
    ("neo4j", "6. Migración Neo4j"),
]
PHASE_KEYS = [k for k, _ in PHASES]


class Orchestrator:
    def __init__(self, settings: Settings, sink: EventSink, cancelled: Callable[[], bool] = lambda: False):
        self.s = settings
        self.sink = sink
        self.cancelled = cancelled
        self.ctx = PipelineContext()
        try:
            self.llm = GeminiClient(settings.gemini_api_key, settings.gemini_model)
        except LLMUnavailable as exc:
            self.llm = None
            sink.log("Orquestador", f"{exc} La corrección automática no estará disponible.", "warning")

    def _agent(self, cls):
        return cls(self.s, self.sink, self.llm, self.cancelled)

    def load(self, sql: str, n_records: int) -> None:
        self.ctx = PipelineContext(original_sql=sql, n_records=n_records)
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.ctx.output_dir = Path(self.s.output_dir) / stamp
        self.ctx.output_dir.mkdir(parents=True, exist_ok=True)

    def run(self, phases: list[str] | None = None) -> PipelineContext:
        phases = phases or PHASE_KEYS
        total = len(phases)
        for i, key in enumerate(phases):
            label = dict(PHASES)[key]
            self.sink.progress(int(i / total * 100), label)
            self.sink.log("Orquestador", f"━━━ {label} ━━━", "phase")
            t0 = time.perf_counter()
            getattr(self, f"_phase_{key}")()
            self.sink.log("Orquestador", f"{label} completada en {time.perf_counter() - t0:.1f}s", "success")
        self.sink.progress(100, "Flujo completado")
        return self.ctx

    # ------------------------------------------------------------------ fases
    def _require(self, attr: str, phase: str):
        if getattr(self.ctx, attr) is None:
            raise RuntimeError(f"Primero ejecute la fase '{phase}'.")

    def _phase_detect(self):
        if not self.ctx.original_sql.strip():
            raise RuntimeError("Cargue un script SQL antes de ejecutar el flujo.")
        det = self._agent(DialectAgent).run(self.ctx.original_sql)
        self.ctx.detection, self.ctx.dialect = det, det.dialect
        self.sink.result("dialect", det)
        corr = self._agent(CorrectorAgent).run(self.ctx.original_sql, det.dialect)
        self.ctx.correction, self.ctx.corrected_sql = corr, corr.corrected
        (self.ctx.output_dir / f"script_corregido_{det.dialect}.sql").write_text(corr.corrected, encoding="utf-8")
        self.sink.result("correction", corr)

    def _phase_schema(self):
        self._require("corrected_sql", "Detección y corrección")
        schema = self._agent(SchemaAgent).run(self.ctx.corrected_sql, self.ctx.dialect)
        self.ctx.schema = schema
        self.sink.result("schema", schema)

    def _phase_populate(self):
        self._require("schema", "Materialización e inspección")
        rep = self._agent(PopulatorAgent).run(self.ctx.schema, self.ctx.n_records)
        self.ctx.population = rep
        (self.ctx.output_dir / "esquema_inspeccionado.json").write_text(
            json.dumps(self.ctx.schema.to_dict(), indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        self.sink.result("schema", self.ctx.schema)
        self.sink.result("population", rep)

    def _migrate(self, key: str, cls):
        self._require("population", "Poblado sintético")
        res = self._agent(cls).run(self.ctx.schema, self.ctx.output_dir)
        self.ctx.migrations[key] = res
        self.sink.result(key, res)

    def _phase_mongo(self):
        self._migrate("mongo", MongoAgent)

    def _phase_cassandra(self):
        self._migrate("cassandra", CassandraAgent)

    def _phase_neo4j(self):
        self._migrate("neo4j", Neo4jAgent)


def check_services(settings: Settings) -> dict[str, tuple[bool, str]]:
    """Verifica la conectividad con los cinco motores."""
    from app.db.nosql_connectors import CassandraConnector, MongoConnector, Neo4jConnector
    from app.db.sql_connector import SQLConnector
    checks = {
        "MySQL": lambda: SQLConnector(settings, "mysql").ping(),
        "PostgreSQL": lambda: SQLConnector(settings, "postgres").ping(),
        "MongoDB": lambda: MongoConnector(settings).ping(),
        "Cassandra": lambda: CassandraConnector(settings).ping(),
        "Neo4j": lambda: Neo4jConnector(settings).ping(),
        "Gemini": lambda: "configurada" if settings.gemini_api_key else (_ for _ in ()).throw(RuntimeError("sin API key")),
    }
    out = {}
    for name, fn in checks.items():
        try:
            out[name] = (True, str(fn()))
        except Exception as exc:  # noqa: BLE001
            out[name] = (False, str(exc).splitlines()[0][:120] if str(exc) else exc.__class__.__name__)
    return out
