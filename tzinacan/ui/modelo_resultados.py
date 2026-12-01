"""Modelo de la tabla de resultados y su filtro."""

from __future__ import annotations

from pathlib import PurePosixPath

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt

from ..core.lote import categoria_final
from .estilos import color_categoria, texto_categoria

# (clave, encabezado, tooltip)
COLUMNAS = [
    ("decision_final", "Decisión", "Decisión vigente: la manual si existe, si no la automática"),
    ("archivo", "Archivo", ""),
    ("carpeta", "Carpeta", "Subcarpeta dentro de la carpeta de grabaciones"),
    ("n_pulsos_validos", "Pulsos", "Pulsos válidos detectados"),
    ("n_eventos", "Eventos", "Eventos detectados (válidos y descartados)"),
    ("f_pico_mediana_khz", "F. pico (kHz)", "Mediana de la frecuencia de máxima energía"),
    ("f_min_mediana_khz", "F. mín (kHz)", "Mediana de la frecuencia mínima"),
    ("f_max_mediana_khz", "F. máx (kHz)", "Mediana de la frecuencia máxima"),
    ("fc_mediana_khz", "Fc (kHz)",
     "Mediana de la frecuencia característica (final del tramo más plano del pulso)"),
    ("ancho_banda_mediano_khz", "Ancho (kHz)", "Mediana del ancho de banda de los pulsos"),
    ("tipo_pulso", "Tipo", "Tipo de pulso más frecuente: FM, FM-QCF o CF/QCF"),
    ("dur_mediana_ms", "Duración (ms)", "Mediana de la duración de los pulsos"),
    ("n_llamadas", "Llamadas",
     "Pulsos válidos agrupados en llamadas (fragmentos separados por menos de 3 ms)"),
    ("intervalo_mediano_ms", "Intervalo (ms)",
     "Mediana del intervalo entre llamadas (se ignoran pausas de más de 1 s)"),
    ("sospecha_insecto", "¿Insecto?",
     "Los pulsos parecen de insecto u otro sonido continuo (ver el motivo)"),
    ("decision", "Automática", "Decisión automática del programa"),
    ("decision_manual", "Revisión",
     "Tu decisión al revisar el archivo en el visor (teclas 1 = murciélago, 2 = ruido, "
     "3 = revisar; 0 la quita). Vacía mientras no lo revises; si existe, manda sobre la "
     "automática"),
    ("fecha_hora", "Fecha y hora", ""),
    ("duracion_s", "Duración (s)", "Duración de la grabación"),
    ("motivo", "Motivo", ""),
]
CLAVES = [c[0] for c in COLUMNAS]
ROL_ORDEN = Qt.ItemDataRole.UserRole + 1   # valor para ordenar
ROL_FILA = Qt.ItemDataRole.UserRole + 2    # diccionario completo de la fila


def _valor(fila: dict, clave: str):
    """Valor de una columna (incluidas las calculadas)."""
    if clave == "decision_final":
        return categoria_final(fila)
    if clave == "carpeta":
        padre = PurePosixPath(fila.get("ruta_relativa", "")).parent.as_posix()
        return "" if padre == "." else padre
    return fila.get(clave)


class ModeloResultados(QAbstractTableModel):
    """Lista de filas de resultados (diccionarios con las columnas del CSV)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._filas: list[dict] = []
        self._indice: dict[str, int] = {}

    # --- API ------------------------------------------------------------------

    def establecer_filas(self, filas: list[dict]) -> None:
        self.beginResetModel()
        self._filas = list(filas)
        self._indice = {f["ruta_relativa"]: i for i, f in enumerate(self._filas)}
        self.endResetModel()

    def agregar_o_actualizar(self, fila: dict) -> None:
        """Agrega una fila o reemplaza la que tenga la misma ruta relativa."""
        clave = fila["ruta_relativa"]
        i = self._indice.get(clave)
        if i is None:
            n = len(self._filas)
            self.beginInsertRows(QModelIndex(), n, n)
            self._filas.append(fila)
            self._indice[clave] = n
            self.endInsertRows()
        else:
            self._filas[i] = fila
            self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLUMNAS) - 1))

    def filas(self) -> list[dict]:
        return list(self._filas)

    def fila(self, i: int) -> dict:
        return self._filas[i]

    def fila_de(self, ruta_relativa: str) -> int | None:
        return self._indice.get(ruta_relativa)

    # --- Qt ---------------------------------------------------------------------

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._filas)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(COLUMNAS)

    def headerData(self, seccion, orientacion, rol=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientacion != Qt.Orientation.Horizontal:
            return None
        if rol == Qt.ItemDataRole.DisplayRole:
            return COLUMNAS[seccion][1]
        if rol == Qt.ItemDataRole.ToolTipRole:
            return COLUMNAS[seccion][2] or None
        return None

    def data(self, indice, rol=Qt.ItemDataRole.DisplayRole):
        if not indice.isValid():
            return None
        fila = self._filas[indice.row()]
        clave = CLAVES[indice.column()]
        valor = _valor(fila, clave)
        if rol == Qt.ItemDataRole.DisplayRole:
            if clave in ("decision_final", "decision", "decision_manual"):
                return texto_categoria(valor)
            if isinstance(valor, bool):
                return "sí" if valor else ""
            if valor is None:
                return ""
            return str(valor)
        if rol == ROL_ORDEN:
            if isinstance(valor, bool):
                return int(valor)
            if isinstance(valor, (int, float)):
                return float(valor)
            if valor is None or valor == "":
                return float("-inf")
            return str(valor).lower()
        if rol == Qt.ItemDataRole.BackgroundRole:
            return color_categoria(categoria_final(fila))
        if rol == Qt.ItemDataRole.ToolTipRole and clave in ("motivo", "archivo", "decision_final"):
            return f"{fila.get('ruta_relativa', '')}\n{fila.get('motivo', '')}"
        if rol == Qt.ItemDataRole.TextAlignmentRole and isinstance(valor, (int, float)) \
                and not isinstance(valor, bool):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if rol == ROL_FILA:
            return fila
        return None


# Filtros adicionales
FILTROS_OTROS = {
    "todos": "Todos",
    "sin_revisar": "Sin revisar a mano",
    "revisados": "Ya revisados a mano",
    "insecto": "Solo sospecha de insecto",
}


class FiltroResultados(QSortFilterProxyModel):
    """Filtra por decisión, por revisión manual o sospecha de insecto y por
    texto; ordena por valor."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._categorias: set[str] | None = None   # None = todas
        self._otros = "todos"
        self._texto = ""
        self.setSortRole(ROL_ORDEN)

    def _cambiar(self, atributo: str, valor) -> None:
        """Cambia un criterio y vuelve a filtrar las filas."""
        self.beginFilterChange()
        setattr(self, atributo, valor)
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filtrar_categorias(self, categorias: set[str] | None) -> None:
        self._cambiar("_categorias", categorias)

    def filtrar_otros(self, modo: str) -> None:
        self._cambiar("_otros", modo)

    def filtrar_texto(self, texto: str) -> None:
        self._cambiar("_texto", texto.strip().lower())

    def filterAcceptsRow(self, fila_origen: int, padre) -> bool:  # noqa: N802
        fila = self.sourceModel().fila(fila_origen)
        if self._categorias is not None and categoria_final(fila) not in self._categorias:
            return False
        revisado = bool(fila.get("decision_manual"))
        if self._otros == "sin_revisar" and revisado:
            return False
        if self._otros == "revisados" and not revisado:
            return False
        if self._otros == "insecto" and not fila.get("sospecha_insecto"):
            return False
        if self._texto and self._texto not in fila.get("ruta_relativa", "").lower():
            return False
        return True
