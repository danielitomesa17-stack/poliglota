"""Infraestructura común de los agentes: contexto compartido y canal de eventos."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from config.settings import Settings


class EventSink(Protocol):
    def log(self, agent: str, message: str, level: str = "info") -> None: ...
    def progress(self, percent: int, phase: str) -> None: ...
    def result(self, key: str, payload: Any) -> None: ...


class NullSink:
    def log(self, agent, message, level="info"):
        print(f"[{level.upper():7}] {agent}: {message}")

    def progress(self, percent, phase):
        pass

    def result(self, key, payload):
        pass


@dataclass
class PipelineContext:
    original_sql: str = ""
    n_records: int = 10
    dialect: str | None = None
    detection: Any = None
    correction: Any = None
    corrected_sql: str | None = None
    schema: Any = None
    population: Any = None
    migrations: dict[str, Any] = field(default_factory=dict)
    output_dir: Any = None


class BaseAgent:
    name = "Agente"

    def __init__(self, settings: Settings, sink: EventSink, llm=None,
                 cancelled: Callable[[], bool] = lambda: False):
        self.s = settings
        self.sink = sink
        self.llm = llm
        self.cancelled = cancelled

    def log(self, msg: str, level: str = "info") -> None:
        self.sink.log(self.name, msg, level)

    def check_cancel(self) -> None:
        if self.cancelled():
            raise InterruptedError("Ejecución cancelada por el usuario")


@dataclass
class MigrationResult:
    engine: str
    justification: list[str]
    preview: str
    stats: dict[str, int]
    artifact_path: str | None = None
    llm_review: str | None = None


def llm_review(llm, engine: str, decisions: list[str]) -> str | None:
    """Pide a Gemini una revisión crítica breve del modelado (opcional)."""
    if llm is None:
        return None
    prompt = (f"Eres arquitecto de datos experto en {engine}. Revisa en máximo 5 viñetas, en español, "
              f"el siguiente diseño de migración desde un modelo relacional. Valida si es correcto, "
              f"señala riesgos y una mejora concreta. No repitas el diseño.\n\n" + "\n".join(decisions))
    try:
        return llm.generate(prompt, temperature=0.3)
    except Exception:  # noqa: BLE001
        return None
