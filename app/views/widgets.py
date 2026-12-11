"""Componentes visuales reutilizables."""
from __future__ import annotations

import re

from PyQt6.QtGui import QColor, QFont, QPalette, QSyntaxHighlighter, QTextCharFormat
from PyQt6.QtWidgets import QPlainTextEdit

KEYWORDS = (
    "select from where insert into values update set delete create table alter drop primary key foreign "
    "references not null unique check default constraint index on cascade auto_increment serial bigserial "
    "int integer bigint smallint tinyint varchar char text date datetime timestamp decimal numeric float "
    "double boolean enum type as engine charset if exists and or in between like join left right inner "
    "outer group by order having limit begin commit rollback transaction view trigger function returns "
    "language generated always identity unsigned database schema use"
).split()


class SqlHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        def fmt(color, bold=False, italic=False):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            f.setFontItalic(italic)
            return f
        self.rules = [
            (re.compile(r"\b(" + "|".join(KEYWORDS) + r")\b", re.I), fmt("#2563eb", bold=True)),
            (re.compile(r"\b\d+(\.\d+)?\b"), fmt("#b45309")),
            (re.compile(r"'(?:[^'\\]|\\.|'')*'"), fmt("#15803d")),
            (re.compile(r"`[^`]*`|\"[^\"]*\""), fmt("#7c3aed")),
            (re.compile(r"(--|#).*$"), fmt("#94a3b8", italic=True)),
        ]

    def highlightBlock(self, text):
        for rx, f in self.rules:
            for m in rx.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), f)


def apply_light_palette(app) -> None:
    """Fuerza un tema claro: evita que el modo oscuro de Windows deje texto blanco sobre fondo blanco."""
    try:
        from PyQt6.QtCore import Qt
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)   # Qt >= 6.8
    except Exception:  # noqa: BLE001
        pass
    pal = QPalette()
    colors = {
        QPalette.ColorRole.Window: "#f1f5f9", QPalette.ColorRole.WindowText: "#0f172a",
        QPalette.ColorRole.Base: "#ffffff", QPalette.ColorRole.AlternateBase: "#f8fafc",
        QPalette.ColorRole.Text: "#0f172a", QPalette.ColorRole.Button: "#ffffff",
        QPalette.ColorRole.ButtonText: "#0f172a", QPalette.ColorRole.Highlight: "#dbeafe",
        QPalette.ColorRole.HighlightedText: "#0f172a", QPalette.ColorRole.ToolTipBase: "#ffffff",
        QPalette.ColorRole.ToolTipText: "#0f172a", QPalette.ColorRole.PlaceholderText: "#94a3b8",
        QPalette.ColorRole.BrightText: "#b91c1c", QPalette.ColorRole.Link: "#2563eb",
    }
    for role, col in colors.items():
        pal.setColor(role, QColor(col))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor("#94a3b8"))
    app.setPalette(pal)


def code_editor(read_only: bool = False, sql: bool = True) -> QPlainTextEdit:
    ed = QPlainTextEdit()
    ed.setReadOnly(read_only)
    ed.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    font = QFont("Consolas")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(10)
    ed.setFont(font)
    if sql:
        ed._hl = SqlHighlighter(ed.document())  # mantener referencia
    return ed


STYLE = """
* { font-family: 'Segoe UI', 'Inter', 'Helvetica Neue', Arial; font-size: 10pt; }
QWidget { color: #0f172a; }
QLabel { color: #0f172a; background: transparent; }
QStatusBar { color: #334155; background: #e2e8f0; }
QToolTip { color: #0f172a; background: white; border: 1px solid #cbd5e1; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QMainWindow, QWidget#root { background: #f1f5f9; }
QFrame#header { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0f172a, stop:1 #1e3a8a); border-radius: 10px; }
QLabel#title { color: white; font-size: 15pt; font-weight: 700; }
QLabel#subtitle { color: #cbd5e1; }
QLabel.chip { border-radius: 9px; padding: 3px 10px; font-weight: 600; color: white; }
QGroupBox { background: white; border: 1px solid #e2e8f0; border-radius: 10px; margin-top: 14px; padding: 12px 10px 10px 10px; font-weight: 600; color: #0f172a; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #1e3a8a; }
QPushButton { background: white; border: 1px solid #cbd5e1; border-radius: 7px; padding: 6px 10px; min-height: 20px; color: #0f172a; }
QPushButton:hover { background: #eff6ff; border-color: #2563eb; }
QPushButton:disabled { color: #94a3b8; background: #f8fafc; }
QPushButton#primary { background: #2563eb; color: white; border: none; font-weight: 700; padding: 9px; }
QPushButton#primary:hover { background: #1d4ed8; }
QPushButton#primary:disabled { background: #93c5fd; }
QPushButton#danger { color: #b91c1c; border-color: #fecaca; }
QPlainTextEdit, QTextEdit, QTextBrowser, QTreeWidget, QTableWidget { background: white; color: #0f172a; border: 1px solid #e2e8f0; border-radius: 8px;
  alternate-background-color: #f8fafc; selection-background-color: #dbeafe; selection-color: #0f172a; }
QTreeWidget::item, QTableWidget::item { color: #0f172a; }
QTreeWidget::item:selected, QTableWidget::item:selected { background: #dbeafe; color: #0f172a; }
QTabWidget::pane { border: 1px solid #e2e8f0; border-radius: 10px; background: white; top: -1px; }
QTabBar::tab { background: transparent; padding: 8px 14px; color: #475569; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #1e3a8a; border-bottom: 2px solid #2563eb; font-weight: 700; }
QProgressBar { border: none; border-radius: 6px; background: #e2e8f0; height: 14px; text-align: center; color: #0f172a; }
QProgressBar::chunk { border-radius: 6px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #2563eb, stop:1 #7c3aed); }
QSpinBox { padding: 4px 6px; border: 1px solid #cbd5e1; border-radius: 6px; background: white; color: #0f172a; font-size: 12pt; font-weight: 700; min-width: 70px; }
QHeaderView::section { background: #f1f5f9; color: #0f172a; border: none; border-bottom: 1px solid #e2e8f0; padding: 6px; font-weight: 600; }
QTabBar::tab { color: #475569; }
"""
