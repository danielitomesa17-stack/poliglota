"""Controlador: puente entre la vista (PyQt6) y el orquestador. Ejecuta los
agentes en un QThread para que la interfaz nunca se congele."""
from __future__ import annotations

import traceback

from PyQt6.QtCore import QThread, pyqtSignal

from app.agents.orchestrator import Orchestrator, check_services
from config.settings import Settings


class QtSink:
    """Adaptador EventSink → señales Qt (thread-safe por colas de eventos)."""

    def __init__(self, worker: "PipelineWorker"):
        self.w = worker

    def log(self, agent, message, level="info"):
        self.w.log.emit(agent, message, level)

    def progress(self, percent, phase):
        self.w.progress.emit(percent, phase)

    def result(self, key, payload):
        self.w.result.emit(key, payload)


class PipelineWorker(QThread):
    log = pyqtSignal(str, str, str)
    progress = pyqtSignal(int, str)
    result = pyqtSignal(str, object)
    finished_ok = pyqtSignal(bool, str)

    def __init__(self, controller: "PipelineController", phases: list[str] | None):
        super().__init__()
        self.controller = controller
        self.phases = phases
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        orch = self.controller.orchestrator
        orch.sink = QtSink(self)
        orch.cancelled = lambda: self._cancel
        try:
            orch.run(self.phases)
            self.finished_ok.emit(True, "Flujo completado correctamente.")
        except InterruptedError as exc:
            self.finished_ok.emit(False, str(exc))
        except Exception as exc:  # noqa: BLE001
            self.log.emit("Orquestador", traceback.format_exc(limit=3), "debug")
            self.finished_ok.emit(False, f"{exc.__class__.__name__}: {exc}")


class ServicesWorker(QThread):
    done = pyqtSignal(dict)

    def __init__(self, settings: Settings):
        super().__init__()
        self.s = settings

    def run(self):
        self.done.emit(check_services(self.s))


class PipelineController:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.orchestrator: Orchestrator | None = None
        self.worker: PipelineWorker | None = None

    def prepare(self, sql: str, n: int, fresh: bool) -> None:
        if self.orchestrator is None:
            from app.agents.base import NullSink
            self.orchestrator = Orchestrator(self.settings, NullSink())
        if fresh or self.orchestrator.ctx.original_sql != sql or self.orchestrator.ctx.n_records != n:
            keep = self.orchestrator.ctx if not fresh and self.orchestrator.ctx.original_sql == sql else None
            self.orchestrator.load(sql, n)
            if keep is not None:  # solo cambió N: conservar fases 1-2
                for attr in ("dialect", "detection", "correction", "corrected_sql", "schema"):
                    setattr(self.orchestrator.ctx, attr, getattr(keep, attr))

    def start(self, phases: list[str] | None) -> PipelineWorker:
        self.worker = PipelineWorker(self, phases)
        return self.worker
