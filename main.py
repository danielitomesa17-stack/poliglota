"""Punto de entrada de la aplicación Poliglota."""
import sys

from PyQt6.QtWidgets import QApplication

from app.views.main_window import MainWindow
from app.views.widgets import apply_light_palette
from config.settings import get_settings


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    apply_light_palette(app)
    window = MainWindow(get_settings())
    window.show()
    window.check_services()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
