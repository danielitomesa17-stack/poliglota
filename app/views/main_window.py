"""Vista principal (PyQt6)."""
from __future__ import annotations

import datetime as dt
import difflib
import html
import os
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
                             QHeaderView, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSpinBox,
                             QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QTextEdit,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from app.agents.orchestrator import PHASES
from app.controllers.pipeline_controller import PipelineController, ServicesWorker
from app.views.widgets import STYLE, code_editor
from config.settings import Settings

AGENT_COLORS = {"Orquestador": "#0f172a", "Agente Detector": "#2563eb", "Agente Corrector": "#7c3aed",
                "Agente Inspector": "#0891b2", "Agente Poblador": "#ca8a04", "Agente MongoDB": "#16a34a",
                "Agente Cassandra": "#1d4ed8", "Agente Neo4j": "#0d9488"}
LEVEL_COLORS = {"info": "#334155", "success": "#15803d", "warning": "#b45309", "error": "#b91c1c",
                "phase": "#1e3a8a", "debug": "#64748b"}


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.s = settings
        self.controller = PipelineController(settings)
        self.worker = None
        self.svc_worker = None
        self.setWindowTitle("Poliglota — Persistencia políglota con agentes de IA")
        self.resize(1440, 900)
        self.setStyleSheet(STYLE)
        root = QWidget(objectName="root")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.addWidget(self._header())
        split = QSplitter(Qt.Orientation.Horizontal)
        left = QScrollArea()
        left.setWidgetResizable(True)
        left.setFrameShape(QFrame.Shape.NoFrame)
        left.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left.setMinimumWidth(420)
        left.setWidget(self._left_panel())
        split.addWidget(left)
        split.addWidget(self._right_panel())
        split.setSizes([480, 960])
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("Listo. Cargue un script .sql para comenzar.")
        self._set_running(False)

    # ================================================================== layout
    def _header(self) -> QFrame:
        f = QFrame(objectName="header")
        h = QHBoxLayout(f)
        h.setContentsMargins(16, 10, 16, 10)
        v = QVBoxLayout()
        v.addWidget(QLabel("Poliglota · Migración SQL → NoSQL con agentes de IA", objectName="title"))
        v.addWidget(QLabel("MySQL / PostgreSQL  →  MongoDB · Cassandra · Neo4j   |   Bases de Datos II", objectName="subtitle"))
        h.addLayout(v, 1)
        self.chips = {}
        for name in ("MySQL", "PostgreSQL", "MongoDB", "Cassandra", "Neo4j", "Gemini"):
            lbl = QLabel(f"● {name}")
            lbl.setProperty("class", "chip")
            lbl.setStyleSheet("background:#475569;border-radius:9px;padding:3px 10px;color:white;font-weight:600;")
            self.chips[name] = lbl
            h.addWidget(lbl)
        self.btn_services = QPushButton("Verificar servicios")
        self.btn_services.clicked.connect(self.check_services)
        h.addWidget(self.btn_services)
        return f

    def _left_panel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 6, 0)

        g1 = QGroupBox("1 · Script SQL de entrada")
        l1 = QVBoxLayout(g1)
        row = QHBoxLayout()
        btn = QPushButton("📂  Cargar archivo .sql…")
        btn.clicked.connect(self.load_file)
        self.lbl_file = QLabel("Ningún archivo cargado")
        self.lbl_file.setStyleSheet("color:#64748b;font-weight:400;")
        row.addWidget(btn)
        row.addWidget(self.lbl_file, 1)
        l1.addLayout(row)
        self.ed_original = code_editor()
        self.ed_original.setMinimumHeight(260)
        self.ed_original.setPlaceholderText("Previsualización del script original (MySQL o PostgreSQL)…")
        l1.addWidget(self.ed_original)
        v.addWidget(g1, 1)

        g2 = QGroupBox("2 · Volumen de datos sintéticos")
        l2 = QHBoxLayout(g2)
        l2.addWidget(QLabel("Registros por tabla:"))
        self.spin = QSpinBox()
        self.spin.setRange(self.s.min_records, self.s.max_records)
        self.spin.setValue(10)
        self.spin.setFixedWidth(90)
        l2.addWidget(self.spin)
        hint = QLabel(f"(rango permitido {self.s.min_records}–{self.s.max_records})")
        hint.setStyleSheet("color:#64748b;font-weight:400;")
        l2.addWidget(hint, 1)
        v.addWidget(g2)

        g3 = QGroupBox("3 · Ejecución del flujo multi-agente")
        l3 = QVBoxLayout(g3)
        self.btn_run = QPushButton("▶  Ejecutar flujo completo", objectName="primary")
        self.btn_run.setMinimumHeight(42)
        self.btn_run.clicked.connect(lambda: self.run_pipeline(None))
        l3.addWidget(self.btn_run)
        grid = QGridLayout()
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(8)
        self.phase_buttons = []
        for i, (key, label) in enumerate(PHASES):
            b = QPushButton(label)
            b.setToolTip(f"Ejecutar solo la fase: {label}")
            b.setMinimumHeight(34)
            b.clicked.connect(lambda _=False, k=key: self.run_pipeline([k]))
            grid.addWidget(b, i // 2, i % 2)
            self.phase_buttons.append(b)
        l3.addLayout(grid)
        self.btn_cancel = QPushButton("■  Cancelar", objectName="danger")
        self.btn_cancel.setMinimumHeight(34)
        self.btn_cancel.clicked.connect(self.cancel)
        l3.addWidget(self.btn_cancel)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        l3.addWidget(self.progress)
        self.lbl_phase = QLabel("En espera")
        self.lbl_phase.setStyleSheet("color:#475569;font-weight:400;")
        l3.addWidget(self.lbl_phase)
        v.addWidget(g3)
        return w

    def _right_panel(self) -> QWidget:
        self.tabs = QTabWidget()
        self.console = QTextEdit(readOnly=True)
        self.console.setStyleSheet("font-family:Consolas,monospace;font-size:9.5pt;")
        self.tabs.addTab(self.console, "🖥  Consola de agentes")
        self.tabs.addTab(self._dialect_tab(), "🔎 Dialecto")
        self.tabs.addTab(self._sql_tab(), "🛠 SQL corregido")
        self.tabs.addTab(self._schema_tab(), "🗂 Esquema y datos")
        self.nosql = {}
        for key, title in (("mongo", "🍃 MongoDB"), ("cassandra", "👁 Cassandra"), ("neo4j", "🕸 Neo4j")):
            self.tabs.addTab(self._nosql_tab(key), title)
        return self.tabs

    def _dialect_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.lbl_dialect = QLabel("—")
        self.lbl_dialect.setStyleSheet("font-size:26pt;font-weight:800;color:#1e3a8a;")
        self.lbl_scores = QLabel("Ejecute la fase 1 para detectar el motor.")
        self.lbl_scores.setWordWrap(True)
        v.addWidget(self.lbl_dialect)
        v.addWidget(self.lbl_scores)
        self.tbl_hits = self._table(["Motor", "Patrón encontrado", "Ocurrencias", "Peso", "Puntos"])
        self.tbl_hits.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        v.addWidget(self.tbl_hits, 1)
        return w

    def _sql_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.lbl_corr = QLabel("Sin corrección aún.")
        self.lbl_corr.setWordWrap(True)
        top.addWidget(self.lbl_corr, 1)
        self.btn_save = QPushButton("💾 Descargar script corregido…")
        self.btn_save.clicked.connect(self.save_corrected)
        self.btn_save.setEnabled(False)
        top.addWidget(self.btn_save)
        v.addLayout(top)
        sp = QSplitter(Qt.Orientation.Vertical)
        h = QSplitter(Qt.Orientation.Horizontal)
        self.ed_cmp_orig, self.ed_cmp_fix = code_editor(True), code_editor(True)
        for title, ed in (("Original", self.ed_cmp_orig), ("Corregido", self.ed_cmp_fix)):
            box = QGroupBox(title)
            QVBoxLayout(box).addWidget(ed)
            h.addWidget(box)
        sp.addWidget(h)
        self.diff_view = QTextBrowser()
        box = QGroupBox("Diferencias y bitácora de intentos")
        QVBoxLayout(box).addWidget(self.diff_view)
        sp.addWidget(box)
        sp.setSizes([500, 300])
        v.addWidget(sp, 1)
        return w

    def _schema_tab(self) -> QWidget:
        w = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Tabla / columna", "Tipo", "Clave", "Nulo", "Detalle"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        w.addWidget(self.tree)
        self.tbl_pop = self._table(["Tabla", "Solicitadas", "Insertadas", "Intentos", "Reparaciones", "Estado"])
        box = QGroupBox("Resultado del poblado sintético (verificado con COUNT(*) en el motor)")
        QVBoxLayout(box).addWidget(self.tbl_pop)
        w.addWidget(box)
        w.setSizes([520, 280])
        return w

    def _nosql_tab(self, key: str) -> QWidget:
        w = QSplitter(Qt.Orientation.Vertical)
        just = QTextBrowser()
        just.setOpenExternalLinks(True)
        just.setHtml("<p style='color:#64748b'>Ejecute la migración para ver la justificación de modelado.</p>")
        box1 = QGroupBox("Justificación de modelado del agente")
        QVBoxLayout(box1).addWidget(just)
        prev = code_editor(True, sql=key == "cassandra")
        box2 = QGroupBox({"mongo": "Documento de muestra por colección",
                          "cassandra": "DDL CQL generado (keyspace, partición, clustering)",
                          "neo4j": "Modelo de nodos y relaciones"}[key])
        QVBoxLayout(box2).addWidget(prev)
        w.addWidget(box1)
        w.addWidget(box2)
        w.setSizes([430, 370])
        self.nosql[key] = (just, prev)
        return w

    @staticmethod
    def _table(headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        return t

    # ================================================================== acciones
    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Seleccionar script SQL", str(Path.cwd() / "ejemplos_sql"),
                                              "Scripts SQL (*.sql);;Todos (*.*)")
        if not path:
            return
        raw = Path(path).read_bytes()
        for enc in ("utf-8-sig", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        self.ed_original.setPlainText(text)
        self.lbl_file.setText(f"{os.path.basename(path)}  ({len(raw):,} bytes)")
        self.statusBar().showMessage(f"Script cargado: {path}")
        self.log("Interfaz", f"Script cargado: {os.path.basename(path)}", "info")

    def run_pipeline(self, phases):
        sql = self.ed_original.toPlainText()
        if not sql.strip():
            QMessageBox.warning(self, "Falta el script", "Cargue o pegue un script SQL antes de ejecutar.")
            return
        fresh = phases is None or phases == ["detect"]
        self.controller.prepare(sql, self.spin.value(), fresh=fresh)
        if fresh:
            self.console.clear()
        self.worker = self.controller.start(phases)
        self.worker.log.connect(self.log)
        self.worker.progress.connect(self.on_progress)
        self.worker.result.connect(self.on_result)
        self.worker.finished_ok.connect(self.on_finished)
        self._set_running(True)
        self.tabs.setCurrentIndex(0)
        self.worker.start()

    def cancel(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.log("Interfaz", "Cancelación solicitada; se detendrá al terminar el paso actual.", "warning")

    def check_services(self):
        self.btn_services.setEnabled(False)
        self.btn_services.setText("Verificando…")
        self.svc_worker = ServicesWorker(self.s)
        self.svc_worker.done.connect(self.on_services)
        self.svc_worker.start()

    def save_corrected(self):
        ctx = self.controller.orchestrator.ctx if self.controller.orchestrator else None
        if not ctx or not ctx.corrected_sql:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Guardar script corregido",
                                              f"script_corregido_{ctx.dialect}.sql", "SQL (*.sql)")
        if path:
            Path(path).write_text(ctx.corrected_sql, encoding="utf-8")
            self.statusBar().showMessage(f"Guardado en {path}")

    # ================================================================== slots
    def log(self, agent: str, message: str, level: str = "info"):
        ts = dt.datetime.now().strftime("%H:%M:%S")
        color = AGENT_COLORS.get(agent, "#475569")
        msg = html.escape(message).replace("\n", "<br>&nbsp;&nbsp;&nbsp;&nbsp;").replace("  ", "&nbsp;&nbsp;")
        weight = "700" if level in ("phase", "success") else "400"
        self.console.append(
            f"<span style='color:#94a3b8'>{ts}</span> "
            f"<span style='background:{color};color:white;border-radius:4px'>&nbsp;{html.escape(agent)}&nbsp;</span> "
            f"<span style='color:{LEVEL_COLORS.get(level, '#334155')};font-weight:{weight}'>{msg}</span>")

    def on_progress(self, pct: int, phase: str):
        self.progress.setValue(pct)
        self.lbl_phase.setText(phase)
        self.statusBar().showMessage(f"Trabajando: {phase}")

    def on_finished(self, ok: bool, msg: str):
        self._set_running(False)
        self.log("Orquestador", msg, "success" if ok else "error")
        self.statusBar().showMessage(msg)
        if not ok:
            self.lbl_phase.setText("Detenido: revise la consola")
            QMessageBox.critical(self, "El flujo se detuvo", msg)

    def on_services(self, res: dict):
        self.btn_services.setEnabled(True)
        self.btn_services.setText("Verificar servicios")
        for name, (ok, detail) in res.items():
            chip = self.chips[name]
            chip.setStyleSheet(f"background:{'#16a34a' if ok else '#dc2626'};border-radius:9px;"
                               f"padding:3px 10px;color:white;font-weight:600;")
            chip.setToolTip(detail)
            self.log("Interfaz", f"{name}: {'OK' if ok else 'NO DISPONIBLE'} — {detail}", "success" if ok else "error")

    def on_result(self, key: str, payload):
        handler = getattr(self, f"_show_{key}", None)
        if handler:
            handler(payload)

    # ================================================================== render resultados
    def _show_dialect(self, det):
        self.lbl_dialect.setText(f"{det.display_name}")
        txt = (f"Confianza: <b>{det.confidence:.0%}</b> &nbsp;|&nbsp; Puntaje MySQL: <b>{det.scores['mysql']}</b>"
               f" &nbsp;|&nbsp; Puntaje PostgreSQL: <b>{det.scores['postgres']}</b>")
        if det.tie_break:
            txt += f"<br><span style='color:#b45309'>{html.escape(det.tie_break)}</span>"
        self.lbl_scores.setText(txt)
        self.tbl_hits.setRowCount(0)
        for h in det.hits:
            r = self.tbl_hits.rowCount()
            self.tbl_hits.insertRow(r)
            for c, val in enumerate(["MySQL" if h.engine == "mysql" else "PostgreSQL", h.label, h.count, h.weight, h.points]):
                self.tbl_hits.setItem(r, c, QTableWidgetItem(str(val)))

    def _show_correction(self, corr):
        self.ed_cmp_orig.setPlainText(corr.original)
        self.ed_cmp_fix.setPlainText(corr.corrected)
        self.btn_save.setEnabled(True)
        n_err = len(corr.attempts[0].errors) if corr.attempts else 0
        self.lbl_corr.setText(
            f"<b>{'✅ Script válido' if corr.valid else '❌ Script inválido'}</b> — {len(corr.attempts)} intento(s) de "
            f"validación; {n_err} error(es) en el script original; "
            f"{'modificado por Gemini' if corr.was_modified else 'no requirió cambios'}.")
        parts = []
        for a in corr.attempts:
            state = "sin errores" if not a.errors else f"{len(a.errors)} error(es)"
            parts.append(f"<p><b>Intento {a.number}</b>: {state}</p>")
            if a.errors:
                parts.append("<ul>" + "".join(f"<li><code>{html.escape(e.splitlines()[0])}</code></li>" for e in a.errors[:15]) + "</ul>")
        diff = difflib.unified_diff(corr.original.splitlines(), corr.corrected.splitlines(), "original", "corregido", lineterm="")
        lines = []
        for d in diff:
            color = "#15803d" if d.startswith("+") else "#b91c1c" if d.startswith("-") else "#64748b"
            bg = "#f0fdf4" if d.startswith("+") else "#fef2f2" if d.startswith("-") else "transparent"
            lines.append(f"<div style='color:{color};background:{bg};font-family:Consolas,monospace'>{html.escape(d) or '&nbsp;'}</div>")
        self.diff_view.setHtml("".join(parts) + "<h4>Diff unificado</h4>" + ("".join(lines) or "<i>Sin diferencias</i>"))

    def _show_schema(self, schema):
        self.tree.clear()
        for t in schema.tables.values():
            item = QTreeWidgetItem([f"{t.name}", "", f"PK({', '.join(t.primary_key)})" if t.primary_key else "",
                                    "", f"{t.row_count} filas"])
            f = item.font(0)
            f.setBold(True)
            item.setFont(0, f)
            fkmap = {c: fk for fk in t.foreign_keys for c in fk.columns}
            uniq = {c for u in t.unique for c in u}
            for c in t.columns:
                keys = []
                if c.name in t.primary_key:
                    keys.append("PK")
                if c.name in fkmap:
                    keys.append("FK")
                if c.name in uniq:
                    keys.append("UQ")
                detail = []
                if c.name in fkmap:
                    fk = fkmap[c.name]
                    detail.append(f"→ {fk.ref_table}({', '.join(fk.ref_columns)})")
                if c.is_auto:
                    detail.append("autoincremental")
                if c.enum_values:
                    detail.append("enum: " + ", ".join(c.enum_values))
                QTreeWidgetItem(item, [c.name, c.full_type, " ".join(keys), "sí" if c.nullable else "no", "  ".join(detail)])
            if t.checks:
                QTreeWidgetItem(item, ["CHECK", "", "", "", " | ".join(t.checks)])
            self.tree.addTopLevelItem(item)
            item.setExpanded(True)

    def _show_population(self, rep):
        self.tbl_pop.setRowCount(0)
        for name in rep.order:
            tr = rep.tables[name]
            r = self.tbl_pop.rowCount()
            self.tbl_pop.insertRow(r)
            repairs = ", ".join(f"{k}: {v}" for k, v in tr.repairs.items()) or "—"
            ok = tr.inserted == tr.requested
            vals = [name, tr.requested, tr.inserted, tr.attempts, repairs, "✅ exacto" if ok else "⚠ incompleto"]
            for c, val in enumerate(vals):
                self.tbl_pop.setItem(r, c, QTableWidgetItem(str(val)))

    def _show_nosql(self, key: str, res):
        just, prev = self.nosql[key]
        items = "".join(f"<li style='margin-bottom:6px'>{html.escape(j)}</li>" for j in res.justification)
        stats = "".join(f"<tr><td style='padding:2px 10px'>{html.escape(k)}</td><td><b>{v}</b></td></tr>" for k, v in res.stats.items())
        review = (f"<h4>Revisión crítica de Gemini</h4><div style='color:#334155'>{html.escape(res.llm_review).replace(chr(10), '<br>')}</div>"
                  if res.llm_review else "")
        file = f"<p style='color:#64748b'>Artefacto generado: {html.escape(res.artifact_path)}</p>" if res.artifact_path else ""
        just.setHtml(f"<h3 style='color:#1e3a8a'>Decisiones del agente {res.engine}</h3><ul>{items}</ul>"
                     f"<h4>Datos cargados en el contenedor</h4><table>{stats}</table>{review}{file}")
        prev.setPlainText(res.preview)

    def _show_mongo(self, res):
        self._show_nosql("mongo", res)

    def _show_cassandra(self, res):
        self._show_nosql("cassandra", res)

    def _show_neo4j(self, res):
        self._show_nosql("neo4j", res)

    # ================================================================== estado
    def _set_running(self, running: bool):
        self.btn_run.setEnabled(not running)
        for b in self.phase_buttons:
            b.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        self.spin.setEnabled(not running)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(event)
