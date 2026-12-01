"""Colores, indicadores y textos compartidos de la interfaz."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication

# Indicador + texto de cada categoría (el símbolo permite distinguirlas sin color)
ETIQUETAS = {
    "murcielago": ("✔", "murciélago"),
    "revisar": ("?", "revisar"),
    "ruido": ("✖", "ruido"),
    "error": ("⚠", "error"),
}

_COLORES_CLAROS = {"murcielago": "#d4edda", "revisar": "#fff3cd", "ruido": "#e2e3e5",
                   "error": "#f8d7da"}
_COLORES_OSCUROS = {"murcielago": "#1f3d2a", "revisar": "#4a3c10", "ruido": "#3a3b3f",
                    "error": "#4d1f25"}

# Opciones de espectrogramas: valor interno -> texto
OPCIONES_PNG = {
    "ninguno": "Ninguno",
    "revisar": "Solo «revisar»",
    "revisar_y_ruido": "«Revisar» y «ruido»",
    "todos": "Todos",
}


def tema_oscuro() -> bool:
    """True si el sistema usa tema oscuro."""
    app = QGuiApplication.instance()
    if app is None:
        return False
    try:
        return app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:
        return app.palette().window().color().lightness() < 128


def color_categoria(categoria: str) -> QColor | None:
    """Color de fondo de una fila según su categoría."""
    tabla = _COLORES_OSCUROS if tema_oscuro() else _COLORES_CLAROS
    return QColor(tabla[categoria]) if categoria in tabla else None


def texto_categoria(categoria: str | None) -> str:
    """Indicador y nombre de la categoría, p. ej. «✔ murciélago»."""
    if not categoria:
        return ""
    simbolo, nombre = ETIQUETAS.get(categoria, ("", categoria))
    return f"{simbolo} {nombre}".strip()


def ajustar_columnas(tabla, maximo: int = 320, filas_muestra: int = 200) -> None:
    """Ancho de cada columna = el de su contenido (encabezado incluido), para
    ocupar el menor espacio sin ocultar información. Se mide con las primeras
    ``filas_muestra`` filas (rápido con miles de filas) y ninguna pasa de
    ``maximo`` píxeles (los textos largos, como el motivo, se ven completos en su
    tooltip). Las columnas siguen siendo ajustables a mano."""
    cab = tabla.horizontalHeader()
    cab.setResizeContentsPrecision(filas_muestra)
    tabla.resizeColumnsToContents()
    for j in range(cab.count()):
        if tabla.columnWidth(j) > maximo:
            tabla.setColumnWidth(j, maximo)


def tooltip(texto: str) -> str:
    """Tooltip en texto enriquecido (Qt lo ajusta al ancho en lugar de una sola línea larga)."""
    from html import escape
    return f"<p style='white-space:normal'>{escape(texto)}</p>"
