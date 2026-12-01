"""Evaluación de la clasificación automática contra las decisiones manuales y
búsqueda de los parámetros que menos fallan (calibración).

Todo se calcula con las tablas de una carpeta de salida
(``resultados_depuracion.csv`` y ``pulsos_detectados.csv``), sin volver a leer
el audio: cada archivo se vuelve a decidir con los eventos ya medidos. Por eso
solo se pueden calibrar los parámetros que actúan *después* de detectar los
eventos (contraste o SNR mínima, actividad vecina o planitud, número de pulsos
y criterios de insecto). Los que cambian la detección misma (umbral de
actividad, banda, ventana, fondo, filtro) requieren volver a depurar.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from .config import Parametros
from .deteccion import Evento, ResultadoAnalisis, Tren, caracterizar_tren, decidir, es_pulso_valido
from .lote import leer_pulsos, leer_resultados
from .revision import eventos_desde_filas

REFERENCIAS = ("murcielago", "ruido")       # decisiones manuales que sirven de referencia
AUTOMATICAS = ("murcielago", "revisar", "ruido", "error")
MANUALES = ("murcielago", "revisar", "ruido")

# Costo de cada tipo de error al ordenar combinaciones
COSTO_PERDIDO = 2.0   # murciélago (según tú) clasificado como ruido
COSTO_FALSO = 1.0     # ruido (según tú) clasificado como murciélago
COSTO_REVISAR = 0.2   # archivo de referencia mandado a revisar (trabajo extra)

# Valores que se prueban en la calibración. El primer eje es el umbral
# principal (no puede bajar del de actividad).
REJILLA = {
    "contraste_min_db": (12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 20.0, 22.0, 25.0),
    "actividad_vecina_max": (0.03, 0.05, 0.08, 0.12, 0.20, 1.0),
    "pulsos_min": (1, 2, 3, 4, 5, 6, 8, 10, 12),
}
EJES = ("contraste_min_db", "actividad_vecina_max")
NOMBRES = {
    "contraste_min_db": "contraste mínimo", "actividad_vecina_max": "actividad vecina máxima",
    "pulsos_min": "pulsos para murciélago",
}
REFERENCIAS_MINIMAS = 30  # con menos, la calibración se ajusta demasiado a pocos casos


class ErrorEvaluacion(Exception):
    """No hay datos suficientes para evaluar (mensaje para el usuario)."""


@dataclass
class ArchivoGuardado:
    """Lo necesario para volver a decidir un archivo sin leer su audio."""

    ruta_relativa: str
    eventos: list[Evento]
    fraccion_activa: float
    planitud_fondo: float
    fraccion_saturada: float
    automatica: str
    manual: str

    def resultado(self) -> ResultadoAnalisis:
        return ResultadoAnalisis(eventos=self.eventos, fraccion_activa=self.fraccion_activa,
                                 planitud_fondo=self.planitud_fondo,
                                 fraccion_saturada=self.fraccion_saturada,
                                 duracion_s=0.0, fs=0.0, nfft=0, salto=0, piso_db=0.0)


@dataclass
class Evaluacion:
    """Comparación entre decisiones manuales y automáticas."""

    matriz: dict[tuple[str, str], int]  # (manual, automática) -> archivos
    revisados: int                       # archivos con decisión manual
    referencias: int                     # revisados como murciélago o ruido

    def celda(self, manual: str, auto: str) -> int:
        return self.matriz.get((manual, auto), 0)

    @property
    def perdidos(self) -> int:
        return self.celda("murcielago", "ruido")

    @property
    def falsos(self) -> int:
        return self.celda("ruido", "murcielago")

    @property
    def a_revisar(self) -> int:
        return sum(self.celda(m, "revisar") for m in REFERENCIAS)

    @property
    def aciertos(self) -> int:
        return self.celda("murcielago", "murcielago") + self.celda("ruido", "ruido")

    @property
    def costo(self) -> float:
        return (COSTO_PERDIDO * self.perdidos + COSTO_FALSO * self.falsos
                + COSTO_REVISAR * self.a_revisar)

    def sensibilidad(self) -> float | None:
        """Murciélagos (según tú) que el programa clasificó como murciélago."""
        n = sum(self.celda("murcielago", a) for a in AUTOMATICAS)
        return self.celda("murcielago", "murcielago") / n if n else None

    def especificidad(self) -> float | None:
        """Archivos de ruido (según tú) que el programa clasificó como ruido."""
        n = sum(self.celda("ruido", a) for a in AUTOMATICAS)
        return self.celda("ruido", "ruido") / n if n else None

    def texto(self) -> str:
        """Matriz de confusión y resumen, en texto."""
        ancho = 12
        lineas = [f"{'manual \\ auto':14s}" + "".join(f"{a:>{ancho}s}" for a in AUTOMATICAS)]
        for m in MANUALES:
            lineas.append(f"{m:14s}" + "".join(f"{self.celda(m, a):>{ancho}d}" for a in AUTOMATICAS))
        lineas.append("")
        lineas.append(f"Archivos revisados a mano: {self.revisados} "
                      f"(de referencia, murciélago o ruido: {self.referencias})")
        s, e = self.sensibilidad(), self.especificidad()
        if s is not None:
            lineas.append(f"Murciélagos reconocidos: {s:.0%}")
        if e is not None:
            lineas.append(f"Ruido reconocido: {e:.0%}")
        lineas.append(f"Murciélagos perdidos (→ ruido): {self.perdidos}   "
                      f"Falsos murciélagos (ruido → murciélago): {self.falsos}   "
                      f"Mandados a revisar: {self.a_revisar}")
        return "\n".join(lineas)


@dataclass
class Combinacion:
    """Resultado de probar unos parámetros."""

    cambios: dict[str, float]  # solo los parámetros que difieren de los actuales
    parametros: Parametros
    evaluacion: Evaluacion
    actual: bool = False

    def descripcion(self) -> str:
        if not self.cambios:
            return "(parámetros actuales)"
        return ", ".join(f"{k} = {v:g}" for k, v in self.cambios.items())


@dataclass
class Calibracion:
    """Combinaciones ordenadas de menor a mayor costo."""

    combinaciones: list[Combinacion]
    actual: Combinacion
    referencias: int
    avisos: list[str] = field(default_factory=list)

    @property
    def mejor(self) -> Combinacion:
        return self.combinaciones[0]


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------

def cargar_archivos(salida: str | Path) -> tuple[list[ArchivoGuardado], list[str]]:
    """Lee las tablas de una carpeta de salida. Devuelve los archivos (sin los
    de decisión «error») y avisos."""
    salida = Path(salida)
    filas = leer_resultados(salida)
    if not filas:
        raise ErrorEvaluacion(f"La carpeta no contiene resultados_depuracion.csv: {salida}")
    pulsos: dict[str, list[dict]] = {}
    for p in leer_pulsos(salida):
        pulsos.setdefault(p["ruta_relativa"], []).append(p)
    avisos = []
    sin_fondo = 0
    archivos = []
    for f in filas:
        if f.get("decision") == "error":
            continue
        planitud_fondo = f.get("planitud_fondo")
        if planitud_fondo is None:
            sin_fondo += 1
            planitud_fondo = 1.0  # tabla de una versión anterior: la regla no aplica
        archivos.append(ArchivoGuardado(
            ruta_relativa=f["ruta_relativa"],
            eventos=eventos_desde_filas(pulsos.get(f["ruta_relativa"], [])),
            fraccion_activa=float(f.get("fraccion_activa") or 0.0),
            planitud_fondo=float(planitud_fondo),
            fraccion_saturada=float(f.get("fraccion_saturada") or 0.0),
            automatica=f.get("decision") or "",
            manual=f.get("decision_manual") or ""))
    if sin_fondo:
        avisos.append("Los resultados son de una versión anterior (sin planitud del fondo ni "
                      "forma de los pulsos): la regla de fondo tonal y los criterios de insecto "
                      "no se pueden evaluar bien. Vuelve a depurar para calibrar con todo.")
    return archivos, avisos


# ---------------------------------------------------------------------------
# Evaluación
# ---------------------------------------------------------------------------

def evaluar(pares: list[tuple[str, str]]) -> Evaluacion:
    """Matriz de confusión a partir de pares (manual, automática). Los pares
    sin decisión manual se ignoran."""
    matriz: dict[tuple[str, str], int] = {}
    revisados = referencias = 0
    for manual, auto in pares:
        if manual not in MANUALES:
            continue
        revisados += 1
        referencias += manual in REFERENCIAS
        matriz[(manual, auto)] = matriz.get((manual, auto), 0) + 1
    return Evaluacion(matriz=matriz, revisados=revisados, referencias=referencias)


def evaluar_carpeta(salida: str | Path) -> Evaluacion:
    """Compara las decisiones manuales con las automáticas guardadas."""
    filas = leer_resultados(salida)
    if not filas:
        raise ErrorEvaluacion(f"La carpeta no contiene resultados_depuracion.csv: {salida}")
    ev = evaluar([(f.get("decision_manual") or "", f.get("decision") or "") for f in filas])
    if not ev.revisados:
        raise ErrorEvaluacion("Todavía no hay decisiones manuales. Revisa algunos archivos "
                              "(teclas 1, 2 y 3) y vuelve a intentarlo.")
    return ev


def _marcar_validos(archivos: list[ArchivoGuardado], p: Parametros) -> None:
    for a in archivos:
        for e in a.eventos:
            e.valido = es_pulso_valido(e, p)


def redecidir(archivos: list[ArchivoGuardado], p: Parametros) -> list[str]:
    """Decisión automática de cada archivo con los parámetros ``p``.
    Modifica la marca ``valido`` de los eventos."""
    _marcar_validos(archivos, p)
    return [decidir(a.resultado(), p).decision for a in archivos]


# ---------------------------------------------------------------------------
# Calibración
# ---------------------------------------------------------------------------

def calibrar(salida: str | Path, base: Parametros,
             progreso: Callable[[int, int], None] | None = None,
             cancelado: Callable[[], bool] | None = None) -> Calibracion:
    """Prueba las combinaciones de :data:`REJILLA` (a partir de ``base``) y las
    ordena por costo: murciélagos perdidos × 2 + falsos murciélagos × 1 +
    archivos mandados a revisar × 0.2, contando solo los archivos que
    revisaste como murciélago o ruido.
    """
    archivos, avisos = cargar_archivos(salida)
    ref = [a for a in archivos if a.manual in REFERENCIAS]
    if not ref:
        raise ErrorEvaluacion("Para calibrar hacen falta archivos revisados a mano como "
                              "murciélago o ruido (teclas 1 y 2).")
    if len(ref) < REFERENCIAS_MINIMAS:
        avisos.append(f"Solo hay {len(ref)} archivos de referencia; con menos de "
                      f"{REFERENCIAS_MINIMAS} los parámetros sugeridos pueden ajustarse a esos "
                      "casos y fallar con otros. Revisa más archivos, de preferencia de todas "
                      "las categorías.")
    clases = {m: sum(a.manual == m for a in ref) for m in REFERENCIAS}
    for m, n in clases.items():
        if n == 0:
            avisos.append(f"Ningún archivo de referencia es «{m}»: el resultado solo mide un "
                          "tipo de error.")
    eje1, eje2 = EJES
    if getattr(base, eje1) < base.umbral_db:
        avisos.append(f"El {NOMBRES[eje1]} es menor que el umbral de actividad; los eventos "
                      "más débiles que el umbral no existen en las tablas.")
    if not any(not math.isnan(e.contraste_db) for a in ref for e in a.eventos):
        avisos.append("Las tablas son de una versión anterior del programa (no tienen el "
                      "contraste de los eventos): vuelve a depurar antes de calibrar.")

    valores1 = sorted({v for v in REJILLA[eje1] if v >= base.umbral_db} | {getattr(base, eje1)})
    valores2 = sorted(set(REJILLA[eje2]) | {getattr(base, eje2)})
    pulsos = sorted(set(REJILLA["pulsos_min"]) | {base.pulsos_min})
    total = len(valores1) * len(valores2)
    combinaciones: list[Combinacion] = []
    actual = None
    for k, (v1, v2) in enumerate(itertools.product(valores1, valores2)):
        if cancelado is not None and cancelado():
            break
        p_val = replace(base, **{eje1: v1, eje2: v2})
        _marcar_validos(ref, p_val)
        trenes: list[Tren] = [caracterizar_tren(a.eventos, p_val) for a in ref]
        resultados = [a.resultado() for a in ref]
        for n_min in pulsos:
            p = replace(p_val, pulsos_min=n_min, pulsos_revisar=min(base.pulsos_revisar, n_min))
            decisiones = [decidir(r, p, t).decision for r, t in zip(resultados, trenes)]
            ev = evaluar([(a.manual, d) for a, d in zip(ref, decisiones)])
            cambios = {c: getattr(p, c) for c in (eje1, eje2, "pulsos_min")
                       if getattr(p, c) != getattr(base, c)}
            comb = Combinacion(cambios=cambios, parametros=p, evaluacion=ev, actual=not cambios)
            combinaciones.append(comb)
            if comb.actual:
                actual = comb
        if progreso is not None:
            progreso(k + 1, total)

    if actual is None:  # cancelado antes de probar los parámetros actuales
        raise ErrorEvaluacion("Calibración cancelada.")
    # a igual costo se prefieren menos cambios y luego los valores más conservadores
    combinaciones.sort(key=lambda c: (round(c.evaluacion.costo, 6), len(c.cambios),
                                      -getattr(c.parametros, eje1)))
    # combinaciones con exactamente el mismo resultado: se deja la primera
    # (la de menos cambios), salvo la actual, que siempre se conserva
    vistos: set = set()
    unicas = []
    for c in combinaciones:
        clave = tuple(sorted(c.evaluacion.matriz.items()))
        if clave in vistos and not c.actual:
            continue
        vistos.add(clave)
        unicas.append(c)

    mejor = unicas[0].parametros
    if getattr(mejor, eje1) <= min(valores1) and getattr(mejor, eje1) != getattr(base, eje1):
        avisos.append(f"El mejor {NOMBRES[eje1]} es el más bajo que se puede probar. Para "
                      "probar valores menores habría que bajar también el umbral de actividad "
                      "y volver a depurar.")
    if mejor.pulsos_min >= max(pulsos) and mejor.pulsos_min != base.pulsos_min:
        avisos.append(f"El mejor número de pulsos es el mayor que se probó ({mejor.pulsos_min}); "
                      "valores aún mayores podrían funcionar mejor.")
    return Calibracion(combinaciones=unicas, actual=actual, referencias=len(ref),
                       avisos=avisos)


def texto_calibracion(cal: Calibracion, n: int = 10) -> str:
    """Las ``n`` mejores combinaciones, en texto."""
    lineas = [f"Archivos de referencia: {cal.referencias}",
              f"{'costo':>6s} {'perdidos':>9s} {'falsos':>7s} {'revisar':>8s}  combinación"]

    def fila(c: Combinacion) -> str:
        e = c.evaluacion
        return (f"{e.costo:6.1f} {e.perdidos:9d} {e.falsos:7d} {e.a_revisar:8d}  "
                f"{c.descripcion()}")

    for c in cal.combinaciones[:n]:
        lineas.append(fila(c))
    if cal.actual not in cal.combinaciones[:n]:
        lineas.append("  …")
        lineas.append(fila(cal.actual))
    lineas += [f"Aviso: {a}" for a in cal.avisos]
    return "\n".join(lineas)


def porcentaje(x: float | None) -> str:
    return "—" if x is None or math.isnan(x) else f"{x:.0%}"
